"""Fatos referenciados por revisão e ponteiro JSON (RFC 6901)."""
from decimal import Decimal, localcontext

from ..historico import json_canonico


def diferencas(antes, depois, caminho=""):
    if isinstance(antes, dict) and isinstance(depois, dict):
        for campo in sorted(antes.keys() | depois.keys()):
            local = caminho + "/" + campo.replace("~", "~0").replace("/", "~1")
            if campo not in antes or campo not in depois:
                yield dict(campo=local, antes=campo in antes, depois=campo in depois)
            else:
                yield from diferencas(antes[campo], depois[campo], local)
    elif json_canonico(antes) != json_canonico(depois):
        yield dict(campo=caminho, antes=True, depois=True)


def citar(registro, campo):
    return dict(revisao=registro["revisao"], campo="/" + campo)


def dinheiro(valor):
    return "R$ " + format(valor, ",.2f").translate(str.maketrans(",.", ".,"))


def calculo(nome, regra, entradas):
    valores = [Decimal(r["dados"][campo]) for r, campo in entradas]
    with localcontext() as ctx:
        # Alinhar todos os expoentes antes de somar, mesmo com centavos e valores muito grandes.
        ctx.prec = max(v.adjusted() for v in valores) - min(v.as_tuple().exponent for v in valores) + len(str(len(valores))) + 1
        soma = sum(valores, Decimal(0))
    return dict(nome=nome, regra=regra, valor=soma, exibicao=dinheiro(soma),
                entradas=[citar(r, campo) for r, campo in entradas])


def apurar(ativos):
    informados, calculados, lacunas = [], [], []
    resultados, contratos, termos = [], [], {}
    for r in ativos.values():
        tipo, dono, numero = r["chave"]
        dados = r["dados"]
        if tipo in {"compra", "contrato"}:
            campo = "valorGlobal" if tipo == "contrato" else "valorTotalHomologado"
            if (valor := dados.get(campo)) is not None:
                nome = (f"Contrato {dados.get('sequencialContrato', numero)}" if tipo == "contrato"
                        else "Total homologado da compra")
                informados.append(dict(nome=nome, valor=valor, exibicao=dinheiro(valor), **citar(r, campo)))
            if tipo == "contrato":
                contratos.append(r)
        elif tipo == "resultado":
            if dados.get("valorTotalHomologado") is not None:
                resultados.append((r, "valorTotalHomologado"))
            else:
                lacunas.append(dict(motivo=f"Resultado de {dono} sem valor homologado.", revisao=r["revisao"]))
        elif tipo == "termo":
            termos.setdefault(dono, []).append(r)
        elif tipo == "evento":
            item, seq = dados.get("itemNumero"), dados.get("itemResultadoSequencial")
            if item and seq and ("resultado", f"item:{item}", seq) not in ativos:
                lacunas.append(dict(motivo=f"Item {item}: o evento consta no PNCP, mas falta o resultado {seq}. "
                                    "Preço e fornecedor desconhecidos.", **citar(r, "itemResultadoSequencial")))
            if dados.get("tipoLogManutencaoNome") == "Retificação":
                alvo = dados["categoriaLogManutencaoNome"]
                lacunas.append(dict(motivo=f"Retificação de {alvo}: valores anterior e posterior desconhecidos.",
                                    categoria=alvo, **citar(r, "tipoLogManutencaoNome")))
    if resultados:
        calculados.append(calculo(f"{len(resultados)} resultados com valor", "Soma dos valores homologados capturados, não da compra inteira.", resultados))
    for contrato in contratos:
        controle = contrato["chave"][2]
        if not (lista := termos.get("contrato:" + controle)):
            continue
        entradas = [(contrato, "valorInicial")]
        for t in lista:
            if t["dados"].get("valorAcrescido") is not None:
                entradas.append((t, "valorAcrescido"))
        if contrato["dados"].get("valorInicial") is not None and len(entradas) > 1:
            calculados.append(calculo(f"Contrato {controle} · {len(lista)} termos",
                "Valor inicial mais os acréscimos e supressões com sinal registrados nos termos.", entradas))
    return informados, calculados, lacunas
