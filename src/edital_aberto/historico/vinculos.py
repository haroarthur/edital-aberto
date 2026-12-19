from .identidade import aviso_valido, compra_vinculada, exigir, partes_controle


def vinculo(tipo, op, dados):
    if tipo == "compra":
        aviso = dados["numeroControlePNCP"]
    elif tipo in {"ata", "contrato", "resultado"}:
        aviso = compra_vinculada(dados)
        if not aviso and tipo != "resultado" and "aviso" not in op:
            return None
    else:
        aviso = op["aviso"]
    exigir(op.get("aviso", aviso) == aviso, "registro pertence a outra compra")
    return aviso_valido(aviso)


def conferir_dono(estado, aviso, tipo, dono, dados, fonte):
    if tipo == "evento" and dados.get("compraOrgaoCnpj"):
        origem = f"{dados['compraOrgaoCnpj']}-1-{dados['compraSequencial']:06}/{dados['compraAno']}"
        exigir(origem == aviso, "evento pertence a outra compra")
    if tipo not in {"termo", "documento"}:
        return
    cnpj, seq, ano = partes_controle("compra", aviso)
    caminho = f"/orgaos/{cnpj}/compras/{ano}/{int(seq)}"
    if dono != "compra":
        classe, _, controle = dono.partition(":")
        exigir(classe in {"ata", "contrato"} and (tipo != "termo" or classe == "contrato")
               and estado.get("entidade", [aviso, classe, "compra", controle]),
               "filho exige o dono da mesma compra")
        if classe == "ata":
            *_, ata = partes_controle(classe, controle, aviso=aviso)
            caminho += f"/atas/{int(ata)}"
        else:
            orgao, contrato, ano_contrato = partes_controle(classe, controle)
            caminho = f"/orgaos/{orgao}/contratos/{ano_contrato}/{int(contrato)}"
    if tipo == "termo":
        exigir(dono.startswith("contrato:"), "termo exige o contrato dono da mesma compra")
        if "/orgaos/" in fonte:
            exigir(fonte.rstrip("/").endswith(caminho + "/termos"), "termo pertence a outro contrato")
    else:
        for url in (dados.get("url"), dados.get("uri")):
            if url:
                exigir(any(url.split("?")[0].endswith(f"{caminho}/arquivos/{p}{dados['sequencialDocumento']}")
                           for p in ("", "excluidos/")), "documento pertence a outro dono")
