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
    return {"c": amostra("contratacao"), "itens": amostra("itens"), "resultados": resultados,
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


def test_queda_longa_da_api_pausa_e_retoma_sem_parar_a_coleta(monkeypatch):
    """Pedido da capitã: uma queda longa do PNCP (503 como o de 11/11) pausa e retoma sozinha."""
    resposta_real = json.loads((ENT / "itens.json").read_text())["data"]
    chamadas, pausas = [], []

    def api(url, params=None, **kw):
        chamadas.append(url)
        return (503, None) if len(chamadas) <= 4 else (200, resposta_real)

    monkeypatch.setattr(coleta.pncp, "get_json", api)
    monkeypatch.setattr(coleta.time, "sleep", pausas.append)
    assert len(coleta.get_lista("https://pncp.gov.br/api/pncp/x/itens")) == 4
    assert pausas == [60.0, 120.0, 240.0, 480.0]


def test_queda_alem_do_limite_devolve_o_erro(monkeypatch):
    monkeypatch.setattr(coleta.pncp, "get_json", lambda *a, **k: (503, None))
    monkeypatch.setattr(coleta.time, "sleep", lambda s: None)
    try:
        coleta.get_lista("https://pncp.gov.br/api/pncp/x/itens")
    except RuntimeError as e:
        assert "503" in str(e)
    else:
        raise AssertionError("deveria desistir depois de PAUSA_TOTAL")


def test_unidade_que_falha_vira_pendente_e_a_proxima_rodada_refaz(tmp_path, monkeypatch):
    """Pedido da capitã: queda do PNCP não pode parar a carga nem perder trabalho; a unidade é refeita depois."""
    caiu = {"valor": True}

    def listar(rota, params, modalidades, uf):
        if modalidades == [1] and caiu["valor"]:
            raise RuntimeError("503")
        return {}

    monkeypatch.setattr(coleta, "listar", listar)
    args = coleta.argparse.Namespace(saida=str(tmp_path / "d"), estado=str(tmp_path / "e.json"), uf="SE",
                                     modalidade="1,6", de="20261111", ate="20261117", processos=1,
                                     rota="publicacao", abertas=False)
    estado = coleta.rodada(args, AGORA)
    assert estado["pendentes"] == [["publicacao", "20261111", "20261117", 1]]
    assert estado["ultima_data"] == "20261117"

    caiu["valor"] = False
    args.de = None
    assert coleta.rodada(args, AGORA)["pendentes"] == []
