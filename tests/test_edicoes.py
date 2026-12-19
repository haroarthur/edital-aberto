"""Contrato de edições: fidelidade, cobertura, sinais e recuperação."""
import shutil
import subprocess
import sys
from decimal import Decimal
from pathlib import Path

import pyarrow.parquet as pq
import pytest

from edital_aberto.edicoes import Edicoes
from edital_aberto.historico import UFS, HistoricoInvalido, json_canonico, ler_json

RAIZ = Path(__file__).resolve().parents[1]
CAPTURAS_BOQUIM = "examples/sergipe/captures/boquim"

BOQUIM = "11270608000152-1-000007/2026"
FONTE_LISTA = "https://pncp.gov.br/api/consulta/v1/contratacoes/proposta"
PRIMEIRO = "2026-09-25T15:00:00Z"
DEPOIS = "2026-12-18T15:00:00Z"
HORIZONTE = "2029-12-31"


def ler(caminho):
    return ler_json((RAIZ / caminho).read_bytes())


def boquim(arquivo):
    return ler(f"{CAPTURAS_BOQUIM}/{arquivo}.json")["data"]


def contrato_consulta(contrato):
    campos = ler("tests/fixtures/pncp/limits/contracts_by_date_without_state.json")["resposta"]["primeiro"]
    return {k: v for k, v in contrato.items() if k in campos}


def iniciar(nome, corte, modalidades, ufs=()):
    return dict(acao="iniciar", varredura=nome, corte=corte, data_final=HORIZONTE,
                modalidades=modalidades, ufs=list(ufs))


def pagina(nome, modalidade, dados, *, uf="BR", n=1, total=None, tamanho=50):
    total = len(dados) if total is None else total
    return dict(acao="pagina", varredura=nome, uf=uf, modalidade=modalidade, pagina=n, total=total,
                paginas=max(1, (total + tamanho - 1) // tamanho), tamanho=tamanho, dados=dados,
                status_http=200 if dados else 204, data_final=HORIZONTE, fonte=FONTE_LISTA)


def concluir(nome, *vazias):
    return dict(acao="concluir", varredura=nome, vazias_confirmadas=list(vazias))


def observar(tipo, dados, *, fonte=None, **op):
    return dict(acao="observar", tipo=tipo, dados=dados, fonte=fonte or f"/api/pncp/v1/{tipo}", **op)


class Rodada:
    def __init__(self, raiz):
        self.a = Edicoes(raiz)
        self.edicao = None
        self.cursores = {}

    def lote(self, nome, etapa, ops=(), *, quando=DEPOIS):
        return dict(id=nome, anterior=self.edicao, etapa=etapa, cursor_anterior=self.cursores.get(etapa),
                    cursor=nome, observado_em=quando, operacoes=list(ops))

    def aplicar(self, lote):
        r = self.a.publicar(lote)
        self.edicao = r["edicao"]
        self.cursores[r["etapa"]] = r["cursor"]
        return r

    def gravar(self, nome, etapa, *ops, **kw):
        return self.aplicar(self.lote(nome, etapa, ops, **kw))

    def descobrir(self, *registros, nome="propostas", quando=PRIMEIRO):
        modalidades = sorted({r["modalidadeId"] for r in registros})
        return self.gravar(nome, "listas", iniciar(nome, quando, modalidades),
                           *(pagina(nome, m, [r for r in registros if r["modalidadeId"] == m]) for m in modalidades),
                           concluir(nome), quando=quando)

    def linhas(self, tabela, *, inteira=False):
        id_ = self.edicao
        partes = []
        while id_:
            pasta = self.a.raiz
            m = ler_json((pasta / "manifestos" / f"{id_}.json").read_bytes())
            for arq in m["arquivos"]:
                if arq["tabela"] == tabela:
                    partes.append(pq.ParquetFile(pasta / arq["caminho"]).read().to_pylist())
            id_ = m["anterior"] if inteira else None
        return [linha for parte in reversed(partes) for linha in parte]

    def catalogo(self):
        return dict(self.a.inspecionar("catalogo"))


def test_varredura_salva_union_antes_de_detalhes_e_so_infere_ausencia_com_cobertura(tmp_path):
    compra = boquim("procurement")
    revogada = ler("tests/fixtures/pncp/events/revoked_procurement.json")["contratacao"]
    outra = revogada["numeroControlePNCP"]
    r = Rodada(tmp_path)
    r.gravar("compara", "listas", iniciar("br-estados", PRIMEIRO, [4, 6], UFS),
             pagina("br-estados", 4, [revogada]), pagina("br-estados", 6, []),
             *(pagina("br-estados", m, [compra] if uf == "SE" and m == 6 else
                      [revogada] if uf == "SE" and m == 4 else [], uf=uf) for uf in sorted(UFS) for m in (4, 6)),
             concluir("br-estados", ("BR", 6)), quando=PRIMEIRO)
    catalogo = r.catalogo()
    assert set(catalogo) == {BOQUIM, outra}
    assert catalogo[BOQUIM]["listada"] is True and catalogo[BOQUIM]["elegibilidade"] == "elegivel"
    assert catalogo[BOQUIM]["detalhes_pendentes"] is True
    assert catalogo[outra]["listada"] is True and catalogo[outra]["elegibilidade"] == "revogada"
    m = r.a.verificar()
    assert set(m["etapas"]) == {"listas"}
    assert m["cobertura"]["lacunas"] == [{"motivo": "diferenca_de_listas", "so_estados": 1, "so_nacional": 0}]

    dia2 = "2026-12-15T15:00:00Z"
    r.gravar("so-nacional", "listas", iniciar("s2", dia2, [4, 6]), pagina("s2", 4, [revogada]),
             pagina("s2", 6, []), concluir("s2", ("BR", 6)), quando=dia2)
    assert r.catalogo()[BOQUIM]["listada"] is True

    dia3 = "2026-12-16T15:00:00Z"
    r.gravar("ausente-nos-dois", "listas", iniciar("s3", dia3, [4, 6], UFS),
             pagina("s3", 4, [revogada]), pagina("s3", 6, []),
             *(pagina("s3", m, [revogada] if uf == "SE" and m == 4 else [], uf=uf)
               for uf in sorted(UFS) for m in (4, 6)),
             concluir("s3", ("BR", 6), ("SE", 6)), quando=dia3)
    ausente = r.catalogo()[BOQUIM]
    assert ausente["listada"] is False and ausente["elegibilidade"] == "encerrada"
    assert ausente["visto_primeiro"] == PRIMEIRO
    r.gravar("voltou", "listas", iniciar("s4", DEPOIS, [4, 6]), pagina("s4", 4, []),
             pagina("s4", 6, [compra]), concluir("s4", ("BR", 4)))
    assert r.catalogo()[BOQUIM]["elegibilidade"] == "encerrada"
    assert r.catalogo()[outra]["listada"] is False
    movimentos = [l for l in r.linhas("mudancas", inteira=True) if l["tipo"] == "participacao" and l["aviso"] == BOQUIM]
    assert [l["acao"] for l in movimentos] == ["entrou", "saiu", "voltou"]
    assert [l["anterior"] for l in movimentos] == [None, movimentos[0]["id"], movimentos[1]["id"]]


def test_paginacao_instavel_incompleta_ou_http_404_nao_confirma_varredura(tmp_path):
    uma, outra = [x["contratacao"] for x in ler("examples/sergipe/captures/detail_sample.json")[:2]]
    r = Rodada(tmp_path)
    r.descobrir(uma)
    primeiro = "2026-12-16T15:00:00Z"
    p1 = pagina("duas", 4, [uma], tamanho=1, total=2)
    r.gravar("p1", "listas", iniciar("duas", primeiro, [4]), p1, quando=primeiro)
    recibo = (tmp_path / "atual.json").read_bytes()
    for op, erro in [
        (concluir("duas"), "incompleta"),
        (pagina("duas", 4, [outra], n=2, tamanho=1, total=3), "mudou"),
        (pagina("duas", 4, [uma], n=2, tamanho=1, total=2), "repetido"),
        ({**pagina("duas", 4, [], n=2, tamanho=1, total=2), "status_http": 200}, "truncada"),
        ({**pagina("duas", 4, []), "status_http": 404}, "não confirma"),
    ]:
        with pytest.raises(HistoricoInvalido, match=erro):
            r.gravar("invalido", "listas", op)
        assert (tmp_path / "atual.json").read_bytes() == recibo
    assert outra["numeroControlePNCP"] not in r.catalogo()

    (tmp_path / ".estado.sqlite3").unlink()
    r.gravar("p2", "listas", pagina("duas", 4, [outra], n=2, tamanho=1, total=2), concluir("duas"))
    assert r.catalogo()[outra["numeroControlePNCP"]]["listada"] is True
    r.gravar("vazia", "listas", iniciar("vazia", DEPOIS, [4]), pagina("vazia", 4, []))
    with pytest.raises(HistoricoInvalido, match="inesperadamente vazia"):
        r.gravar("sem-confirmacao", "listas", concluir("vazia"))
    assert r.catalogo()[outra["numeroControlePNCP"]]["listada"] is True


def test_particao_retomada_le_cada_parquet_anterior_uma_vez_sem_reler_pagina_do_lote(tmp_path, monkeypatch):
    a, b, c, d = [x["contratacao"] for x in ler("examples/sergipe/captures/detail_sample.json")[:4]]
    r = Rodada(tmp_path)
    partes = []
    for nome, quando, registros in [("antiga-1", PRIMEIRO, [a, b]),
                                    ("antiga-2", "2026-12-14T15:00:00Z", [c, d])]:
        r.descobrir(*registros, nome=nome, quando=quando)
        partes.append(next(x["sha256"] for x in r.a.verificar()["arquivos"] if x["tabela"] == "conteudos"))
    r.gravar("parte-1", "listas", iniciar("retomar", DEPOIS, [4]),
             pagina("retomar", 4, [a, c, b], tamanho=3, total=4))

    leituras = []
    ler_parte = r.a._parte

    def registrar_parte(info):
        if info["sha256"] in partes:
            leituras.append(info["sha256"])
        return ler_parte(info)

    with monkeypatch.context() as m:
        m.setattr(r.a, "_parte", registrar_parte)
        r.gravar("parte-2", "listas", pagina("retomar", 4, [d], n=2, tamanho=3, total=4))
    assert sorted(leituras) == sorted(partes)
    assert [linha["aviso"] for linha in r.linhas("mudancas") if linha["tipo"] == "lista"] == [
        x["numeroControlePNCP"] for x in [a, c, b, d]
    ]


def test_cnpj_alfanumerico_na_lista_e_nos_donos_dos_documentos(tmp_path):
    """Modelo de dados: um CNPJ com letras não pode interromper a varredura de propostas."""
    def captura(nome):
        texto = (RAIZ / f"{CAPTURAS_BOQUIM}/{nome}.json").read_text()
        return ler_json(texto.replace("11270608000152", "00000000E08G12"))["data"]

    compra = captura("procurement")
    aviso = compra["numeroControlePNCP"]
    r = Rodada(tmp_path)
    r.descobrir(boquim("procurement"), compra)
    assert set(r.catalogo()) == {BOQUIM, aviso}

    operacoes = [observar("compra", compra)]
    for tipo, nome in (("ata", "price_record_1"), ("contrato", "contract_2026_13")):
        dados = captura(nome)
        dono = f"{tipo}:{dados['numeroControlePNCP']}"
        operacoes.append(observar(tipo, dados))
        operacoes.extend(observar("documento", d, aviso=aviso, dono=dono) for d in captura(nome + "_documents"))
    r.gravar("vinculos", "detalhes", *operacoes)
    linhas = r.linhas("mudancas")
    assert {l["aviso"] for l in linhas} == {aviso}
    assert [r.a.conteudo(l["conteudo_sha256"]) for l in linhas] == [op["dados"] for op in operacoes]
    assert [ler_json(l["chave"])[1] for l in linhas if l["tipo"] == "documento"] == [
        f"ata:{aviso}-000001", "contrato:00000000E08G12-2-000013/2026"]


def test_controles_malformados_nao_viram_chaves():
    """Modelo de dados: só as 12 primeiras posições do CNPJ admitem letras maiúsculas."""
    from edital_aberto.historico.identidade import controle_entidade

    for tipo, nome in (("compra", "procurement"), ("ata", "price_record_1"), ("contrato", "contract_2026_13")):
        registro = boquim(nome)
        controle = registro["numeroControlePNCP"]
        for cnpj in ("00000000e08G12", "00000000E08GA2", "00000000E08G1Z", "00000000E08G1", "00000000E08G１２"):
            with pytest.raises(HistoricoInvalido):
                controle_entidade(tipo, {**registro, "numeroControlePNCP": cnpj + controle[14:]})
        for invalido in (controle[:-1], controle + "\n", controle.replace("-0000", "-A000")):
            with pytest.raises(HistoricoInvalido):
                controle_entidade(tipo, {**registro, "numeroControlePNCP": invalido})


def test_boquim_vincula_contratos_tardios_e_resultados_sem_regravacao_da_compra(tmp_path):
    r = Rodada(tmp_path)
    compra = boquim("procurement")
    contrato13, contrato14 = [boquim(f"contract_2026_{n}") for n in (13, 14)]
    c13, c14 = map(contrato_consulta, (contrato13, contrato14))
    campos_compra = ler("tests/fixtures/pncp/scopes/se-engineering/fields.json")["contratacoes_uf"]["campos"]
    consulta = {k: v for k, v in compra.items() if k in campos_compra}
    ata = boquim("price_record_1")
    campos_ata = ler("tests/fixtures/pncp/limits/price_records_by_validity.json")["resposta"]["primeiro"]
    ata_consulta = {k: v for k, v in ata.items() if k in campos_ata}
    ata_consulta.update(numeroControlePNCPAta=ata["numeroControlePNCP"], numeroControlePNCPCompra=BOQUIM)
    f13, f14 = (observar("contrato", d, fonte="/api/consulta/v1/contratos/atualizacao") for d in (c13, c14))
    fa = observar("ata", ata_consulta, fonte="/api/consulta/v1/atas/atualizacao")
    r.gravar("contrato-sem-compra", "contratos", f13, quando="2026-12-10T14:00:00Z")
    assert not r.catalogo() and len(r.a.inspecionar("pendente")) == 1
    r.descobrir(compra, quando="2026-12-11T15:00:00Z")
    [sinal] = [l for l in r.linhas("mudancas") if l["tipo"] in {"sinal_feed", "contrato"}]
    assert (sinal["tipo"], sinal["observado_em"]) == ("sinal_feed", "2026-12-10T14:00:00Z")
    r.gravar("pai", "detalhes", observar("compra", compra))
    r.gravar("compras-sem-mudanca", "compras", observar("compra", consulta, fonte="/api/consulta/v1/contratacoes/atualizacao"))
    assert [l["tipo"] for l in r.linhas("mudancas")] == ["sinal_feed"]
    r.gravar("atas-tardias", "atas", fa)
    r.gravar("contratos-tardios", "contratos", f13, f14)
    assert [l["tipo"] for l in r.linhas("mudancas")] == ["sinal_feed"]
    gatilho = r.catalogo()[BOQUIM]["gatilho_detalhes"]
    resultados = [boquim(f"item_{n}_results")[0] for n in (8026031, 8026032, 8026033)]
    r.gravar("enriquecimento", "detalhes", observar("compra", compra), observar("ata", ata),
             observar("contrato", contrato13), observar("contrato", contrato14),
             *(observar("resultado", d) for d in resultados), dict(acao="detalhado", aviso=BOQUIM, gatilho=gatilho))
    r.gravar("sobreposicao-atas", "atas", fa)
    assert r.linhas("mudancas") == []
    r.gravar("sobreposicao-contratos", "contratos", f13, f14)
    assert r.linhas("mudancas") == [] and r.catalogo()[BOQUIM]["detalhes_pendentes"] is False
    linhas = r.linhas("mudancas", inteira=True)
    assert [l["instante_pncp"] for l in linhas if l["tipo"] == "compra"] == ["2026-11-26T13:06:16"]
    contratos = [l for l in linhas if l["tipo"] == "contrato"]
    assert [(l["aviso"], ler_json(l["chave"])[-1], l["instante_pncp"]) for l in contratos] == [
        (BOQUIM, "11270608000152-2-000013/2026", "2026-12-10T08:41:28"),
        (BOQUIM, "11270608000152-2-000014/2026", "2026-12-10T08:45:29"),
    ]
    conteudos = {l["sha256"]: ler_json(l["json"]) for l in r.linhas("conteudos", inteira=True)}
    assert [conteudos[l["conteudo_sha256"]] for l in contratos] == [contrato13, contrato14]
    assert [conteudos[l["conteudo_sha256"]] for l in linhas if l["tipo"] == "ata"] == [ata]
    assert [conteudos[l["conteudo_sha256"]] for l in linhas if l["tipo"] == "resultado"] == resultados
    assert r.catalogo()[BOQUIM]["objeto"] == compra["objetoCompra"]
    assert r.a.inspecionar("pendente") == []
    etapas = r.a.verificar()["etapas"]
    assert {k: v["cursor"] for k, v in etapas.items()} == dict(listas="propostas", compras="compras-sem-mudanca",
                               atas="sobreposicao-atas", contratos="sobreposicao-contratos", detalhes="enriquecimento")


def test_janelas_de_mudancas_resumem_sem_avancar_corte_incompleto(tmp_path):
    r = Rodada(tmp_path)
    r.descobrir(boquim("procurement"))
    c13, c14 = (boquim(f"contract_2026_{n}") for n in (13, 14))
    janela = dict(acao="pagina", janela="contratos-10", escopo="BR", inicio="2026-12-10", fim="2026-12-10",
                  tamanho=1, total=2, paginas=2, status_http=200, parametros={},
                  fonte="https://pncp.gov.br/api/consulta/v1/contratos/atualizacao")
    r.gravar("primeira-pagina", "contratos", {**janela, "pagina": 1, "dados": [c13]})
    assert r.a.verificar()["cortes_atualizacoes"] == []
    with pytest.raises(HistoricoInvalido, match="repetido"):
        r.gravar("repetida", "contratos", {**janela, "pagina": 2, "dados": [c13]})
    r.gravar("segunda-pagina", "contratos", {**janela, "pagina": 2, "dados": [c14]})
    corte = {"escopo": "BR", "etapa": "contratos", "fim": "2026-12-10", "inicio": "2026-12-10", "janela": "contratos-10"}
    assert r.a.verificar()["cortes_atualizacoes"] == [corte]
    r.gravar("replay-legal", "contratos", {**janela, "pagina": 2, "dados": [c14]})
    assert r.linhas("mudancas") == []
    with pytest.raises(HistoricoInvalido, match="lacuna após o último corte"):
        r.gravar("pulou-dia", "contratos", {**janela, "janela": "contratos-12", "inicio": "2026-12-12",
                 "fim": "2026-12-12", "pagina": 1, "status_http": 204, "total": 0, "paginas": 1, "dados": []})
    assert r.a.verificar()["cortes_atualizacoes"] == [corte]
    gatilho = r.catalogo()[BOQUIM]["gatilho_detalhes"]
    r.gravar("enriquecido", "detalhes", dict(acao="detalhado", aviso=BOQUIM, gatilho=gatilho))
    assert r.catalogo()[BOQUIM]["detalhes_pendentes"] is False


def test_feed_de_atas_da_consulta_preserva_o_registro_e_o_vinculo(tmp_path):
    amostra = ler("tests/fixtures/pncp/limits/price_records_by_validity.json")
    ata = amostra["resposta"]["primeiro"]
    aviso = "45780103000150-1-000001/2023"
    r = Rodada(tmp_path)
    # A resposta de atas dá o vínculo, mas não traz a página de propostas da compra.
    r.descobrir({"numeroControlePNCP": aviso, "modalidadeId": 6})
    janela = dict(acao="pagina", janela="atas-07", escopo="BR", inicio="2023-08-07", fim="2023-08-07",
                  pagina=1, tamanho=50, total=1, paginas=1, status_http=amostra["status"], parametros={},
                  fonte="https://pncp.gov.br/api/consulta/v1/atas/atualizacao", dados=[ata])
    recibo = r.gravar("pagina-atas", "atas", janela)
    [linha] = r.linhas("mudancas")
    assert (linha["tipo"], linha["aviso"], ler_json(linha["chave"])[-1], recibo["sem_vinculo"]) == (
        "sinal_feed", aviso, "45780103000150-1-000001/2023-000001", 0,
    )
    assert r.a.inspecionar("entidade", aviso) == []
    assert r.a.conteudo(linha["prova_sha256"]) == ata
    assert r.a.verificar()["cortes_atualizacoes"][0]["janela"] == "atas-07"
    assert r.gravar("ata-avulsa", "atas", observar("ata", ata))["sem_vinculo"] == 0
    assert r.linhas("mudancas") == []


def test_vinculo_sem_compra_expira_sem_publicar_payload_e_admissao_tardia_busca_detalhes(tmp_path):
    r = Rodada(tmp_path / "origem")
    contrato = boquim("contract_2026_13")
    c13 = contrato_consulta(contrato)
    inicio, depois, fim = (f"2026-12-{d}T15:00:00Z" for d in (10, 11, 14))
    r.gravar("aviso-ausente", "contratos", observar("contrato", c13), quando=inicio)
    [(_, pendente)] = r.a.inspecionar("pendente", BOQUIM)
    assert pendente["observado_em"] == inicio and r.linhas("conteudos") == []
    [linha] = r.linhas("estado")
    assert not {"operacao", "dados"} & ler_json(linha["valor"]).keys()
    r.gravar("corte-simultaneo", "listas", iniciar("mesmo-corte", inicio, [6]), pagina("mesmo-corte", 6, []),
             concluir("mesmo-corte", ("BR", 6)), quando=depois)
    assert r.a.verificar()["recibo"]["pendencias_expiradas"] == 0
    r.gravar("comparacao-com-lacunas", "listas", iniciar("uf-parcial", depois, [6], ["SE"]),
             pagina("uf-parcial", 6, []), pagina("uf-parcial", 6, [], uf="SE"),
             concluir("uf-parcial", ("BR", 6)), quando=depois)
    r.gravar("sobreposicao", "contratos", observar("contrato", c13), quando=fim)
    assert r.a.inspecionar("pendente", BOQUIM)[0][1] == pendente

    espelho = tmp_path / "espelho"
    r.a.exportar(espelho)
    shutil.rmtree(r.a.raiz)
    r.a = Edicoes(tmp_path / "vazio")
    Edicoes(espelho).exportar(r.a.raiz)
    lote = r.lote("expirou", "listas", [iniciar("corte-posterior", depois, [6]), pagina("corte-posterior", 6, []),
                                       concluir("corte-posterior", ("BR", 6))], quando=fim)
    recibo = r.aplicar(lote)
    assert (recibo["pendencias_expiradas"], recibo["sem_vinculo"]) == (1, 0)
    assert r.a.publicar(lote) == recibo and r.a.inspecionar("pendente") == []
    assert r.catalogo() == {}
    assert r.descobrir(boquim("procurement"), quando=fim)["pendencias_expiradas"] == 0
    assert r.catalogo()[BOQUIM]["detalhes_pendentes"] is True
    assert r.a.inspecionar("entidade", BOQUIM) == []
    r.gravar("detalhe-pos-admissao", "detalhes", observar("contrato", contrato))
    [(_, atual)] = r.a.inspecionar("entidade", BOQUIM)
    assert r.a.conteudo(atual["conteudo_sha256"]) == contrato


def test_aditivo_e_correcao_retida_em_ordem_reutilizam_conteudo(tmp_path):
    f = ler("examples/sergipe/captures/contract_with_amendments.json")
    contrato = f["contrato"]
    id_ = f["contratacao_numeroControlePNCP"]
    r = Rodada(tmp_path)
    # A amostra de Pedrinhas só traz o ID e a data da compra, não a antiga página de propostas.
    r.descobrir({"numeroControlePNCP": id_, "modalidadeId": 4, "dataPublicacaoPncp": f["contratacao_dataPublicacaoPncp"]})
    dono = f"contrato:{contrato['numeroControlePNCP']}"
    r.gravar("inicial", "detalhes", observar("contrato", contrato))
    r.gravar("aditivos", "detalhes", *(observar("termo", t, aviso=id_, dono=dono) for t in f["termos"]))
    aditivo = f["termos"][0]
    corrigido = Decimal("2496306.66")
    assert contrato["valorInicial"] + aditivo["valorAcrescido"] == corrigido
    # A troca usa os dois valores observados; a volta testa a ordem, não afirma outra retificação no PNCP.
    r.gravar("corrigido", "detalhes", observar("contrato", {**contrato, "valorGlobal": corrigido}))
    r.gravar("reversao", "detalhes", observar("contrato", contrato))
    mudancas = r.linhas("mudancas", inteira=True)
    eventos = [l for l in mudancas if l["tipo"] == "contrato"]
    assert [(l["acao"], l["anterior"]) for l in eventos] == [
        ("incluida", None), ("alterada", eventos[0]["id"]), ("alterada", eventos[1]["id"]),
    ]
    conteudos = {l["sha256"]: ler_json(l["json"]) for l in r.linhas("conteudos", inteira=True)}
    assert [conteudos[e["conteudo_sha256"]]["valorGlobal"] for e in eventos] == [
        Decimal("2323648.64"), corrigido, Decimal("2323648.64"),
    ]
    assert [conteudos[e["conteudo_sha256"]]["sequencialTermoContrato"] for e in mudancas if e["tipo"] == "termo"] == list(range(1, 8))
    assert r.linhas("conteudos") == []


def test_retirada_real_preserva_prova_e_reativacao_tem_outra_revisao(tmp_path):
    f = ler("tests/fixtures/pncp/events/deleted_document.json")
    evento = f["evento_historico"]
    id_ = "13104740000110-1-000145/2026"
    r = Rodada(tmp_path)
    # O log de retirada identifica a compra e o documento, mas não inclui a listagem antiga.
    r.descobrir({"numeroControlePNCP": id_, "modalidadeId": 6})
    doc = dict(sequencialDocumento=evento["documentoSequencial"], titulo=evento["documentoTitulo"],
               url=f["HEAD_arquivos_excluidos"]["url"])
    r.gravar("documento", "detalhes", observar("documento", doc, aviso=id_))
    with pytest.raises(HistoricoInvalido, match="incompleto"):
        r.gravar("falha", "detalhes", dict(acao="conjunto", tipo="documento", aviso=id_, dono="compra",
                                            dados=[], total=1, fonte="/arquivos"))
    r.gravar("removido", "detalhes", dict(acao="retirar", tipo="documento", aviso=id_, dono="compra",
                                           id_entidade=doc["sequencialDocumento"], fonte="/historico", prova=evento))
    assert r.a.inspecionar("entidade", id_)[0][1]["ativo"] is False
    provas = {l["sha256"]: ler_json(l["json"]) for l in r.linhas("conteudos", inteira=True)}
    retirada = r.linhas("mudancas")[0]
    assert provas[retirada["prova_sha256"]] == evento
    r.gravar("retorno", "detalhes", observar("documento", doc, aviso=id_))
    docs = [l for l in r.linhas("mudancas", inteira=True) if l["tipo"] == "documento"]
    assert [d["acao"] for d in docs] == ["incluida", "retirada", "reativada"]
    assert docs[2]["anterior"] == docs[1]["id"] != docs[0]["id"]
    assert docs[2]["conteudo_sha256"] == docs[0]["conteudo_sha256"]


def test_citacao_de_pagina_permanece_no_documento_e_na_compra_originais(tmp_path):
    real = ler("examples/sergipe/captures/detail_sample.json")[2]
    compra, id_ = real["contratacao"], real["numeroControlePNCP"]
    doc = next(d for d in real["arquivos"] if d["sequencialDocumento"] == 26)
    leitura = ler("examples/sergipe/award_page.json")
    r = Rodada(tmp_path)
    r.descobrir(compra)
    r.gravar("metadados", "detalhes", observar("compra", compra), observar("documento", doc, aviso=id_))
    revisoes = {m["tipo"]: m["id"] for m in r.linhas("mudancas")}
    op = dict(acao="pagina", aviso=id_, revisao_documento=revisoes["documento"],
              revisao_compra=revisoes["compra"], dados=leitura)
    r.gravar("texto", "texto", op)
    assert r.linhas("mudancas")[0]["acao"] == "disponivel"
    res = dict(acao="conjunto", tipo="documento", aviso=id_, dono="compra", dados=[], total=0, fonte="/arquivos")
    r.gravar("ausente", "detalhes", res)
    r.gravar("ilegivel", "texto", {**op, "dados": {k: leitura[k] for k in ("parte", "localizador")} | {"estado": "ilegivel"}})
    [(pk, pagina_atual)] = r.a.inspecionar("pagina", id_)
    assert pk == [id_, "pagina", revisoes["documento"], revisoes["compra"], "", "página 1"]
    assert pagina_atual["estado"] == "ilegivel"
    conteudos = {l["sha256"]: ler_json(l["json"]) for l in r.linhas("conteudos", inteira=True)}
    assert conteudos[pagina_atual["ultima_leitura"]] == leitura
    trocada = {**leitura, "fonte_original": real["arquivos"][0]["url"]}
    with pytest.raises(HistoricoInvalido, match="fonte diferente"):
        r.gravar("texto-de-outro-documento", "texto", {**op, "dados": trocada})
    r.gravar("documento-de-volta", "detalhes", observar("documento", doc, aviso=id_))
    assert r.linhas("mudancas")[0]["id"] != revisoes["documento"]
    assert r.a.inspecionar("pagina", id_)[0][0][2] == revisoes["documento"]


def test_edicao_resiste_a_interrupcao_repeticao_recuo_e_espelho_corrompido(tmp_path, monkeypatch):
    r = Rodada(tmp_path / "primario")
    compra = boquim("procurement")
    inicial = r.descobrir(compra)
    lote = r.lote("pai", "compras", [observar("compra", compra)])
    publicar = r.a._trocar_ponteiro

    def interrupcao(recibo):
        raise OSError("interrupção antes de tornar a edição visível")

    with monkeypatch.context() as m:
        m.setattr(r.a, "_trocar_ponteiro", interrupcao)
        with pytest.raises(OSError, match="antes"):
            r.aplicar(lote)
    assert r.a.verificar()["recibo"]["lote"] == "propostas"
    assert "compras" not in r.a.verificar()["etapas"]

    def resposta_perdida(recibo):
        publicar(recibo)
        raise OSError("resposta perdida depois do ponteiro")

    with monkeypatch.context() as m:
        m.setattr(r.a, "_trocar_ponteiro", resposta_perdida)
        with pytest.raises(OSError, match="depois"):
            r.aplicar(lote)
    pai = r.aplicar(lote)
    assert r.aplicar(lote) == pai
    with pytest.raises(HistoricoInvalido, match="ID de lote"):
        r.aplicar({**lote, "cursor": "outro"})
    with pytest.raises(HistoricoInvalido, match="predecessor"):
        r.aplicar({**lote, "id": "concorrente"})
    indice = r.gravar("indice", "indices", dict(acao="marcar", nome="licitacoes", versao="tantivy-v1", ate_geracao=1))
    manifesto = r.a.verificar()
    assert manifesto["indices"] == {"licitacoes": {"ate_geracao": 1, "versao": "tantivy-v1"}}
    assert manifesto["etapas"]["compras"]["geracao"] == 2

    espelho = tmp_path / "espelho"
    assert r.a.exportar(espelho) == indice
    assert not (espelho / ".estado.sqlite3").exists()
    assert r.a.restaurar_ponteiro(indice["edicao"], inicial["edicao"]) == inicial
    assert r.a.inspecionar("entidade") == []
    assert r.aplicar(lote) == pai
    shutil.rmtree(r.a.raiz)

    restaurado = tmp_path / "runner-vazio"
    assert Edicoes(espelho).exportar(restaurado) == indice
    assert Edicoes(restaurado).publicar(lote) == pai
    assert dict(Edicoes(restaurado).inspecionar("catalogo"))[BOQUIM]["objeto"] == compra["objetoCompra"]
    arquivo = ler_json((espelho / "manifestos" / f"{pai['edicao']}.json").read_bytes())["arquivos"][0]["caminho"]
    alvo = espelho / arquivo
    dados = alvo.read_bytes()
    alvo.write_bytes(dados[:10] + bytes([dados[10] ^ 1]) + dados[11:])
    recusado = tmp_path / "restauracao-recusada"
    with pytest.raises(HistoricoInvalido, match="SHA-256"):
        Edicoes(espelho).exportar(recusado)
    assert not recusado.exists()
    assert Edicoes(restaurado).verificar() == manifesto


def test_cli_restaura_e_continua_sem_cache_de_runner(tmp_path):
    def cli(raiz, *args):
        return subprocess.run([sys.executable, "-m", "edital_aberto.edicoes", str(raiz), *map(str, args)], cwd=RAIZ,
                              capture_output=True, text=True, check=True).stdout

    compra = boquim("procurement")
    original = tmp_path / "original"
    r = Rodada(original)
    lote = r.lote("inicial", "listas", [iniciar("br", PRIMEIRO, [6]), pagina("br", 6, [compra]), concluir("br")])
    entrada = tmp_path / "inicial.json"
    entrada.write_text(json_canonico(lote))
    recibo1 = ler_json(cli(original, "aplicar", entrada))
    saida = tmp_path / "independente"
    assert ler_json(cli(original, "exportar", saida)) == recibo1
    novo = tmp_path / "novo-runner"
    assert ler_json(cli(saida, "restaurar", novo)) == recibo1
    r.edicao = recibo1["edicao"]
    lote2 = r.lote("pendente", "compras", [observar("compra", compra)])
    entrada.write_text(json_canonico(lote2))
    direto = ler_json(cli(original, "aplicar", entrada))
    shutil.rmtree(original)
    shutil.rmtree(saida)
    r2 = ler_json(cli(novo, "aplicar", entrada))
    assert r2 == direto
    assert (r2["anterior"], r2["cursor"], r2["contagens"]["mudancas"]) == (recibo1["edicao"], "pendente", 1)
    assert ler_json(cli(novo, "verificar"))["etapas"]["listas"]["cursor"] == "inicial"
