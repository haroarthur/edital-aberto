"""Testes do coletor com respostas reais guardadas em samples/ (intenção: tarefa banco-coleta do PNR-6)."""
import copy
import json
import sys
from pathlib import Path

import pyarrow.parquet as pq

RAIZ = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(RAIZ / "coletor"), str(RAIZ / "scripts")]
import coleta  # noqa: E402
import esquema  # noqa: E402
from armazem import Armazem  # noqa: E402

ENT = RAIZ / "samples/entidades/11270608000152-2026-7"
AGORA = "2026-12-16T12:00:00Z"
NC = "11270608000152-1-000007/2026"


def amostra(nome):
    return json.loads((ENT / f"{nome}.json").read_text())["data"]


def pacote():
    docs = [("contratacao", d, 100 + d["sequencialDocumento"]) for d in amostra("contratacao_arquivos")]
    resultados = [r for i in amostra("itens") if (ENT / f"item_{i['numeroItem']}_resultados.json").exists() for r in amostra(f"item_{i['numeroItem']}_resultados")]
    return {"c": amostra("contratacao"), "completo": True, "itens": amostra("itens"), "resultados": resultados,
            "atas": amostra("atas")["data"], "historico": amostra("contratacao_historico"),
            "contratos": [(c, []) for c in amostra("contratos_da_contratacao")["data"]], "docs": docs}


def test_valor_atual_soma_os_termos_do_contrato_real():
    e = json.loads((RAIZ / "samples/eventos/contrato_com_termos.json").read_text())
    assert esquema.valor_atual_derivado(e["contrato"], e["termos"]) == 2496306.66


def test_aplicar_grava_tabelas_e_segunda_rodada_nao_muda_nada(tmp_path):
    a = Armazem(tmp_path)
    coleta.aplicar(a, pacote(), False, AGORA)
    assert a.salvar() == [f"{t}/2026-09" for t in
                          ["ata", "contratacao", "contratacao_versao", "contrato", "documento",
                           "evento_historico", "item", "resultado"]]
    c = pq.read_table(tmp_path / "contratacao/2026-09.parquet").to_pylist()[0]
    assert (c["numero_controle_pncp"], c["uf"], c["valor_total_estimado"]) == (NC, "SE", 71.0)
    assert c["payload_sha256"] == esquema.sha256(amostra("contratacao"))
    assert len(pq.read_table(tmp_path / "item/2026-09.parquet")) == 4

    b = Armazem(tmp_path)
    coleta.aplicar(b, pacote(), False, "2026-12-17T12:00:00Z")
    assert b.salvar() == []


def test_hash_novo_cria_versao_e_documento_que_some_fica_inativo(tmp_path):
    a = Armazem(tmp_path)
    coleta.aplicar(a, pacote(), False, AGORA)
    a.salvar()
    p = pacote()
    p["c"] = copy.deepcopy(p["c"])
    p["c"]["situacaoCompraNome"] = "Revogada"
    sumido = p["docs"].pop(0)[1]["sequencialDocumento"]
    b = Armazem(tmp_path)
    coleta.aplicar(b, p, False, "2026-12-17T12:00:00Z")
    b.salvar()
    assert len(pq.read_table(tmp_path / "contratacao_versao/2026-09.parquet")) == 2
    docs = {d["sequencial"]: d for d in pq.read_table(tmp_path / "documento/2026-09.parquet").to_pylist()}
    assert len(docs) == 8
    assert (docs[sumido]["ativo"], docs[sumido]["sumiu_em"]) == (False, "2026-12-17T12:00:00Z")
    assert all(d["ativo"] for s, d in docs.items() if s != sumido)


def test_resultados_vem_numa_chamada_sem_paginacao(monkeypatch):
    """Bug: /resultados ignora pagina e devolvia a mesma lista para sempre (1.649 páginas na carga de SE)."""
    resposta_real = amostra("item_8026031_resultados")
    chamadas = []

    def api(url, params=None, **kw):
        chamadas.append(params)
        return 200, resposta_real

    monkeypatch.setattr(coleta.pncp, "get_json", api)
    assert coleta.get_lista(f"{coleta.P}/orgaos/11270608000152/compras/2026/7/itens/8026031/resultados") == resposta_real
    assert chamadas == [None]


def args_rodada(tmp_path, de="20261111"):
    return coleta.argparse.Namespace(saida=str(tmp_path / "d"), estado=str(tmp_path / "e.json"), uf="SE",
                                     modalidade="1,6", de=de, ate="20261117", processos=1,
                                     rota="publicacao", abertas=False)


def test_unidade_que_falha_com_a_api_no_ar_vira_pendente_e_a_proxima_rodada_refaz(tmp_path, monkeypatch):
    """Pedido da capitã: uma falha isolada não para a carga nem perde trabalho; a unidade é refeita depois."""
    falha = {"ativa": True}
    listadas = []

    def listar(rota, params, modalidades, uf):
        if modalidades == [1] and falha["ativa"]:
            raise RuntimeError("500")
        listadas.append((params["dataInicial"], modalidades))
        return {}

    monkeypatch.setattr(coleta, "listar", listar)
    monkeypatch.setattr(coleta, "api_no_ar", lambda: True)
    estado = coleta.rodada(args_rodada(tmp_path), AGORA)
    assert estado["pendentes"] == [["publicacao", "20261111", "20261117", 1]]
    assert estado["proxima_data"] == "20261118"

    falha["ativa"] = False
    listadas.clear()
    assert coleta.rodada(args_rodada(tmp_path, de=None), AGORA)["pendentes"] == []
    assert listadas == [("20261111", [1])]


def test_pncp_fora_do_ar_para_a_rodada_e_a_proxima_execucao_retoma(tmp_path, monkeypatch):
    """Pedido da capitã: a queda de 17/12 (503 na API de consulta) não pode parar a carga de vez."""
    fora = {"ativa": True}
    listadas = []

    def listar(rota, params, modalidades, uf):
        if fora["ativa"]:
            raise RuntimeError("503")
        listadas.append((params["dataInicial"], modalidades))
        return {}

    monkeypatch.setattr(coleta, "listar", listar)
    monkeypatch.setattr(coleta, "api_no_ar", lambda: not fora["ativa"])
    estado = coleta.rodada(args_rodada(tmp_path), AGORA)
    assert estado["situacao"].startswith("parada")
    assert (estado["proxima_data"], estado["pendentes"]) == ("20261111", [])

    fora["ativa"] = False
    estado = coleta.rodada(args_rodada(tmp_path, de=None), AGORA)
    assert (estado["situacao"], estado["proxima_data"]) == ("concluida", "20261118")
    assert listadas == [("20261111", [1]), ("20261111", [6])]
    assert coleta.rodada(args_rodada(tmp_path, de=None), AGORA)["situacao"] == "em dia"


class PoolNoProcesso:
    def __init__(self, n):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def imap_unordered(self, f, tarefas):
        return map(f, tarefas)


def rodada_com_abertas(tmp_path, monkeypatch, por_rota, gravada_aberta=True):
    """Rodada D+1 de 16/12 sobre a contratação real de samples/ já gravada; devolve o estado e os
    pedidos de detalhe (completo ou só /historico e /arquivos)."""
    completo = pacote()
    completo["docs"] += [("ata:1", d, 200 + d["sequencialDocumento"]) for d in amostra("ata_1_arquivos")]
    a = Armazem(tmp_path / "d")
    coleta.aplicar(a, completo, gravada_aberta, AGORA)
    a.salvar()
    pedidos = []

    def detalhar(tarefa):
        c, _, tudo = tarefa
        pedidos.append(tudo)
        if tudo:
            return {**completo, "c": c}
        so_contratacao = [x for x in completo["docs"] if x[0] == "contratacao"]
        return {"c": c, "completo": False, "historico": completo["historico"], "docs": so_contratacao}

    monkeypatch.setattr(coleta, "Pool", PoolNoProcesso)
    monkeypatch.setattr(coleta, "detalhar", detalhar)
    monkeypatch.setattr(coleta, "listar", lambda rota, params, modalidades, uf: por_rota.get(rota, {}))
    args = coleta.argparse.Namespace(saida=str(tmp_path / "d"), estado=str(tmp_path / "e.json"), uf="SE",
                                     modalidade="6", de="20261216", ate="20261216", processos=1,
                                     rota="atualizacao", abertas="proposta" in por_rota)
    estado = coleta.rodada(args, "2026-12-17T12:00:00Z")
    linha = pq.read_table(tmp_path / "d/contratacao/2026-09.parquet").to_pylist()[0]
    return estado, pedidos, linha


def test_atualizacao_de_uma_aberta_nao_a_marca_como_fechada(tmp_path, monkeypatch):
    """Bug da segunda rodada de SE: a passada por /atualizacao gravava aberta=false e a de /proposta
    voltava para true, reescrevendo o mês; só /proposta decide se está aberta."""
    retificada = {**amostra("contratacao"), "situacaoCompraNome": "Suspensa"}
    estado, pedidos, linha = rodada_com_abertas(tmp_path, monkeypatch, {"atualizacao": {NC: retificada}})
    assert (linha["aberta"], linha["situacao_nome"], pedidos) == (True, "Suspensa", [True])


def test_aberta_sem_mudanca_recoleta_so_historico_e_arquivos_e_nada_e_gravado(tmp_path, monkeypatch):
    """Plano do PNR-6: /historico e /arquivos das abertas todo dia; segunda rodada grava só o que mudou."""
    estado, pedidos, linha = rodada_com_abertas(tmp_path, monkeypatch, {"proposta": {NC: amostra("contratacao")}})
    assert (pedidos, estado["arquivos_gravados"], linha["aberta"]) == ([False], 0, True)
    docs = pq.read_table(tmp_path / "d/documento/2026-09.parquet").to_pylist()
    assert {d["dono"] for d in docs} == {"contratacao", "ata:1"} and all(d["ativo"] for d in docs)


def test_aberta_que_sai_da_lista_de_proposta_fica_fechada(tmp_path, monkeypatch):
    """Plano do PNR-6: o índice guarda as contratações abertas; a que encerrou não pode ficar aberta."""
    estado, pedidos, linha = rodada_com_abertas(tmp_path, monkeypatch, {"proposta": {}})
    assert (pedidos, linha["aberta"], estado["arquivos_gravados"]) == ([], False, 1)
