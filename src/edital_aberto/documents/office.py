"""Leitura dos parágrafos, linhas e abas na ordem do arquivo."""
import zipfile
from importlib.metadata import version
from xml.etree.ElementTree import ParseError

import openpyxl
import xlrd
from defusedxml import ElementTree
from defusedxml.common import DefusedXmlException


class PasswordProtectedOfficeMember(Exception):
    pass


READ_ERRORS = (PasswordProtectedOfficeMember, AssertionError, ValueError, KeyError, TypeError, ParseError, DefusedXmlException, zipfile.BadZipFile,
               xlrd.XLRDError, xlrd.compdoc.CompDocError, openpyxl.utils.exceptions.InvalidFileException)
_WORD = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
_DRAWING = '{http://schemas.openxmlformats.org/drawingml/2006/main}'
_ODF_TEXT = '{urn:oasis:names:tc:opendocument:xmlns:text:1.0}'


def xml(package, name):
    member = package.getinfo(name)
    if member.flag_bits & 0x41:  # Criptografia ZIP tradicional ou forte.
        raise PasswordProtectedOfficeMember
    if member.file_size > 256 * 1024 * 1024:
        raise ValueError('XML acima do teto')
    return ElementTree.fromstring(package.read(member))


def read(path, format):
    if format == 'docx':
        with zipfile.ZipFile(path) as package:
            body = xml(package, 'word/document.xml').find(_WORD + 'body')
            if body is None:
                raise ValueError('documento Word sem corpo')
            for i, paragraph in enumerate(body.iter(_WORD + 'p'), 1):
                text = ''.join(node.text or '' for node in paragraph.iter(_WORD + 't'))
                if text.strip():
                    yield 'defusedxml', version('defusedxml'), f'§ {i}', text
    elif format in ('pptx', 'odf'):
        with zipfile.ZipFile(path) as package:
            if format == 'odf':
                for i, paragraph in enumerate(xml(package, 'content.xml').iter(_ODF_TEXT + 'p'), 1):
                    text = ''.join(paragraph.itertext())
                    if text.strip():
                        yield 'defusedxml', version('defusedxml'), f'§ {i}', text
            else:
                slides = (name for name in package.namelist()
                          if name.startswith('ppt/slides/slide') and name[16:-4].isdigit() and name.endswith('.xml'))
                for name in sorted(slides, key=lambda name: int(name[16:-4])):
                    text = '\n'.join(node.text or '' for node in xml(package, name).iter(_DRAWING + 't'))
                    if text.strip():
                        yield 'defusedxml', version('defusedxml'), name, text
    elif format == 'xlsx':
        try:
            with path.open('rb') as file:
                workbook = openpyxl.load_workbook(file, read_only=True, data_only=True, keep_links=False)
                try:
                    for sheet in workbook.worksheets:
                        yield from sheet_pages(sheet.title, sheet.values, 'openpyxl')
                finally:
                    workbook.close()
        except RuntimeError as error:
            # openpyxl abre os membros internamente, inclusive durante a leitura das linhas.
            frame = error.__traceback__
            while frame.tb_next is not None:
                frame = frame.tb_next
            message = str(error)
            if frame.tb_frame.f_code is zipfile.ZipFile.open.__code__ and (
                message.endswith(' is encrypted, password required for extraction')
                or message == 'strong encryption (flag bit 6)'
            ):
                raise PasswordProtectedOfficeMember from error
            raise
    elif format == 'ole':
        workbook = xlrd.open_workbook(str(path), on_demand=True)
        try:
            for name in workbook.sheet_names():
                yield from sheet_pages(name, workbook.sheet_by_name(name).get_rows(), 'xlrd')
        finally:
            workbook.release_resources()


def sheet_pages(name, rows, reader):
    for i, row in enumerate(rows, 1):
        values = [cell.value if reader == 'xlrd' else cell for cell in row]
        text = ' | '.join('' if value is None else str(value) for value in values)
        if any(value not in (None, '') for value in values):
            yield reader, version(reader), f'{name}!{i}', text
