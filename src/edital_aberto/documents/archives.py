"""Expansão recursiva de ZIP, RAR e 7z com libarchive, em disco, com tetos contra ZIP-bomba.

Nenhum nome de dentro do pacote vira nome de arquivo no disco: cada entrada é gravada como fNNNNN
numa pasta de trabalho, e o nome saneado só vive em `caminho`. Assim nome com `..`, barra
absoluta, comprimento ou colisão não chegam ao sistema de arquivos.
"""
import hashlib
import re
import shutil
import tempfile
import unicodedata
import zipfile
from dataclasses import dataclass
from pathlib import Path

from . import formats
import libarchive
from libarchive import ffi

MiB = 1024 * 1024


class Limite(Exception):
    """Teto estourado: o pacote que estourou vira registro com este motivo."""


@dataclass
class Limites:
    niveis: int = 5
    bytes_expandidos: int = 2048 * MiB
    arquivos: int = 5000


@dataclass
class Final:
    caminho: str            # caminho interno saneado, partes separadas por " / "
    disco: Path
    formato: str
    tamanho: int
    sha256: str
    motivo: str = ""        # preenchido quando o item só é registro por erro ou teto


@dataclass
class Contagem:
    bytes: int = 0
    arquivos: int = 0

    def somar(self, limites, arquivos=0, tamanho=0):
        self.arquivos += arquivos
        self.bytes += tamanho
        if self.arquivos > limites.arquivos:
            raise Limite("arquivos")
        if self.bytes > limites.bytes_expandidos:
            raise Limite("bytes_expandidos")


_CONTROLE = re.compile(r"[\x00-\x1f\x7f]")


def sanear(nome):
    """Nome interno em NFC (ZIPs feitos no macOS trazem acento decomposto) sem `..`, barra inicial,
    letra de unidade, barras invertidas nem controles."""
    partes = []
    for p in unicodedata.normalize("NFC", nome).replace("\\", "/").split("/"):
        p = _CONTROLE.sub("", p).strip()
        if p in ("", ".", "..") or re.fullmatch(r"[A-Za-z]:", p):
            continue
        partes.append(p[:200])
    return "/".join(partes)


def decodificar(bruto):
    """UTF-8 primeiro; se falhar, CP850, que é como o Windows em português grava nome sem a marca UTF-8 do ZIP."""
    try:
        return bruto.decode("utf-8")
    except UnicodeDecodeError:
        return bruto.decode("cp850", errors="replace")


def nome_da_entrada(e):
    bruto = ffi.entry_pathname(e._entry_p)
    if bruto is not None:
        return decodificar(bruto)
    return ffi.entry_pathname_w(e._entry_p) or ""


def hash_arquivo(caminho):
    h = hashlib.sha256()
    with open(caminho, "rb") as f:
        for bloco in iter(lambda: f.read(1024 * 1024), b""):
            h.update(bloco)
    return h.hexdigest()


def _extrair(origem, pasta, caminho, limites, conta):
    """Grava cada arquivo regular de `origem` em `pasta` e devolve [(caminho_interno, disco)]."""
    saida = []
    with libarchive.file_reader(str(origem)) as arq:
        for e in arq:
            conta.somar(limites, arquivos=1)
            if not e.isfile:
                continue
            nome = sanear(nome_da_entrada(e))
            if not nome:
                continue
            disco = pasta / f"f{len(saida):05d}"
            with open(disco, "wb") as f:
                for bloco in e.get_blocks():
                    conta.somar(limites, tamanho=len(bloco))
                    f.write(bloco)
            saida.append((f"{caminho} / {nome}", disco))
    return saida


def finais(origem, caminho, trabalho, limites=None, conta=None, nivel=0):
    """Gera os arquivos finais de `origem`, sem descartar o original.

    Compactado que estoura teto, não abre ou está além do último nível vira um Final com `motivo`;
    descartar o resultado não devolve o orçamento já gasto aos próximos pacotes.
    """
    limites, conta = limites or Limites(), conta or Contagem()
    origem = Path(origem)
    tam, sha = origem.stat().st_size, hash_arquivo(origem)
    try:
        fmt = formats.detectar(origem, limites.arquivos - conta.arquivos)
    except formats.EntradasDemais:
        conta.arquivos = limites.arquivos
        yield Final(caminho, origem, "zip", tam, sha, "arquivos")
        return
    except zipfile.BadZipFile:
        yield Final(caminho, origem, "zip", tam, sha, "ilegivel: ZIP")
        return
    if fmt not in formats.COMPACTADOS:
        final = Final(caminho, origem, fmt, tam, sha)
        if fmt in ("docx", "xlsx", "pptx", "odf"):
            # Os leitores de Office descomprimem por conta própria, até o tamanho anunciado pelo ZIP.
            try:
                with zipfile.ZipFile(origem) as z:
                    for entrada in z.infolist():
                        conta.somar(limites, arquivos=1, tamanho=entrada.file_size)
            except Limite as e:
                final.motivo = str(e)
            except zipfile.BadZipFile:
                final.motivo = "ilegivel: ZIP"
        yield final
        return
    if nivel >= limites.niveis:
        yield Final(caminho, origem, fmt, tam, sha, "niveis")
        return
    pasta = Path(tempfile.mkdtemp(dir=trabalho))
    try:
        filhos = _extrair(origem, pasta, caminho, limites, conta)
    except (Limite, libarchive.ArchiveError) as e:
        shutil.rmtree(pasta, ignore_errors=True)
        motivo = str(e) if isinstance(e, Limite) else "ilegivel: pacote"
        yield Final(caminho, origem, fmt, tam, sha, motivo)
        return
    if not filhos:
        yield Final(caminho, origem, fmt, tam, sha, "vazio")
        return
    for nome, disco in filhos:
        yield from finais(disco, nome, trabalho, limites, conta, nivel + 1)
