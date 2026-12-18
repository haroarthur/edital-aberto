"""Critério do dossiê: seguir as fontes de cada alteração sem completar lacunas por inferência."""
import hashlib
import shutil
from decimal import Decimal

import pytest

from edital_aberto.cli import exemplo
from edital_aberto.coleta.respostas import Resposta
from edital_aberto.dossie import comparar, dossie, verificar
from edital_aberto.edicoes import Edicoes
from edital_aberto.historico import HistoricoInvalido, json_canonico, ler_json
from test_edicoes import BOQUIM, Rodada, boquim, ler, observar

PEDRINHAS = "13098736000196-1-000136/2025"
CUMBE = "13112289000182-1-000010/2026"


@pytest.fixture
def replay(tmp_path):
    dados = exemplo(tmp_path)
    return Edicoes(tmp_path / "acervo"), dados["de"], dados["ate"]


def test_dossie_reconcilia_contratos_resultados_e_documentos_sem_inventar_o_quarto(replay):
    acervo, de, ate = replay
    with acervo.leitura_verificada(ate) as leitura:
        d = comparar(BOQUIM, de, leitura)["dossie"]
    registros = {r["revisao"]: r for r in d["registros"]}
    mudancas = [registros[m["revisao"]] for m in d["mudancas"]]
    assert [r["tipo"] for r in mudancas] == ["contrato", "documento", "contrato", "documento"]
    assert [c["dados"] for c in mudancas[::2]] == [boquim(f"contrato_2026_{n}") for n in (13, 14)]
    for c in mudancas[::2]:
        assert c["observado_em"] != c["dados"]["dataPublicacaoPncp"]
        assert c["edicao"] == ate
        assert hashlib.sha256(json_canonico(c["dados"]).encode()).hexdigest() == c["sha256"]
    documentos = [tuple(r["chave"]) for r in registros.values() if r["tipo"] == "documento"]
    assert len(set(documentos)) == 12
    assert len({dono for _, dono, numero in documentos if numero == 1}) == 5
    assert [r["valor"] for r in d["informados"]] == [Decimal("135.10"), Decimal("37.10"), 98]
    [soma] = d["calculados"]
    assert soma["valor"] == Decimal("110.00")
    assert [registros[r["revisao"]]["chave"] for r in soma["entradas"]] == [
        ["resultado", f"item:{i}", 1] for i in (8026031, 8026032, 8026033)]
    [falta] = [l for l in d["lacunas"] if "8026034" in l["motivo"]]
    assert registros[falta["revisao"]]["dados"]["itemNumero"] == 8026034
    assert "Preço e fornecedor desconhecidos" in falta["motivo"]


def test_sete_termos_nao_substituem_valor_informado_e_correcoes_nao_inventam_campos(replay):
    acervo, de, ate = replay
    with acervo.leitura_verificada(ate) as leitura:
        d = comparar(PEDRINHAS, de, leitura)["dossie"]
        cumbe = comparar(CUMBE, de, leitura)["dossie"]
    termos = [r for r in d["registros"] if r["tipo"] == "termo"]
    assert [m["revisao"] for m in d["mudancas"]] == [r["revisao"] for r in termos]
    assert [r["chave"][-1] for r in termos] == list(range(1, 8))
    assert d["informados"][0]["valor"] == Decimal("2323648.64")
    assert d["calculados"][0]["valor"] == Decimal("2496306.66")
    correcoes = {l["revisao"] for l in cumbe["lacunas"] if l.get("categoria") == "Contratação"}
    assert len(correcoes) == 3
    assert correcoes <= {m["revisao"] for m in cumbe["mudancas"] if m["classe"] == "retificacao_informada" and not m["campos"]}


def test_verifica_dossie_completo_sem_edicao_de_origem(replay):
    acervo, _, ate = replay
    with acervo.leitura_verificada(ate) as leitura:
        documento = ler_json(json_canonico(dossie(BOQUIM, leitura)))
    assert verificar(documento, acervo)
    documento["dossie"]["registros"].pop()
    with pytest.raises(HistoricoInvalido, match="diverge"):
        verificar(documento, acervo)


def test_comparacao_restaura_e_rejeita_outro_ancestral_campo_ou_calculo(replay, tmp_path):
    acervo, de, ate = replay
    with acervo.leitura_verificada(ate) as leitura:
        comparacao = comparar(BOQUIM, de, leitura)
        outra = Rodada(tmp_path / "outra").descobrir(boquim("contratacao"))["edicao"]
        with pytest.raises(HistoricoInvalido, match="ancestral"):
            comparar(BOQUIM, outra, leitura)
    acervo.exportar(tmp_path / "copia")
    shutil.rmtree(acervo.raiz)
    copia = Edicoes(tmp_path / "copia")
    assert verificar(comparacao, copia)
    for parte, campo in (("registros", "fonte"), ("calculados", "valor")):
        adulterada = ler_json(json_canonico(comparacao))
        adulterada["dossie"][parte][0][campo] += "x" if parte == "registros" else Decimal("0.01")
        with pytest.raises(HistoricoInvalido, match="diverge"):
            verificar(adulterada, copia)


def test_troca_de_documentos_numero_um_entre_donos_e_recusada(replay):
    acervo, de, ate = replay
    r = Rodada(acervo.raiz)
    r.edicao = ate
    r.cursores["detalhes"] = acervo.verificar()["etapas"]["detalhes"]["cursor"]
    for i, j in [(1, 2), (2, 1)]:
        dono = "ata:" + boquim(f"ata_{i}")["numeroControlePNCP"]
        doc = boquim(f"ata_{j}_arquivos")[0]
        with pytest.raises(HistoricoInvalido, match="outro dono"):
            r.gravar("troca", "detalhes", observar("documento", doc, dono=dono, aviso=BOQUIM))


def test_mudanca_e_volta_preservam_nulo_ausencia_e_sinal(tmp_path):
    r = Rodada(tmp_path)
    compra = boquim("contratacao")
    r.descobrir(compra)
    de = r.gravar("original", "detalhes", observar("compra", compra))["edicao"]
    campo = next(k for k, v in compra.items() if v is None)
    parcial = {k: v for k, v in compra.items() if k != campo}
    r.gravar("feed", "compras", observar("compra", parcial))
    r.gravar("sem-campo", "detalhes", observar("compra", parcial))
    ate = r.gravar("volta", "detalhes", observar("compra", compra))["edicao"]
    with r.a.leitura_verificada(ate) as leitura:
        mudancas = comparar(BOQUIM, de, leitura)["dossie"]["mudancas"]
    assert [m["classe"] for m in mudancas] == ["sinal", "correcao", "correcao"]
    assert [m["campos"] for m in mudancas[1:]] == [
        [dict(campo="/" + campo, antes=True, depois=False)], [dict(campo="/" + campo, antes=False, depois=True)]]


def test_resposta_http_local_equivale_a_captura_sem_perder_decimais():
    captura = ler("samples/entidades/11270608000152-2026-7/itens.json")
    corpo = json_canonico(captura["data"]).encode()
    http = Resposta.http(captura["_url"], captura["_status"], corpo, captura["_params"])
    assert http.observar("item", BOQUIM) == Resposta.salva(captura).observar("item", BOQUIM)
    assert isinstance(http.dados[0]["valorUnitarioEstimado"], Decimal)
