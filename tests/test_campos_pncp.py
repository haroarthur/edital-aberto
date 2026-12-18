"""A edição de código mantém os campos do PNCP usados no caso de Boquim (PNR-31)."""

import json

import pyarrow.parquet as pq

from test_coletor import AGORA, Armazem, amostra, coleta, pacote


def test_boquim_mantem_objeto_e_fornecedores_com_payload_completo(tmp_path):
    compra = amostra("contratacao")
    resultados = [amostra(f"item_{numero}_resultados")[0] for numero in (8026031, 8026032, 8026033)]
    contratos = amostra("contratos_da_contratacao")["data"]

    armazem = Armazem(tmp_path)
    coleta.aplicar(armazem, pacote(), False, AGORA)
    armazem.salvar()

    def tabela(nome):
        return pq.read_table(tmp_path / nome / "2026-09.parquet").to_pylist()

    (linha,) = tabela("contratacao")
    assert linha["objeto"] == compra["objetoCompra"]
    assert json.loads(linha["payload_json"]) == compra
    for nome, chave, fontes in (
        ("resultado", "numeroItem", resultados),
        ("contrato", "numeroControlePNCP", contratos),
    ):
        esperado = {fonte[chave]: (fonte["nomeRazaoSocialFornecedor"], fonte["niFornecedor"], fonte)
                    for fonte in fontes}
        encontrado = {}
        for linha in tabela(nome):
            fonte = json.loads(linha["payload_json"])
            encontrado[fonte[chave]] = (linha["nome_fornecedor"], linha["ni_fornecedor"], fonte)
        assert encontrado == esperado
