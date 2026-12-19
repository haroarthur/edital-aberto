"""Immutable catalog objects addressed by digest."""
import hashlib
import os
import tempfile

from ..pncp.identifiers import SHA, require, canonical_json, read_json

BYTE_LIMIT = 512 * 1024
ROW_LIMIT = 500


def replace_file(destination, data):
    with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as f:
        f.write(data)
    os.replace(f.name, destination)


def write_bytes(destination, data):
    require(len(data) <= BYTE_LIMIT, "arquivo do catálogo excede 512 KiB")
    sha = hashlib.sha256(data).hexdigest()
    path = destination / f"{sha}.json"
    if path.exists():
        require(path.read_bytes() == data, "objeto existente corrompido")
    else:
        replace_file(path, data)
    return {"sha256": sha, "bytes": len(data)}


def write_json(destination, value):
    return write_bytes(destination, canonical_json(value).encode())


def read_json_object(folder, ref):
    sha = ref["sha256"]
    require(SHA.fullmatch(sha) and 0 < ref["bytes"] <= BYTE_LIMIT, "referência inválida")
    path = folder / f"{sha}.json"
    require(path.stat().st_size == ref["bytes"], "tamanho do objeto não confere")
    data = path.read_bytes()
    require(hashlib.sha256(data).hexdigest() == sha, "hash do catálogo não confere")
    return read_json(data)


def write_object(folder, value):
    text = canonical_json(value)
    data = text.encode()
    if len(data) <= BYTE_LIMIT:
        return write_bytes(folder, data)
    # JSON escaping can expand an ASCII character to six bytes.
    step = BYTE_LIMIT // 6 - 1
    parts = [write_json(folder, text[i:i + step]) for i in range(0, len(text), step)]
    return dict(write_json(folder, dict(schema=2, partes=parts)), fragmentado=True)


def read_object(folder, ref):
    data = read_json_object(folder, ref)
    if ref.get("fragmentado"):
        require(data["schema"] == 2, "versão dos fragmentos incompatível")
        return read_json("".join(read_json_object(folder, r) for r in data["partes"]))
    return data


def write_slices(destination, scope, rows):
    header = canonical_json(dict(schema=2, **scope))[:-1].encode() + b',"linhas":['
    buffer, size = [], len(header) + 2
    for row in rows:
        data = canonical_json(row).encode()
        if buffer and (len(buffer) == ROW_LIMIT or size + len(data) + 1 > BYTE_LIMIT):
            yield dict(write_bytes(destination, header + b','.join(buffer) + b']}'), linhas=len(buffer))
            buffer, size = [], len(header) + 2
        buffer.append(data)
        size += len(data) + 1
    if buffer:
        yield dict(write_bytes(destination, header + b','.join(buffer) + b']}'), linhas=len(buffer))
