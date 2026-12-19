"""Inventário em memória. Um caminho é um dado, nunca o destino de uma gravação."""
import json
import subprocess
import sys
from hashlib import sha256
from io import BytesIO
from pathlib import PurePosixPath
from zipfile import BadZipFile, ZipFile
from zlib import error as ErroZlib

MAX_BYTES = 64 * 1024 * 1024
MAX_ENTRADAS = 1000
MAX_NIVEL = 4
ERROS = (BadZipFile, EOFError, RuntimeError, NotImplementedError, ErroZlib, UnicodeError)


def inventario(nome, conteudo):
    saldo = MAX_BYTES
    entradas = MAX_ENTRADAS

    def visitar(posicoes, caminho, tamanho, dados, erro=None):
        nonlocal saldo, entradas
        declarado = PurePosixPath(caminho).suffix[1:].lower() or None
        resumo = sha256(dados).hexdigest() if dados is not None else None

        def linha(formato, pendencia=None):
            return posicoes, caminho, tamanho, resumo, declarado, formato, pendencia

        if erro:
            yield linha(None, erro)
        elif dados.startswith(b'%PDF-'):
            yield linha('pdf')
        elif not dados.startswith(b'PK'):
            yield linha(None, 'formato desconhecido')
        elif len(posicoes) >= MAX_NIVEL:
            yield linha('zip', 'limite de profundidade')
        else:
            try:
                with ZipFile(BytesIO(dados)) as z:
                    membros = z.infolist()
                    if len(membros) > entradas:
                        yield linha('zip', 'limite de entradas')
                        return
                    entradas -= len(membros)
                    if '[Content_Types].xml' in z.namelist():
                        info = z.getinfo('[Content_Types].xml')
                        if info.file_size > saldo:
                            yield linha('ooxml', 'limite de expansão')
                            return
                        saldo -= info.file_size
                        tipos = z.read(info)
                        if 'xl/workbook.xml' in z.namelist():
                            yield linha('xlsm' if b'macroEnabled.main+xml' in tipos else 'xlsx')
                        elif 'word/document.xml' in z.namelist():
                            yield linha('docx')
                        else:
                            yield linha('ooxml', 'pacote sem identificação')
                        return
                    yield linha('zip')
                    for i, m in enumerate(membros):
                        if m.is_dir():
                            continue
                        filho, falha = None, None
                        if m.flag_bits & 1:
                            falha = 'senha'
                        elif m.file_size > saldo:
                            falha = 'limite de expansão'
                        else:
                            saldo -= m.file_size
                            try:
                                filho = z.read(m)
                            except ERROS as exc:
                                falha = type(exc).__name__
                        yield from visitar((*posicoes, i), m.filename, m.file_size, filho, falha)
            except ERROS as exc:
                yield linha('zip', type(exc).__name__)

    yield from visitar((), nome, len(conteudo), conteudo)


def gravar(db, revisao, nome, conteudo):
    if db.execute('SELECT 1 FROM arquivo WHERE revisao=?', (revisao,)).fetchone():
        return
    ids = {}
    leitor = subprocess.run([sys.executable, '-I', '-S', __file__, nome], input=conteudo,
                            stdout=subprocess.PIPE, check=True, timeout=30)
    for posicoes, *campos in json.loads(leitor.stdout):
        posicoes = tuple(posicoes)
        pai = ids[posicoes[:-1]] if posicoes else None
        posicao = posicoes[-1] if posicoes else 0
        ids[posicoes] = db.execute('INSERT INTO arquivo VALUES(NULL,?,?,?,?,?,?,?,?,?)',
                                   (revisao, pai, posicao, *campos)).lastrowid


if __name__ == '__main__':
    json.dump(list(inventario(sys.argv[1], sys.stdin.buffer.read())), sys.stdout)
