"""Explain a catalog comparison with revision and field references."""
from decimal import Decimal, localcontext

from ..model.fields import pointer_piece
from ..pncp.identifiers import canonical_json


def differences(before, after, path=""):
    if isinstance(before, dict) and isinstance(after, dict):
        for field in sorted(before.keys() | after.keys()):
            pointer = path + "/" + pointer_piece(field)
            if field not in before or field not in after:
                yield dict(campo=pointer, antes=field in before, depois=field in after)
            else:
                yield from differences(before[field], after[field], pointer)
    elif canonical_json(before) != canonical_json(after):
        yield dict(campo=path, antes=True, depois=True)


def cite(record, field):
    return dict(revisao=record["revisao"], campo="/" + pointer_piece(field))


def money(value):
    return "R$ " + format(value, ",.2f").translate(str.maketrans(",.", ".,"))


def calculation(name, rule, inputs):
    values = [Decimal(record["dados"][field]) for record, field in inputs]
    with localcontext() as ctx:
        # Align every decimal place before adding, even when values differ widely in magnitude.
        ctx.prec = max(v.adjusted() for v in values) - min(v.as_tuple().exponent for v in values) + len(str(len(values))) + 1
        total = sum(values, Decimal(0))
    return dict(nome=name, regra=rule, valor=total, exibicao=money(total),
                entradas=[cite(record, field) for record, field in inputs])


def summarize(active):
    reported, calculated, gaps = [], [], []
    results, contracts, amendments = [], [], {}
    for record in active.values():
        kind, owner, ordinal = record["chave"]
        data = record["dados"]
        if kind in {"compra", "contrato"}:
            field = "valorGlobal" if kind == "contrato" else "valorTotalHomologado"
            if (value := data.get(field)) is not None:
                name = (f"Contrato {data.get('sequencialContrato', ordinal)}" if kind == "contrato"
                        else "Total homologado da compra")
                reported.append(dict(nome=name, valor=value, exibicao=money(value), **cite(record, field)))
            if kind == "contrato":
                contracts.append(record)
        elif kind == "resultado":
            if data.get("valorTotalHomologado") is not None:
                results.append((record, "valorTotalHomologado"))
            else:
                gaps.append(dict(motivo=f"Resultado de {owner} sem valor homologado.", revisao=record["revisao"]))
        elif kind == "termo":
            amendments.setdefault(owner, []).append(record)
        elif kind == "evento":
            item, sequence = data.get("itemNumero"), data.get("itemResultadoSequencial")
            if item and sequence and ("resultado", f"item:{item}", sequence) not in active:
                gaps.append(dict(motivo=f"Item {item}: o evento consta no PNCP, mas falta o resultado {sequence}. "
                                    "Preço e fornecedor desconhecidos.", **cite(record, "itemResultadoSequencial")))
            if data.get("tipoLogManutencaoNome") == "Retificação":
                category = data["categoriaLogManutencaoNome"]
                gaps.append(dict(motivo=f"Retificação de {category}: valores anterior e posterior desconhecidos.",
                                 categoria=category, **cite(record, "tipoLogManutencaoNome")))
    if results:
        calculated.append(calculation(f"{len(results)} resultados com valor",
            "Soma dos valores homologados capturados, não da compra inteira.", results))
    for contract in contracts:
        control = contract["chave"][2]
        if not (terms := amendments.get("contrato:" + control)):
            continue
        inputs = [(contract, "valorInicial")]
        inputs.extend((term, "valorAcrescido") for term in terms if term["dados"].get("valorAcrescido") is not None)
        if contract["dados"].get("valorInicial") is not None and len(inputs) > 1:
            calculated.append(calculation(f"Contrato {control} · {len(terms)} termos",
                "Valor inicial mais os acréscimos e supressões com sinal registrados nos termos.", inputs))
    return reported, calculated, gaps
