import functools
import os
import subprocess
from contextlib import closing

import pypdfium2 as pdfium

from . import office
from .archives import finais


def native_lines(page):
    with closing(page.get_textpage()) as text:
        rectangles = []
        for i in range(text.count_rects()):
            left, bottom, right, top = text.get_rect(i)
            value = text.get_text_bounded(left, bottom, right, top).strip()
            if value:
                rectangles.append((round((bottom + top) / 2, 1), left, right, top - bottom,
                                   value.replace('\r\n', ' ')))
    rows = []
    for box in sorted(rectangles, key=lambda box: (-box[0], box[1])):
        if not rows or abs(rows[-1][0][0] - box[0]) > max(1.5, .45 * min(rows[-1][0][3], box[3])):
            rows.append([])
        rows[-1].append(box)
    lines = []
    for row in rows:
        end = None
        line = ''
        for _, left, right, _, value in sorted(row, key=lambda box: box[1]):
            if end is not None:
                line += ' | ' if left - end > 6 else ' '
            line += value
            end = right if end is None else max(end, right)
        lines.append(line)
    return '\n'.join(lines)


class Tesseract:
    name = 'tesseract'

    @functools.cached_property
    def version(self):
        return subprocess.check_output(['tesseract', '--version'], text=True, timeout=10).split()[1] + '-por'

    def __call__(self, image):
        result = subprocess.run(['tesseract', str(image), 'stdout', '-l', 'por', '--psm', '1'],
                                check=True, timeout=60, capture_output=True, encoding="utf-8", errors="replace",
                                env={**os.environ, 'OMP_THREAD_LIMIT': '1'})
        return result.stdout.strip()


def image_page(image, number, ocr):
    version = None
    try:
        version = ocr.version
        text = ocr(image).strip()
        return dict(page=number, text=text or None, method='image' if text else 'unread',
                    reader=ocr.name, version=version, error=None if text else 'sem texto')
    except (OSError, subprocess.SubprocessError) as error:
        return dict(page=number, method='unread', reader=ocr.name, version=version, error=type(error).__name__)


def pdf_pages(path, work, ocr):
    with pdfium.PdfDocument(path) as document:
        for i in range(len(document)):
            with closing(document[i]) as page:
                text = native_lines(page)
                if text:
                    yield dict(page=i + 1, text=text, method='native', reader='pdfium',
                               version=str(pdfium.PDFIUM_INFO))
                else:
                    image = work / 'page.png'
                    with closing(page.render(scale=min(300 / 72, 5000 / max(page.get_size())), grayscale=True)) as bitmap:
                        bitmap.to_pil().save(image)
                    yield image_page(image, i + 1, ocr)
                    image.unlink()


def read(path, work, ocr):
    for member in finais(path, '', work):
        base = dict(member=member.caminho.removeprefix(' / ') or None,
                    member_sha256=member.sha256, member_size=member.tamanho)
        count = 0
        try:
            if member.motivo:
                yield dict(base, method='unread', error=member.motivo)
                continue
            if member.formato == 'pdf':
                for page in pdf_pages(member.disco, work, ocr):
                    yield {**base, **page}
                    count += 1
            elif member.formato in ('png', 'jpg'):
                yield {**base, **image_page(member.disco, 1, ocr)}
                count += 1
            else:
                for reader, version, locator, text in office.read(member.disco, member.formato):
                    count += 1
                    yield dict(base, page=count, locator=locator, text=text, method='native',
                               reader=reader, version=version)
            if not count:
                yield dict(base, method='unread', error='sem texto ou formato sem leitor')
        except (pdfium.PdfiumError, *office.READ_ERRORS) as error:
            yield dict(base, method='unread', error=type(error).__name__)
