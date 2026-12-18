"""Objetos JSON imutáveis do catálogo. Só o ponteiro muda de endereço lógico."""
import hashlib
import os
import tempfile

from ..historico import SHA, exigir, json_canonico, ler_json

LIMITE = 512 * 1024
LINHAS = 500


def trocar(destino, dados):
    with tempfile.NamedTemporaryFile(dir=destino.parent, delete=False) as f:
        f.write(dados)
    os.replace(f.name, destino)


def gravar(destino, dados):
    exigir(len(dados) <= LIMITE, "arquivo do catálogo excede 512 KiB")
    sha = hashlib.sha256(dados).hexdigest()
    caminho = destino / f"{sha}.json"
    if caminho.exists():
        exigir(caminho.read_bytes() == dados, "objeto existente corrompido")
    else:
        trocar(caminho, dados)
    return {"sha256": sha, "bytes": len(dados)}


def arquivo(destino, valor):
    return gravar(destino, json_canonico(valor).encode())


def ler(pasta, ref):
    sha = ref["sha256"]
    exigir(SHA.fullmatch(sha) and 0 < ref["bytes"] <= LIMITE, "referência inválida")
    caminho = pasta / f"{sha}.json"
    exigir(caminho.stat().st_size == ref["bytes"], "tamanho do objeto não confere")
    dados = caminho.read_bytes()
    exigir(hashlib.sha256(dados).hexdigest() == sha, "hash do catálogo não confere")
    return ler_json(dados)


def objeto(pasta, valor):
    texto = json_canonico(valor)
    dados = texto.encode()
    if len(dados) <= LIMITE:
        return gravar(pasta, dados)
    # Um caractere ocupa até seis bytes após o escape JSON. Os cortes não dependem da edição.
    passo = LIMITE // 6 - 1
    partes = [arquivo(pasta, texto[i:i + passo]) for i in range(0, len(texto), passo)]
    return dict(arquivo(pasta, dict(schema=2, partes=partes)), fragmentado=True)


def abrir(pasta, ref):
    dados = ler(pasta, ref)
    if ref.get("fragmentado"):
        exigir(dados["schema"] == 2, "versão dos fragmentos incompatível")
        return ler_json("".join(ler(pasta, r) for r in dados["partes"]))
    return dados


def fatias(destino, escopo, linhas):
    cabeca = json_canonico(dict(schema=2, **escopo))[:-1].encode() + b',"linhas":['
    buffer, tamanho = [], len(cabeca) + 2
    for linha in linhas:
        dados = json_canonico(linha).encode()
        if buffer and (len(buffer) == LINHAS or tamanho + len(dados) + 1 > LIMITE):
            yield dict(gravar(destino, cabeca + b','.join(buffer) + b']}'), linhas=len(buffer))
            buffer, tamanho = [], len(cabeca) + 2
        buffer.append(dados)
        tamanho += len(dados) + 1
    if buffer:
        yield dict(gravar(destino, cabeca + b','.join(buffer) + b']}'), linhas=len(buffer))
