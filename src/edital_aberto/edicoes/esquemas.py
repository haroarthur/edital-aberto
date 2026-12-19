"""JSON Schema 2020-12. Cada arquivo inclui as definições que usa, sem consulta externa."""

from ..historico import AVISO as CONTROLE, SHA as DIGEST

DIALETO = "https://json-schema.org/draft/2020-12/schema"
TEXTO = {"type": "string"}
TEXTO_NULO = {"type": ["string", "null"]}
INTEIRO = {"type": "integer", "minimum": 1}
TOTAL = {"type": "integer", "minimum": 0}
BOOLEANO = {"type": "boolean"}
SHA = {"$ref": "#/$defs/sha256"}
SHA_NULO = {"anyOf": [SHA, {"type": "null"}]}
AVISO = {"$ref": "#/$defs/aviso"}
PONTEIRO = {"type": "string", "pattern": "^(?:/(?:[^~/]|~[01])*)*$"}


def objeto(*, opcionais=None, **campos):
    return {"type": "object", "properties": {**campos, **(opcionais or {})},
            "required": list(campos), "additionalProperties": False}


def lista(item, **limites):
    return {"type": "array", "items": item, **limites}


def tupla(*itens):
    return {"type": "array", "prefixItems": list(itens), "minItems": len(itens), "items": False}


CITACAO = dict(revisao=SHA, campo=PONTEIRO)
VALOR = dict(nome=TEXTO, valor={"type": "number"}, exibicao=TEXTO)
DOCUMENTO = dict(documento=INTEIRO, dono=TEXTO, revisao_documento=SHA)
PAGINA = dict(**DOCUMENTO, revisao_compra=SHA, leitura=SHA)
ESTADOS = ["pendente", "ausente", "ilegivel", "retida", "substituida", "retirada"]
RESUMO = dict(objeto=TEXTO_NULO, encerramento=TEXTO_NULO, orgao=TEXTO_NULO, municipio=TEXTO_NULO)
HISTORICO = dict(aviso=AVISO, observado_em=TEXTO, pendentes=lista(objeto(**DOCUMENTO)),
                 revisoes=lista(objeto(id=SHA, observado_em=TEXTO, uf=TEXTO_NULO, **RESUMO)))
DEFINICOES = {
    "sha256": {"type": "string", "pattern": f"^{DIGEST.pattern}$"},
    "aviso": {"type": "string", "pattern": f"^{CONTROLE.pattern}$"},
    "contexto": objeto(schema={"const": 1}, de=SHA_NULO, ate=SHA, cobertura={"type": ["object", "null"]},
                       lacunas={"type": "object", "additionalProperties": lista(TEXTO)}),
    "chave": {"anyOf": [AVISO, tupla(TEXTO, TEXTO, {"type": ["string", "integer"]}),
                        tupla({"const": "pagina"}, SHA, SHA, TEXTO_NULO, TEXTO_NULO)]},
    "registro": objeto(edicao=SHA, geracao=INTEIRO, ordem=INTEIRO, revisao=SHA, anterior=SHA_NULO,
                       tipo=TEXTO, acao=TEXTO, fonte=TEXTO, observado_em=TEXTO, instante_pncp=TEXTO_NULO,
                       chave={"$ref": "#/$defs/chave"}, sha256=SHA_NULO, sha256_original=SHA_NULO,
                       dados={"type": ["object", "null"], "description": "Registro do PNCP sem projeção de campos."}),
    "dossie": objeto(
        **HISTORICO, revisao_compra=SHA_NULO, registros=lista({"$ref": "#/$defs/registro"}, minItems=1),
        mudancas=lista(objeto(classe=TEXTO, revisao=SHA,
                              campos=lista(objeto(campo=PONTEIRO, antes=BOOLEANO, depois=BOOLEANO)))),
        paginas=lista(objeto(**PAGINA, estado={"enum": [*ESTADOS, "disponivel"]}, revisao=SHA,
                             parte=TEXTO_NULO, localizador=TEXTO_NULO, fonte=TEXTO_NULO, sha256_original=SHA_NULO)),
        informados=lista(objeto(**VALOR, **CITACAO)),
        calculados=lista(objeto(**VALOR, regra=TEXTO, entradas=lista(objeto(**CITACAO), minItems=1))),
        lacunas=lista(objeto(motivo=TEXTO, opcionais={**CITACAO, "categoria": TEXTO_NULO})),
    ),
}
DOSSIE = {"$schema": DIALETO, "$id": "urn:edital-aberto:dossie:1", "title": "Dossiê e comparação 1",
          "$defs": DEFINICOES, **objeto(contexto={"$ref": "#/$defs/contexto"}, dossie={"$ref": "#/$defs/dossie"})}

UF = {"type": "string", "pattern": "^(?:[A-Z]{2}|--)$"}
MES = {"type": "string", "pattern": "^(?:[0-9]{4}-(?:0[1-9]|1[0-2])|--)$"}
ARQUIVO = dict(sha256=SHA, bytes={**INTEIRO, "maximum": 524288})
REF = objeto(**ARQUIVO, opcionais={"fragmentado": {"const": True}})
FATIA = dict(**ARQUIVO, linhas={**INTEIRO, "maximum": 500})
LIBERADA = dict(aviso=AVISO, revisao_compra=SHA, revisao_documento=SHA, leitura=SHA)
LINHA = objeto(**RESUMO, id=AVISO, uf=UF, publicacao=TEXTO, revisao=SHA_NULO, detalhe=REF,
               numero_compra={"type": ["string", "integer", "null"]}, elegibilidade=TEXTO,
               listada={"type": ["boolean", "null"]}, detalhes_pendentes=BOOLEANO)
VERSAO = {"const": 2}
OBJETOS = {
    "ponteiro": objeto(schema=VERSAO, base=TEXTO, gerado_em=TEXTO, manifesto=objeto(**ARQUIVO), resumo=objeto(**ARQUIVO)),
    "manifesto": objeto(schema={"const": 1}, geracao=INTEIRO, anterior=SHA_NULO, etapas={"type": "object"},
                        cobertura={"type": ["object", "null"]}, recibo={"type": "object"}, dados={"type": "object"},
                        cortes_atualizacoes=lista({"type": "object"}), indices={"type": "object"},
                        arquivos=lista(objeto(tabela=TEXTO, caminho=TEXTO, sha256=SHA, bytes=INTEIRO, linhas=INTEIRO))),
    "resumo": objeto(schema=VERSAO, edicao=SHA, contexto={"$ref": "#/$defs/contexto"}, total=TOTAL,
                     permissoes=lista(objeto(**FATIA, inicio=AVISO, fim=AVISO)),
                     regioes={"type": "object", "propertyNames": UF, "additionalProperties": objeto(
                         total=TOTAL, periodos={"anyOf": [REF, {"type": "null"}]})}),
    "diretorio": objeto(schema=VERSAO, uf=UF, periodos={"type": "object", "propertyNames": MES,
                        "additionalProperties": lista(objeto(**FATIA), minItems=1)}),
    "particao": objeto(schema=VERSAO, uf=UF, mes=MES, linhas=lista(LINHA, minItems=1, maxItems=500)),
    "detalhe": objeto(schema=VERSAO, **HISTORICO, evidencia=REF, paginas=lista(
        objeto(**PAGINA, estado={"enum": ESTADOS}, opcionais={"localizador": TEXTO}))),
    "permissoes": objeto(schema=VERSAO, edicao=SHA, linhas=lista(objeto(
        **LIBERADA, arquivo=objeto(**ARQUIVO), parte=TEXTO, localizador=TEXTO, fonte=TEXTO,
        sha256_original=SHA), minItems=1, maxItems=500)),
    "texto": objeto(edicao=SHA, **LIBERADA, texto=TEXTO),
    "fragmentos": objeto(schema=VERSAO, partes=lista(objeto(**ARQUIVO), minItems=1)),
    "trecho": TEXTO,
}
CATALOGO = {"$schema": DIALETO, "$id": "urn:edital-aberto:catalogo:2", "title": "Catálogo estático 2",
            "$defs": {**DEFINICOES, **OBJETOS},
            "oneOf": [{"$ref": f"#/$defs/{nome}"} for nome in (*OBJETOS, "dossie")]}
