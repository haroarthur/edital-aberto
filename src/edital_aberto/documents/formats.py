"""Formato real de um arquivo pelos primeiros bytes; nome e content-type não contam (o PNCP manda sempre octet-stream).

O PDF pode ter lixo antes de %PDF: a especificação aceita a marca em qualquer ponto do primeiro KB."""
import struct
import zipfile as z

COMPACTADOS = {"zip", "rar", "7z"}
OOXML = ((b"word", "docx"), (b"xl", "xlsx"), (b"ppt", "pptx"))


class EntradasDemais(Exception):
    pass


def _ooxml(caminho, restantes):
    # ZipFile e o leitor seekable de libarchive carregam o diretório inteiro antes da primeira entrada.
    # Usamos o mesmo rodapé de ZipFile (inclusive ZIP64), sem confiar na quantidade declarada.
    nomes = set()
    with open(caminho, "rb") as f:
        fim = z._EndRecData(f)
        if not fim:
            raise z.BadZipFile
        total = fim[z._ECD_SIZE]
        if total > 32 * 1024 * 1024 or fim[z._ECD_ENTRIES_TOTAL] > restantes:
            raise EntradasDemais
        inicio = fim[z._ECD_LOCATION] - total
        if inicio < 0:
            raise z.BadZipFile
        f.seek(inicio)
        while f.tell() < inicio + total:
            if restantes <= 0:
                raise EntradasDemais
            restantes -= 1
            cab = f.read(z.sizeCentralDir)
            if len(cab) != z.sizeCentralDir or not cab.startswith(z.stringCentralDir):
                raise z.BadZipFile
            campos = struct.unpack(z.structCentralDir, cab)
            nomes.add(f.read(campos[z._CD_FILENAME_LENGTH]).split(b"/", 1)[0])
            f.seek(campos[z._CD_EXTRA_FIELD_LENGTH] + campos[z._CD_COMMENT_LENGTH], 1)
        if f.tell() != inicio + total:
            raise z.BadZipFile
    if {b"mimetype", b"content.xml"} <= nomes:
        return "odf"
    if b"[Content_Types].xml" not in nomes:
        return "zip"
    return next((fmt for pre, fmt in OOXML if pre in nomes), "ooxml")


def detectar(caminho, restantes=5000):
    with open(caminho, "rb") as f:
        b = f.read(1024)
    if b[:2] == b"PK":
        return _ooxml(caminho, restantes)
    if b[:4] == b"Rar!":
        return "rar"
    if b[:6] == b"7z\xbc\xaf\x27\x1c":
        return "7z"
    if b[:4] == b"\xd0\xcf\x11\xe0":
        return "ole"
    if b[:3] == b"\xff\xd8\xff":
        return "jpg"
    if b[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if b[:4] == b"AC10":
        return "dwg"
    # Um ZIP sem compressão pode conter a assinatura do primeiro PDF já no primeiro KB.
    return "pdf" if b"%PDF" in b else "outro"
