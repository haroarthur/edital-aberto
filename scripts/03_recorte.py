"""Lista todas as contratações de um recorte (UF + período) e filtra por tipo de objeto.

Uso: python3 03_recorte.py UF AAAAMMDD AAAAMMDD FILTRO
FILTRO: chave de FILTROS abaixo ou "todos".

A API de consulta exige uma modalidade por chamada, então o script percorre
as 20 modalidades da tabela de domínio. O filtro de tipo de objeto é feito
aqui, por expressão regular em objetoCompra, porque a API não tem esse filtro.
Saída: data/recorte/<UF>-<filtro>/contratacoes.json (tudo) e filtradas.json.
"""
import json
import re
import sys
import pncp

# Termos removidos do texto antes do filtro, para evitar falsos positivos
# vistos na revisão manual ("mão de obra", "reforma tributária", "Secretaria de Obras").
RUIDO = re.compile(r"m[ãa]o[- ]de[- ]obra|reforma tribut[áa]ria|secretarias? (municipal |estadual )?de obras[^,.;]*", re.I)
FILTROS = {
    "obras-engenharia": re.compile(
        r"\bobras?\b|engenharia|paviment|recapeament|drenagem|reforma (e|d[aeo]s?|com|geral)\b|"
        r"constru[çc][ãa]o d[aeo]s?\b|edifica[çc]|requalifica|urbaniza|terraplenag|esgotamento sanit|"
        r"\bponte\b|passagem molhada|cal[çc]ament|manuten[çc][ãa]o predial", re.I),
    "saude-medicamentos": re.compile(
        r"medicament|f[áa]rmac|hospitalar|insumos? (de|para) sa[úu]de|odontol|laborat[óo]ri", re.I),
}


# Objetos que citam obras/engenharia sem contratar uma obra ou serviço de engenharia.
EXCLUI = re.compile(r"inscri[çc][ãa]o|\bcursos?\b|capacita[çc]|licen[çc]as? de (uso|software)|transporte (de|escolar|rodovi)", re.I)


def casa(rx, texto):
    texto = RUIDO.sub(" ", texto or "")
    return rx is None or (bool(rx.search(texto)) and not EXCLUI.search(texto))


uf, d0, d1, filtro = sys.argv[1:5]
out = f"recorte/{uf}-{filtro}"
modalidades = json.loads((pncp.ROOT / "samples/dominios/modalidades.json").read_text())
todas, por_modalidade = [], {}
for m in modalidades:
    pagina, total = 1, 0
    while True:
        st, d = pncp.get_json(f"{pncp.CONSULTA}/v1/contratacoes/publicacao",
                              {"dataInicial": d0, "dataFinal": d1, "codigoModalidadeContratacao": m["id"],
                               "uf": uf, "pagina": pagina, "tamanhoPagina": 50})
        if st != 200 or not d or not d.get("data"):
            break
        total = d["totalRegistros"]
        todas.extend(d["data"])
        if d["paginasRestantes"] == 0:
            break
        pagina += 1
    por_modalidade[m["nome"]] = total
    print(m["id"], m["nome"], total, flush=True)

uniq = {c["numeroControlePNCP"]: c for c in todas}
rx = FILTROS.get(filtro)
filtradas = [c for c in uniq.values() if casa(rx, c.get("objetoCompra"))]
pncp.save(f"data/{out}/contratacoes.json", list(uniq.values()))
pncp.save(f"data/{out}/filtradas.json", filtradas)
pncp.save(f"samples/{out}/resumo_listagem.json", {
    "uf": uf, "dataInicial": d0, "dataFinal": d1, "filtro": filtro,
    "regex": rx.pattern if rx else None, "ruido_removido": RUIDO.pattern, "exclusao": EXCLUI.pattern, "por_modalidade": por_modalidade,
    "registros_recebidos": len(todas), "contratacoes_unicas": len(uniq), "filtradas": len(filtradas)})
print("recebidos", len(todas), "unicos", len(uniq), "filtradas", len(filtradas))
