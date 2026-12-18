"""Modelo de observações PNCP consumido pelo gravador de edições."""
import datetime as dt
import hashlib
import json
import re
from decimal import Decimal
from zoneinfo import ZoneInfo

BRASILIA = ZoneInfo("America/Sao_Paulo")
UFS = frozenset("AC AL AP AM BA CE DF ES GO MA MT MS MG PA PB PR PE PI RJ RN RS RO RR SC SP SE TO".split())
AVISO = re.compile(r"[0-9]{14}-1-[0-9]{6}/[0-9]{4}")
SHA = re.compile(r"[0-9a-f]{64}")
ETAPAS = frozenset({"listas", "compras", "atas", "contratos", "detalhes", "texto", "indices"})
TIPOS = {
    "compras": {"compra"}, "atas": {"ata"}, "contratos": {"contrato"},
    "detalhes": {"compra", "item", "resultado", "ata", "contrato", "termo", "evento", "documento"},
}
CONJUNTOS = frozenset({"item", "resultado", "ata", "contrato", "termo", "documento"})
FEEDS = {"compras": "compra", "atas": "ata", "contratos": "contrato"}


class HistoricoInvalido(ValueError):
    pass


def exigir(condicao, mensagem):
    if not condicao:
        raise HistoricoInvalido(mensagem)


def ler_json(texto):
    return json.loads(texto, parse_float=Decimal)


def json_canonico(valor):
    if isinstance(valor, dict):
        exigir(all(isinstance(k, str) for k in valor), "uma chave JSON não é texto")
        return "{" + ",".join(json_canonico(k) + ":" + json_canonico(v) for k, v in sorted(valor.items())) + "}"
    if isinstance(valor, (list, tuple)):
        return "[" + ",".join(map(json_canonico, valor)) + "]"
    if isinstance(valor, Decimal):
        exigir(valor.is_finite(), "número JSON não finito")
        return str(valor)
    return json.dumps(valor, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def hash_json(valor):
    return hashlib.sha256(json_canonico(valor).encode()).hexdigest()


def instante(valor):
    exigir(isinstance(valor, str) and "T" in valor, "instante deve incluir data e hora ISO 8601")
    data = dt.datetime.fromisoformat(valor)
    return data if data.tzinfo else data.replace(tzinfo=BRASILIA)


def instante_fonte(registro):
    return next((registro[k] for k in ("dataAtualizacaoGlobal", "dataAtualizacao", "logManutencaoDataInclusao",
                                       "dataPublicacaoPncp", "dataInclusao") if isinstance(registro.get(k), str)), None)


def mais_antigo(a, b):
    if a and b:
        try:
            return instante(a) < instante(b)
        except ValueError:
            pass
    return False


def aviso_valido(aviso):
    exigir(isinstance(aviso, str) and AVISO.fullmatch(aviso), "use o número de controle completo da compra")
    return aviso


def controle_entidade(tipo, dados):
    principal = dados.get("numeroControlePNCP")
    consulta = dados.get("numeroControlePNCPAta") if tipo == "ata" else None
    exigir(not principal or not consulta or principal == consulta, "controles PNCP divergentes na entidade")
    chave = principal or consulta
    exigir(isinstance(chave, str) and chave, "entidade sem controle PNCP")
    return chave


def chave_entidade(tipo, dono, dados, id_evento=None):
    if tipo in {"compra", "ata", "contrato"}:
        chave = controle_entidade(tipo, dados)
    elif tipo == "evento":
        # Alguns históricos do PNCP não fornecem um ID para a linha de manutenção.
        chave = id_evento or hash_json(dados)
    else:
        campo = {"item": "numeroItem", "resultado": "sequencialResultado", "termo": "sequencialTermoContrato",
                 "documento": "sequencialDocumento"}[tipo]
        chave = dados[campo]
        exigir(type(chave) is int and chave > 0, "sequencial ausente ou inválido")
    return [tipo, dono, chave]


def elegibilidade(registro, corte):
    situacao = registro.get("situacaoCompraId")
    if situacao in {2, 3, 4}:
        return {2: "revogada", 3: "anulada", 4: "suspensa"}[situacao]
    inicio, fim = registro.get("dataAberturaProposta"), registro.get("dataEncerramentoProposta")
    if situacao != 1 or not inicio or not fim:
        return "desconhecida"
    try:
        agora, inicio, fim = map(instante, (corte, inicio, fim))
    except ValueError:
        return "desconhecida"
    if fim < inicio:
        return "desconhecida"
    return "futura" if agora < inicio else "encerrada" if agora >= fim else "elegivel"


def conferir_paginacao(op):
    pagina, tamanho, total, informado = (op[k] for k in ("pagina", "tamanho", "total", "paginas"))
    dados = op["dados"]
    exigir(all(type(n) is int for n in (pagina, tamanho, total, informado)) and pagina > 0
           and 1 <= tamanho <= 500 and total >= 0 and isinstance(dados, list), "paginação inválida")
    exigir(op["status_http"] == 200 or (op["status_http"] == 204 and pagina == 1 and total == 0),
           "resposta da página não confirma dados ou vazio")
    paginas = max(1, (total + tamanho - 1) // tamanho)
    exigir(pagina <= paginas == informado and len(dados) == min(tamanho, max(0, total - (pagina - 1) * tamanho)),
           "página truncada ou total incompatível")
    return pagina, dict(total=total, tamanho=tamanho, paginas=paginas)


class Historico:
    def __init__(self, estado, lote, geracao):
        self.estado = estado
        self.lote = lote
        self.geracao = geracao
        self.etapa = lote["etapa"]
        self.agora = lote["observado_em"]
        self.instante_lote = instante(self.agora)
        self.mudancas = []
        self.conteudos = {}
        self.paginas_lote = {}
        self.sem_vinculo = 0
        self.pendencias_expiradas = 0

    def guardar(self, dados):
        conteudo = json_canonico(dados)
        chave = hashlib.sha256(conteudo.encode()).hexdigest()
        if not self.estado.get("conteudo", chave):
            self.estado.put("conteudo", chave, self.geracao)
            self.conteudos[chave] = conteudo
        return chave

    def emitir(self, tipo, aviso, chave, acao, fonte, *, observado=None, instante_pncp=None,
               sha=None, anterior=None, prova=None, arquivo_sha=None):
        ordem = len(self.mudancas) + 1
        id_ = hash_json([self.lote["id"], ordem])
        linha = dict(id=id_, geracao=self.geracao, ordem=ordem, lote=self.lote["id"], tipo=tipo,
                     aviso=aviso, chave=json_canonico(chave), acao=acao, fonte=fonte,
                     observado_em=observado or self.agora, instante_pncp=instante_pncp,
                     conteudo_sha256=sha, artefato_sha256=arquivo_sha, anterior=anterior, prova_sha256=prova)
        self.mudancas.append(linha)
        return id_

    def transicao(self, aviso, chave, fonte, *, dados=None, prova=None, arquivo_sha=None, sobreposicao=False):
        tipo = chave[0]
        pk = [aviso, *chave]
        anterior = self.estado.get("entidade", pk)
        ativo = dados is not None
        data = instante_fonte(dados if ativo else (prova or {}))
        sha = self.guardar(dados) if ativo else None
        if anterior and sobreposicao and mais_antigo(data, anterior["instante_pncp"]):
            self.emitir(tipo, aviso, chave, "sobreposicao_antiga", fonte,
                        instante_pncp=data, sha=sha, anterior=anterior["revisao"],
                        prova=self.guardar(prova) if prova is not None else None)
            return
        mesmo_conteudo = anterior and anterior["conteudo_sha256"] == sha
        mesmo_arquivo = (not arquivo_sha or (anterior and (anterior.get("arquivo_sha256") or
                         self.estado.get("arquivo_visto", anterior["revisao"])) == arquivo_sha))
        if anterior and anterior["ativo"] == ativo and mesmo_conteudo and mesmo_arquivo:
            if self.instante_lote > instante(anterior["visto_por_ultimo"]):
                self.estado.put("entidade", pk, {**anterior, "visto_por_ultimo": self.agora}, aviso)
            return
        exigir(ativo or anterior, "retirada sem observação anterior")
        acao = ("retirada" if not ativo else "incluida" if anterior is None else
                "reativada" if not anterior["ativo"] else "alterada")
        rev = self.emitir(tipo, aviso, chave, acao, fonte, instante_pncp=data, sha=sha,
                          anterior=anterior["revisao"] if anterior else None, arquivo_sha=arquivo_sha,
                          prova=self.guardar(prova) if prova is not None else None)
        novo = dict(revisao=rev, chave=chave, aviso=aviso, ativo=ativo, fonte=fonte,
                    visto_primeiro=anterior["visto_primeiro"] if anterior else self.agora,
                    visto_por_ultimo=self.agora, instante_pncp=data, conteudo_sha256=sha)
        if tipo == "documento" and ativo:
            novo.update(arquivo_sha256=arquivo_sha, url=dados.get("url"))
        self.estado.put("entidade", pk, novo, aviso)
        if tipo in {"compra", "documento"} and ativo:
            self.estado.put("revisao", rev, novo, aviso)
        if tipo == "compra" and ativo:
            self.catalogar(aviso, dados, sha, rev, self.agora)

    def catalogar(self, aviso, dados, sha, rev, corte):
        atual = self.estado.get("catalogo", aviso)
        unidade = dados.get("unidadeOrgao") or {}
        orgao = dados.get("orgaoEntidade") or {}
        projecao = dict(objeto=dados.get("objetoCompra"), uf=unidade.get("ufSigla"),
                        municipio=unidade.get("municipioNome"), orgao=orgao.get("razaoSocial"),
                        numero_compra=dados.get("numeroCompra"), data_publicacao=dados.get("dataPublicacaoPncp"),
                        abertura=dados.get("dataAberturaProposta"), encerramento=dados.get("dataEncerramentoProposta"),
                        situacao=dados.get("situacaoCompraId"), modalidade=dados.get("modalidadeId"),
                        instante_pncp=instante_fonte(dados), elegibilidade=elegibilidade(dados, corte))
        if rev is None and mais_antigo(projecao["instante_pncp"], atual.get("instante_pncp")):
            return
        if atual.get("origem_metadados") == "compra" and rev is None and (
                not projecao["instante_pncp"] or projecao["instante_pncp"] == atual.get("instante_pncp")):
            return
        self.estado.put("catalogo", aviso, {**atual, **projecao, "conteudo_sha256": sha,
                                             "origem_metadados": "compra" if rev else "lista",
                                             "revisao_compra": rev or atual.get("revisao_compra")}, aviso)

    def proposta(self, dados, varredura, particao, fonte, observado, corte):
        aviso = dados["numeroControlePNCP"]
        sha = self.guardar(dados)
        visita = self.emitir("lista", aviso, [varredura, *particao], "vista", fonte, observado=observado,
                             instante_pncp=instante_fonte(dados), sha=sha)
        atual = self.estado.get("catalogo", aviso)
        if atual is None:
            admissao = self.emitir("membro", aviso, aviso, "admitido", fonte, observado=observado, prova=sha)
            atual = dict(aviso=aviso, visto_primeiro=observado, listada=None, ultima_lista=None,
                         detalhes_pendentes=True, gatilho_detalhes=admissao)
            self.estado.put("catalogo", aviso, atual, aviso)
        self.catalogar(aviso, dados, sha, None, corte)
        atual = self.estado.get("catalogo", aviso)
        corte_anterior = atual.get("verificada_em")
        mesma_varredura = atual.get("varredura_lista") == varredura
        nacional = particao[0] == "BR"
        if (not corte_anterior or instante(corte) >= instante(corte_anterior)) and (
                not atual["ultima_lista"] or instante(observado) >= instante(atual["ultima_lista"])):
            novo = {**atual, "listada": True, "ultima_lista": observado, "verificada_em": corte,
                    "modalidade_lista": particao[1], "observacao_lista": visita, "varredura_lista": varredura,
                    "vista_br": nacional or (mesma_varredura and atual["vista_br"])}
            if atual["listada"] is not True:
                novo["mudanca_lista"] = self.emitir("participacao", aviso, aviso,
                                                    "voltou" if atual["listada"] is False else "entrou", fonte,
                                                    observado=observado, anterior=atual.get("mudanca_lista"), prova=sha)
                novo.update(detalhes_pendentes=True, gatilho_detalhes=novo["mudanca_lista"])
            self.estado.put("catalogo", aviso, novo, aviso)
        elif mesma_varredura and nacional and not atual["vista_br"]:
            self.estado.put("catalogo", aviso, {**atual, "vista_br": True}, aviso)
        pendentes = sorted(self.estado.items("pendente", aviso), key=lambda x: x[1]["ordem"])
        for pk, pendente in pendentes:
            self.publicar_sinal(pk, pendente)
            self.estado.delete("pendente", pk, aviso)

    def abrir_varredura(self, op):
        nome, modalidades, ufs = op["varredura"], op["modalidades"], op.get("ufs", [])
        exigir(isinstance(nome, str) and nome and self.estado.get("varredura", nome) is None,
               "varredura já aberta ou sem ID")
        exigir(modalidades and all(type(m) is int and m > 0 for m in modalidades)
               and len(modalidades) == len(set(modalidades)), "modalidades inválidas")
        exigir(len(ufs) == len(set(ufs)) and set(ufs) <= UFS, "UFs inválidas")
        corte = instante(op["corte"])
        exigir(corte <= instante(self.agora), "corte posterior à observação")
        horizonte = dt.date.fromisoformat(op["data_final"])
        exigir(horizonte > corte.date(), "horizonte de propostas inválido")
        self.estado.put("varredura", nome, dict(corte=op["corte"], data_final=op["data_final"],
                                                modalidades=sorted(modalidades), ufs=sorted(ufs),
                                                situacao="aberta"))

    def pagina_lista(self, op):
        nome, uf, modalidade = op["varredura"], op["uf"], op["modalidade"]
        varredura = self.estado.get("varredura", nome)
        exigir(varredura and varredura["situacao"] == "aberta", "varredura não está aberta")
        exigir(uf in {"BR", *varredura["ufs"]} and modalidade in varredura["modalidades"], "partição não prevista")
        pagina, totais = conferir_paginacao(op)
        dados, fonte = op["dados"], op["fonte"]
        observado = op.get("observado_em", self.agora)
        exigir(op["data_final"] == varredura["data_final"] and
               instante(varredura["corte"]) <= instante(observado) <= instante(self.agora),
               "página não pertence ao recorte e ao corte da varredura")
        ids = [aviso_valido(d["numeroControlePNCP"]) for d in dados]
        exigir(len(set(ids)) == len(ids) and all(d.get("modalidadeId") == modalidade for d in dados),
               "página com IDs duplicados ou modalidade divergente")
        pk = [nome, uf, modalidade]
        part = self.estado.get("particao", pk) or {**totais, "proxima": 1}
        exigir(totais == {k: part[k] for k in totais},
               "total da partição mudou durante a paginação")
        digest = hash_json([fonte, dados])
        if pagina < part["proxima"]:
            exigir(self.estado.get("pagina_lista", [*pk, pagina])["digest"] == digest, "repetição de página divergente")
            return
        exigir(pagina == part["proxima"], "página anterior não gravada")
        for aviso, registro in zip(ids, dados, strict=True):
            k = [*pk, aviso]
            exigir(self.estado.get("id_lista", k) is None, "ID repetido entre páginas")
            uf_registro = (registro.get("unidadeOrgao") or {}).get("ufSigla")
            self.estado.put("id_lista", k, {"uf_registro": uf_registro}, nome)
        # Cada página verificada pode ser retomada, mas só uma partição íntegra admite os seus IDs.
        self.estado.put("pagina_lista", [*pk, pagina], dict(digest=digest, fonte=fonte,
                        observado_em=observado, conteudos=[self.guardar(d) for d in dados]), nome)
        self.paginas_lote[(*pk, pagina)] = dados
        part["proxima"] += 1
        self.estado.put("particao", pk, part, nome)
        if pagina == totais["paginas"]:
            chaves = ((*pk, n) for n in range(1, pagina + 1))
            paginas = [(chave, self.estado.get("pagina_lista", chave)) for chave in chaves]
            anteriores = self.estado.conteudos(sha for chave, meta in paginas if chave not in self.paginas_lote
                                               for sha in meta["conteudos"])
            for chave, meta in paginas:
                registros = self.paginas_lote.pop(chave, None)
                if registros is None:
                    registros = (anteriores[sha] for sha in meta["conteudos"])
                for registro in registros:
                    self.proposta(registro, nome, (uf, modalidade), meta["fonte"], meta["observado_em"], varredura["corte"])
                self.estado.put("pagina_lista", chave, {"digest": meta["digest"]}, nome)

    def concluir_varredura(self, op):
        nome = op["varredura"]
        var = self.estado.get("varredura", nome)
        exigir(var and var["situacao"] == "aberta", "varredura não está aberta")
        areas = ["BR", *var["ufs"]]
        nacionais, estados = set(), set()
        contagens, lacunas = [], []
        confirmadas = {tuple(p) for p in op.get("vazias_confirmadas", [])}
        for area in areas:
            for modalidade in var["modalidades"]:
                part = self.estado.get("particao", [nome, area, modalidade])
                exigir(part and part["proxima"] == part["paginas"] + 1, "partição ausente ou incompleta")
                anterior = self.estado.get("contagem_lista", [area, modalidade])
                if part["total"] == 0 and anterior and (area, modalidade) not in confirmadas:
                    raise HistoricoInvalido("partição inesperadamente vazia precisa de confirmação")
                contagens.append([area, modalidade, part["total"]])
        if not any(total for area, _, total in contagens if area == "BR"):
            exigir(all(("BR", m) in confirmadas for m in var["modalidades"]), "listagem nacional vazia não confirmada")
        visto_em = self.estado.get("corte_lista", "BR") or {}
        for modalidade in var["modalidades"]:
            antes = visto_em.get(str(modalidade))
            exigir(not antes or instante(var["corte"]) > instante(antes), "o corte não avança a varredura comparável")
        ambiguos = set()
        for (_, area, modalidade, aviso), _ in self.estado.items("id_lista", nome):
            lista = nacionais if area == "BR" else estados
            if (modalidade, aviso) in lista:
                ambiguos.add(aviso)
            lista.add((modalidade, aviso))
        modalidades_por_id = {}
        for modalidade, aviso in nacionais | estados:
            anterior = modalidades_por_id.setdefault(aviso, modalidade)
            if anterior != modalidade:
                ambiguos.add(aviso)
        if ambiguos:
            lacunas.append(dict(motivo="ids_ambiguos", avisos=sorted(ambiguos)))
        if var["ufs"]:
            local = [aviso for (_, area, _, aviso), registro in self.estado.iterar("id_lista", nome)
                     if registro["uf_registro"] not in UFS or (area != "BR" and registro["uf_registro"] != area)]
            if local:
                lacunas.append(dict(motivo="uf_desconhecida_ou_divergente", avisos=sorted(set(local))))
            # Recortes parciais de UFs não são uma comparação nacional completa.
            if set(var["ufs"]) != UFS:
                lacunas.append(dict(motivo="ufs_nao_comparadas", ufs=sorted(UFS - set(var["ufs"]))))
            if nacionais != estados:
                lacunas.append(dict(motivo="diferenca_de_listas", so_nacional=sorted(nacionais - estados),
                                    so_estados=sorted(estados - nacionais)))
        presentes = {aviso for _, aviso in nacionais | estados}
        if not lacunas:
            corte = instante(var["corte"])
            for chave, pendente in self.estado.iterar("pendente"):
                if instante(pendente["visto_primeiro"]) < corte:
                    self.estado.delete("pendente", chave, chave[0])
                    self.pendencias_expiradas += 1
            for aviso, atual in self.estado.iterar("catalogo"):
                if (atual["listada"] and aviso not in presentes and atual["modalidade_lista"] in var["modalidades"]
                        and (var["ufs"] or atual.get("vista_br"))
                        and instante(atual["verificada_em"]) < corte
                        and (var["data_final"] >= (atual.get("encerramento") or "")[:10])):
                    rev = self.emitir("participacao", aviso, aviso, "saiu", "/contratacoes/proposta",
                                      anterior=atual["mudanca_lista"])
                    estado = elegibilidade({"situacaoCompraId": atual["situacao"], "dataAberturaProposta": atual["abertura"],
                                            "dataEncerramentoProposta": atual["encerramento"]}, var["corte"])
                    self.estado.put("catalogo", aviso, {**atual, "listada": False, "mudanca_lista": rev,
                                                        "elegibilidade": estado, "verificada_em": var["corte"],
                                                        "detalhes_pendentes": True, "gatilho_detalhes": rev}, aviso)
            self.estado.put("corte_lista", "BR", {**visto_em, **{str(m): var["corte"] for m in var["modalidades"]}})
        for area, modalidade, total in contagens:
            self.estado.put("contagem_lista", [area, modalidade], total)
        cobertura = {**var, "situacao": "com_lacunas" if lacunas else "concluida", "lacunas": lacunas,
                     "contagens": contagens, "ids": len(presentes)}
        self.estado.put("varredura", nome, cobertura)
        self.estado.put("cobertura", "listas", {"varredura": nome, **cobertura})
        for chave, _ in self.estado.items("id_lista", nome):
            self.estado.delete("id_lista", chave, nome)
        self.emitir("varredura", None, nome, cobertura["situacao"], "/contratacoes/proposta",
                    prova=self.guardar(cobertura))

    def pagina_atualizacoes(self, op):
        pagina, totais = conferir_paginacao(op)
        nome, escopo, inicio, fim = (op[k] for k in ("janela", "escopo", "inicio", "fim"))
        exigir(all(isinstance(s, str) and s for s in (nome, escopo)) and
               dt.date.fromisoformat(inicio) <= dt.date.fromisoformat(fim), "janela de atualização inválida")
        pk = [self.etapa, escopo, nome]
        grupo = json_canonico(pk)
        params = dict(inicio=inicio, fim=fim, parametros=op["parametros"], fonte=op["fonte"], **totais)
        estado = self.estado.get("janela_feed", pk) or {**params, "proxima": 1}
        exigir(params == {k: estado[k] for k in params}, "janela de atualização mudou durante a paginação")
        digest = hash_json(op["dados"])
        if pagina < estado["proxima"]:
            exigir(self.estado.get("pagina_feed", [*pk, pagina]) == digest, "repetição de página divergente")
            return
        exigir(pagina == estado["proxima"], "página anterior de atualização não gravada")
        tipo = FEEDS[self.etapa]
        for i, reg in enumerate(op["dados"]):
            chave = [*pk, controle_entidade(tipo, reg)]
            exigir(self.estado.get("id_feed", chave) is None, "ID repetido na janela de atualização")
            self.estado.put("id_feed", chave, True, grupo)
            self.observar(tipo, {"fonte": op["fonte"], "dados": reg}, ordem_extra=i)
        self.estado.put("pagina_feed", [*pk, pagina], digest, grupo)
        self.estado.put("janela_feed", pk, {**estado, "proxima": pagina + 1}, grupo)
        if pagina == totais["paginas"]:
            chave = [self.etapa, escopo]
            anterior = self.estado.get("corte_feed", chave)
            if anterior:
                exigir(inicio <= (dt.date.fromisoformat(anterior["fim"]) + dt.timedelta(days=1)).isoformat(),
                       "janela de atualização deixa uma lacuna após o último corte")
            if not anterior or fim > anterior["fim"]:
                self.estado.put("corte_feed", chave, {**params, "janela": nome})
            for chave, _ in self.estado.items("id_feed", grupo):
                self.estado.delete("id_feed", chave, grupo)

    def vinculo(self, tipo, op, dados):
        if tipo == "compra":
            aviso = dados["numeroControlePNCP"]
        elif tipo in {"ata", "contrato", "resultado"}:
            integracao = dados.get("numeroControlePncpCompra")
            consulta = dados.get("numeroControlePNCPCompra")
            exigir(not integracao or not consulta or integracao == consulta, "vínculos PNCP divergentes na entidade")
            aviso = integracao or consulta
            if not aviso and tipo != "resultado" and "aviso" not in op:
                return None
        else:
            aviso = op["aviso"]
        exigir(op.get("aviso", aviso) == aviso, "registro pertence a outra compra")
        return aviso_valido(aviso)

    def publicar_sinal(self, pk, sinal, dados=None):
        aviso, *chave = pk
        if self.estado.get("sinal_feed", pk) == sinal["sha256"]:
            return
        prova = self.guardar(dados if dados is not None else {"sha256_registro": sinal["sha256"], "registro_retido": False})
        gatilho = self.emitir("sinal_feed", aviso, chave, "detalhar", sinal["fonte"],
                              observado=sinal["observado_em"], instante_pncp=sinal["instante_pncp"], prova=prova)
        self.estado.put("sinal_feed", pk, sinal["sha256"], aviso)
        atual = self.estado.get("catalogo", aviso)
        self.estado.put("catalogo", aviso, {**atual, "detalhes_pendentes": True, "gatilho_detalhes": gatilho}, aviso)

    def sinalizar(self, pk, dados, fonte, ordem_extra):
        aviso, tipo, *_ = pk
        sinal = dict(sha256=hash_json(dados), fonte=fonte, observado_em=self.agora, instante_pncp=instante_fonte(dados))
        if self.estado.get("catalogo", aviso) is not None:
            self.publicar_sinal(pk, sinal, dados)
        elif tipo != "compra":
            anterior = self.estado.get("pendente", pk)
            if not anterior or anterior["sha256"] != sinal["sha256"]:
                primeiro = anterior["visto_primeiro"] if anterior else self.agora
                self.estado.put("pendente", pk, {**sinal, "visto_primeiro": primeiro,
                                                 "ordem": [self.geracao, self.posicao, ordem_extra]}, aviso)

    def observar(self, tipo, op, *, ordem_extra=0):
        dados = op["dados"]
        aviso = self.vinculo(tipo, op, dados)
        if aviso is None:
            exigir(self.etapa in {"atas", "contratos"}, "filho sem vínculo de compra")
            self.sem_vinculo += 1
            return None
        dono = op.get("dono", "compra")
        exigir(isinstance(dono, str) and dono, "dono ausente")
        if tipo == "resultado":
            esperado = f"item:{dados['numeroItem']}"
            exigir(dono in {"compra", esperado}, "resultado pertence a outro item")
            dono = esperado
        if tipo in {"compra", "contrato", "ata", "item"}:
            exigir(dono == "compra", "entidade depende da compra")
        if tipo == "termo":
            exigir(dono.startswith("contrato:") and self.estado.get("entidade", [aviso, "contrato", "compra", dono[9:]]),
                   "termo exige o contrato dono da mesma compra")
        chave = chave_entidade(tipo, dono, dados, op.get("id_evento"))
        arquivo_sha = op.get("sha256_original")
        exigir(arquivo_sha is None or (tipo == "documento" and isinstance(arquivo_sha, str) and SHA.fullmatch(arquivo_sha)),
               "hash de arquivo inválido")
        if self.etapa in FEEDS:
            self.sinalizar([aviso, *chave], dados, op["fonte"], ordem_extra)
        elif self.estado.get("catalogo", aviso) is not None:
            self.transicao(aviso, chave, op["fonte"], dados=dados, arquivo_sha=arquivo_sha,
                           sobreposicao=op.get("sobreposicao", False))
        return chave

    def conjunto(self, tipo, op):
        aviso, dono, dados = aviso_valido(op["aviso"]), op["dono"], op["dados"]
        exigir(tipo in CONJUNTOS and isinstance(dados, list) and len(dados) == op["total"],
               "conjunto de filhos incompleto")
        exigir(self.estado.get("catalogo", aviso), "conjunto sem compra admitida")
        chaves = set()
        for registro in dados:
            chave = tuple(self.observar(tipo, {**op, "dados": registro}))
            exigir(chave[1] == dono and chave not in chaves, "dono divergente ou chave repetida no conjunto")
            chaves.add(chave)
        for (_, classe, origem, chave), anterior in self.estado.items("entidade", aviso):
            if classe == tipo and origem == dono and anterior["ativo"] and (classe, origem, chave) not in chaves:
                self.transicao(aviso, [classe, origem, chave], op["fonte"],
                               prova={"total_confirmado": op["total"]})

    def pagina_documento(self, op):
        aviso = aviso_valido(op["aviso"])
        doc, compra = (self.estado.get("revisao", op[k]) for k in ("revisao_documento", "revisao_compra"))
        exigir(doc and compra and doc["aviso"] == compra["aviso"] == aviso
               and doc["chave"][0] == "documento" and compra["chave"][0] == "compra",
               "citação não corresponde às revisões da compra e do documento")
        dados = op["dados"]
        status = dados["estado"]
        exigir(status in {"disponivel", "pendente", "ausente", "ilegivel", "retirada", "retida"}, "estado de página inválido")
        exigir(isinstance(dados["parte"], str) and isinstance(dados["localizador"], str) and dados["localizador"],
               "localização do conteúdo incompleta")
        if status == "disponivel":
            sha_original = dados["sha256_original"]
            exigir(SHA.fullmatch(sha_original) and doc["url"] and dados["fonte_original"] == doc["url"],
                   "página disponível sem hash ou com fonte diferente da revisão do documento")
            conhecido = doc.get("arquivo_sha256") or self.estado.get("arquivo_visto", doc["revisao"])
            exigir(not conhecido or conhecido == sha_original, "o arquivo mudou: registre outra revisão do documento")
            if not conhecido:
                self.estado.put("arquivo_visto", doc["revisao"], sha_original, aviso)
        chave = ["pagina", doc["revisao"], compra["revisao"], dados["parte"], dados["localizador"]]
        pk = [aviso, *chave]
        anterior = self.estado.get("pagina", pk) or {}
        sha = self.guardar(dados)
        if anterior.get("conteudo_sha256") == sha:
            return
        rev = self.emitir("pagina", aviso, chave, status, doc["fonte"], sha=sha, anterior=anterior.get("revisao"))
        self.estado.put("pagina", pk, dict(revisao=rev, estado=status, conteudo_sha256=sha,
                                            ultima_leitura=sha if status == "disponivel" else anterior.get("ultima_leitura")), aviso)

    def indice(self, op):
        nome, coberto = op["nome"], op["ate_geracao"]
        antes = self.estado.get("indice", nome) or {"ate_geracao": 0}
        exigir(nome and op["versao"] and type(coberto) is int and antes["ate_geracao"] <= coberto < self.geracao,
               "marca de índice fora do histórico verificado")
        self.estado.put("indice", nome, {"ate_geracao": coberto, "versao": op["versao"]})

    def aplicar(self):
        for self.posicao, op in enumerate(self.lote["operacoes"], 1):
            acao = op["acao"]
            if self.etapa == "listas" and acao in {"iniciar", "pagina", "concluir", "abandonar"}:
                if acao == "abandonar":
                    nome = op["varredura"]
                    var = self.estado.get("varredura", nome)
                    exigir(var and var["situacao"] == "aberta" and op["motivo"], "varredura não pode ser abandonada")
                    self.estado.put("varredura", nome, {**var, "situacao": "abandonada", "motivo": op["motivo"]})
                    for tabela in ("id_lista", "pagina_lista"):
                        for chave, _ in self.estado.items(tabela, nome):
                            self.estado.delete(tabela, chave, nome)
                else:
                    {"iniciar": self.abrir_varredura, "pagina": self.pagina_lista,
                     "concluir": self.concluir_varredura}[acao](op)
            elif self.etapa in FEEDS and acao == "pagina":
                self.pagina_atualizacoes(op)
            elif self.etapa in TIPOS and op.get("tipo") in TIPOS[self.etapa] and acao in {"observar", "conjunto", "retirar"}:
                tipo = op["tipo"]
                if acao == "observar":
                    self.observar(tipo, op)
                elif acao == "conjunto" and self.etapa == "detalhes":
                    self.conjunto(tipo, op)
                elif acao == "retirar" and self.etapa == "detalhes":
                    exigir(isinstance(op["prova"], dict) and op["prova"], "retirada exige evidência da fonte")
                    self.transicao(aviso_valido(op["aviso"]), [tipo, op["dono"], op["id_entidade"]],
                                   op["fonte"], prova=op["prova"])
                else:
                    raise HistoricoInvalido("a etapa não controla retiradas ou conjuntos")
            elif self.etapa == "detalhes" and acao == "detalhado":
                aviso = aviso_valido(op["aviso"])
                atual = self.estado.get("catalogo", aviso)
                exigir(atual and atual["gatilho_detalhes"] == op["gatilho"], "detalhes para outro estado da compra")
                self.estado.put("catalogo", aviso, {**atual, "detalhes_pendentes": False}, aviso)
            elif self.etapa == "texto" and acao == "pagina":
                self.pagina_documento(op)
            elif self.etapa == "indices" and acao == "marcar":
                self.indice(op)
            else:
                raise HistoricoInvalido("operação incompatível com a etapa")
