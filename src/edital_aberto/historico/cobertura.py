import datetime as dt

from .identidade import (FEEDS, UFS, HistoricoInvalido, aviso_valido, controle_entidade,
                         elegibilidade, exigir, hash_json, instante, json_canonico)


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


class Cobertura:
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
