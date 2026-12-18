import hashlib

from .contrato import Estado, Lote
from .cobertura import Cobertura
from .identidade import (CONJUNTOS, FEEDS, SHA, TIPOS, HistoricoInvalido, aviso_valido, chave_entidade,
                         elegibilidade, exigir, hash_json, instante, instante_fonte, json_canonico, mais_antigo)
from .vinculos import conferir_dono, vinculo


class Historico(Cobertura):
    def __init__(self, estado: Estado, lote: Lote, geracao: int):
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

    def referencia(self, op):
        # Uma captura avulsa não prova participação em uma lista de propostas.
        dados = op["dados"]
        aviso = aviso_valido(dados["numeroControlePNCP"])
        exigir(not self.estado.get("catalogo", aviso), "referência repetida")
        sha = self.guardar(dados)
        entrada = self.emitir("referencia", aviso, aviso, "admitido", op["fonte"], sha=sha)
        self.estado.put("catalogo", aviso, dict(aviso=aviso, visto_primeiro=self.agora,
            listada=None, ultima_lista=None, detalhes_pendentes=True, gatilho_detalhes=entrada,
            recorte=op["recorte"]), aviso)
        self.catalogar(aviso, dados, sha, None, self.agora)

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
        aviso = vinculo(tipo, op, dados)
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
        conferir_dono(self.estado, aviso, tipo, dono, dados, op["fonte"])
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
            elif self.etapa == "detalhes" and acao == "referencia":
                self.referencia(op)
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
