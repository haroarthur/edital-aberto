"""Download the 52 needs and 236 questions from one commit and measure what a question reads."""
import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb

from edital_aberto.search.index import index_day
from edital_aberto.search.passages import json_lines
from edital_aberto.search.query import Index, excerpts, quote_accepted, search_documents

REVISION = '3a35b77c9f776b035da82b4bae82ce3a1db72109'
# The three files of that revision and their SHA-256, so a cut download is never read as the set.
CORPUS = {'test.jsonl': 'ddcfe7925348df1ce62ddaaa5bb6908eb559d837b08d1c6483760b861084f8cc',
          'validation.jsonl': '6059da12f511ad2677bca8e4ccac9e10cb218709b5979af39244abe85e3aea98',
          'train.jsonl': '1b1264a1b809acffab03e888ac411ab0b993df22e4c9dbdcdcf8c010ebc532e3'}
NOTICE = 50_000

COMMIT = 'dfb4fb8'
PATHS = ('tests/acceptance/search', 'tests/acceptance/sergipe-questions', 'tests/acceptance/ten-state-questions')
HEADER = '=== '


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('commit', nargs='?', default=COMMIT)
    parser.add_argument('--repo', type=Path, default=Path('.'))
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args(argv)
    out = args.out.resolve()
    repo = args.repo.resolve()
    if out == repo or repo in out.parents:
        print('a saída tem de ficar fora do repositório', file=sys.stderr)
        return 1
    sets = out / 'sets'
    sets.mkdir(parents=True, exist_ok=True)
    archive = subprocess.run(['git', '-C', str(repo), 'archive', args.commit, *PATHS], check=True, capture_output=True)
    subprocess.run(['tar', '-x', '-C', str(sets)], input=archive.stdout, check=True)
    corpus = download_corpus(out / 'corpus')
    report = measure(sets, out / 'index', out / 'pages', corpus)
    volume = out / 'volume' / 'volume.json'
    if volume.is_file():
        report['volume'] = json.loads(volume.read_text(encoding='utf-8'))
    report['commit'] = subprocess.run(['git', '-C', str(repo), 'rev-parse', args.commit],
                                      check=True, capture_output=True, text=True).stdout.strip()
    (out / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({k: report[k] for k in ('necessidades', 'perguntas', 'recall', 'bytes_mediana')}, ensure_ascii=False))
    return 0


def measure(sets, dest, pages, out_corpus=None):
    needs = json.loads((sets / 'tests/acceptance/search/needs.json').read_text(encoding='utf-8'))
    questions = load_questions(sets)
    written = write_pages(pages, questions)
    files = sorted(pages.glob('*.jsonl'))
    index_day(dest, '2026-01-01', files) if files else None
    index = Index(dest, pages)
    tenders, asked = {}, []
    for item in questions:
        if item['tender'] in tenders:
            continue
        share = indexed_share(dest, item['control'], item['declared_chars'])
        tenders[item['tender']] = dict(contratacao=item['tender'], controle=item['control'],
                                       paginas_no_commit=item['pages_present'], paginas_declaradas=item['declared_pages'],
                                       caracteres_declarados=item['declared_chars'], **share)
    for item in questions:
        if item['skipped']:
            continue
        found = search_documents(index, [item['question']], [item['control']])
        hits = excerpts(index, found['ordenados'][:1])
        downloaded = sum(index.opened.values())
        cited = cited_bytes(index, item)
        asked.append(dict(id=item['id'], contratacao=item['tender'], baixado_bytes=downloaded + cited,
                          busca_bytes=downloaded, pagina_citada_bytes=cited, trecho=bool(hits and hits[0].get('trecho'))))
    quotes = quote_checks(questions)
    sizes = sorted(row['baixado_bytes'] for row in asked)
    recall = score_corpus(sets, out_corpus) if out_corpus else None
    return dict(necessidades=len(needs), perguntas=len(asked), perguntas_baixadas=len(questions),
                recall=None if recall is None else recall['corte_20'], recall_cortes=recall,
                recall_motivo=None if recall else 'a revisão pública não foi baixada; a medida não inventa o recall',
                contratacoes=list(tenders.values()), perguntas_bytes=asked, citacoes=quotes,
                bytes_mediana=sizes[len(sizes) // 2] if sizes else None, paginas_gravadas=len(written))


def load_questions(sets):
    loaded = []
    benchmark = json.loads((sets / 'tests/acceptance/sergipe-questions/benchmark-202-questions.json').read_text(encoding='utf-8'))
    for tender, meta in benchmark['tenders'].items():
        texts = read_tender_texts(sets / 'tests/acceptance/sergipe-questions/page-texts' / tender)
        declared_pages = sum(doc.get('pages') or 0 for doc in meta['docs'])
        declared_chars = sum(doc.get('chars') or 0 for doc in meta['docs'])
        for question in benchmark['questions']:
            if question['tender'] != tender:
                continue
            loaded.append(dict(id=question['id'], tender=tender, control=meta['k'], question=question['question'],
                               skipped=question.get('status') == 'not_run', texts=texts, pages=question.get('pages') or [],
                               quotes=[], declared_pages=declared_pages, declared_chars=declared_chars,
                               pages_present=sum(len(pages) for pages in texts.values()), url=f'https://pncp.gov.br/app/editais/{meta["k"]}'))
    sources = json.loads((sets / 'tests/acceptance/ten-state-questions/sources.json').read_text(encoding='utf-8'))
    root = sets / 'tests/acceptance/ten-state-questions'
    for path in sorted((root / 'questions-and-answers').glob('U*.json')):
        body = json.loads(path.read_text(encoding='utf-8'))
        tender = body['tender']
        texts = read_tender_texts(root / 'page-texts' / tender)
        present = sum(len(pages) for pages in texts.values())
        for question in body['questions']:
            loaded.append(dict(id=question['id'], tender=tender, control=sources[tender]['source_id'],
                               question=question['question'], skipped=False, texts=texts, pages=[],
                               quotes=[(group['quote'], group['pages']) for group in question.get('groups', [])],
                               declared_pages=None, declared_chars=None,
                               pages_present=present, url=sources[tender]['urls'][0]))
    return loaded


def read_tender_texts(folder):
    found = {}
    if not folder.is_dir():
        return found
    for path in sorted(folder.glob('*.txt')):
        pages, name, lines = {}, None, []
        for line in path.read_text(encoding='utf-8').splitlines():
            if line.startswith(HEADER) and line.endswith('===') and ' PAGE ' in line:
                if name:
                    pages[number] = '\n'.join(lines).strip('\n')
                name, number = line.split(' PAGE ')
                name, number, lines = name.removeprefix(HEADER).strip(), int(number.removesuffix('===')), []
            else:
                lines.append(line)
        if name:
            pages[number] = '\n'.join(lines).strip('\n')
        found[path.stem] = pages
    return found


def write_pages(pages, questions):
    pages.mkdir(parents=True, exist_ok=True)
    written, seen = [], set()
    for item in questions:
        key = item['control']
        if key in seen:
            continue
        seen.add(key)
        for doc, body in item['texts'].items():
            path = pages / f'{safe(key)}-{doc}.jsonl'
            receipt = dict(url=f'{item["url"]}#{doc}', control=key, title=doc, at='2026-01-01T12:00:00-03:00', attempt=1,
                           sha256=None, size=None)
            lines = [json.dumps(receipt, ensure_ascii=False)]
            for number, text in body.items():
                lines.append(json.dumps(dict(receipt, member=doc, page=number, text=text, method='native'), ensure_ascii=False))
            path.write_text('\n'.join(lines) + '\n', encoding='utf-8')
            written.append(path)
    return written


def cited_bytes(index, item):
    opened = 0
    for doc, number in citations(item):
        name = f'{safe(item["control"])}-{doc}.jsonl'
        path = index.pages.folder / name
        if path.is_file() and f'pages/{name}' not in index.opened:
            opened += path.stat().st_size
            index.page_text(name, '2026-01-01T12:00:00-03:00', number, doc)
    return opened


def citations(item):
    found = []
    for group in item['pages']:
        for pair in group:
            if isinstance(pair, list) and len(pair) == 2:
                found.append(tuple(pair))
    for _, pages in item['quotes']:
        for pair in pages:
            found.append(tuple(pair))
    return found[:1]


def indexed_share(dest, control, declared):
    files = sorted(Path(dest).glob('search/*/coverage/*.parquet'))
    if not files:
        return dict(caracteres_no_indice=0, paginas_no_indice=0, arquivos_no_indice=0, parcela_lida=None)
    listed = '[' + ', '.join(" '" + str(path).replace("'", "''") + "'" for path in files) + ']'
    with duckdb.connect() as db:
        chars, pages, files_n = db.execute(
            f"""SELECT coalesce(sum(chars), 0), count(*) FILTER (method <> 'unread'), count(DISTINCT url)
            FILTER (method <> 'unread') FROM read_parquet({listed}) WHERE control = ?""", [control]).fetchone()
    return dict(caracteres_no_indice=chars, paginas_no_indice=pages, arquivos_no_indice=files_n,
                parcela_lida=None if not declared else round(chars / declared, 4))


def download_corpus(folder):
    """The public revision named in the evaluation readme. It stays in the output folder."""
    from urllib.parse import urlsplit
    from urllib.request import urlopen
    folder.mkdir(parents=True, exist_ok=True)
    root = f'https://huggingface.co/datasets/Licitei/Brazilian-Public-Procurement-Notices/resolve/{REVISION}'
    for name, digest in CORPUS.items():
        dest = folder / name
        if dest.is_file() and _sha256(dest) == digest:
            continue
        partial = dest.with_suffix('.part')
        with urlopen(f'{root}/{name}', timeout=120) as response:
            if urlsplit(response.url).scheme != 'https':
                raise ValueError('o download não ficou em HTTPS')
            with partial.open('wb') as handle:
                while chunk := response.read(1 << 20):
                    handle.write(chunk)
        if _sha256(partial) != digest:
            raise ValueError(f'{name} não confere com a revisão pública; rode de novo')
        partial.replace(dest)
    return folder


def _sha256(path):
    with path.open('rb') as handle:
        return hashlib.file_digest(handle, 'sha256').hexdigest()


def score_corpus(sets, corpus):
    if not corpus or not all((corpus / name).is_file() for name in CORPUS):
        return None
    needs = json.loads((sets / 'tests/acceptance/search/needs.json').read_text(encoding='utf-8'))
    first = json.loads((sets / 'tests/acceptance/search/agentq.json').read_text(encoding='utf-8'))
    second = json.loads((sets / 'tests/acceptance/search/agentq2.json').read_text(encoding='utf-8'))
    judged = json.loads((sets / 'tests/acceptance/search/judged.json').read_text(encoding='utf-8'))
    source_ids = json.loads((sets / 'tests/acceptance/search/source-ids.json').read_text(encoding='utf-8'))
    texts = {}
    for name in CORPUS:
        for line in json_lines((corpus / name).read_text(encoding='utf-8')):
            row = json.loads(line)
            texts.setdefault(row['source_id'], (row.get('document_text') or '')[:NOTICE])
    return score_needs(needs, first, second, judged, source_ids, texts)


def score_needs(needs, first, second, judged, source_ids, texts):
    """The rule in tests/acceptance/search/README.md, on the passages and the ranking that search serves."""
    with TemporaryDirectory() as temporary:
        root = Path(temporary)
        files = write_notices(root / 'pages', source_ids, texts)
        index_day(root / 'index', '2026-01-01', files)
        index = Index(root / 'index', root / 'pages')
        cuts = {10: [], 20: [], 50: [], 100: []}
        narrow, hits_at_10, unjudged = [], [], 0
        for need in needs:
            key = need['id'] if isinstance(need, dict) else need
            clear = {int(name.split('|')[1]) for name, mark in judged.items() if name.startswith(f'{key}|') and mark == 2}
            if not clear:
                continue
            found = search_documents(index, [*first[key]['queries'], *second[key]], None)
            ordered = [int(hit['numeroControlePNCP'][:14]) for hit in found['ordenados']]
            for cut, bucket in cuts.items():
                bucket.append(sum(position in clear for position in ordered[:cut]) / min(cut, len(clear)))
            if len(clear) <= 15:
                narrow.append(cuts[20][-1])
            hits_at_10.append(sum(position in clear for position in ordered[:10]))
            unjudged += sum(f'{key}|{position}' not in judged for position in ordered[:10])
    counted = len(cuts[20]) or 1
    return dict(corte_10=round(sum(cuts[10]) / counted, 4), corte_20=round(sum(cuts[20]) / counted, 4),
                corte_50=round(sum(cuts[50]) / counted, 4), corte_100=round(sum(cuts[100]) / counted, 4),
                corte_20_ate_15=round(sum(narrow) / (len(narrow) or 1), 4), acertos_em_10=round(sum(hits_at_10) / counted, 4),
                nao_julgados_em_10=round(unjudged / (10 * counted), 4), necessidades=len(cuts[20]))


def write_notices(pages, source_ids, texts):
    """Each notice as one page of one tender, numbered by its position in the judged list."""
    pages.mkdir(parents=True)
    files = []
    for position, source_id in enumerate(source_ids):
        receipt = dict(url=source_id, control=f'{position:014d}-1-000001/2026', title='edital',
                       at='2026-01-01T12:00:00-03:00', attempt=0, sha256=None, size=None)
        row = dict(receipt, page=1, text=texts.get(source_id) or '', method='native')
        files.append(pages / f'{position}.jsonl')
        files[-1].write_text('\n'.join(json.dumps(line, ensure_ascii=False) for line in (receipt, row)) + '\n',
                             encoding='utf-8')
    return files


def quote_checks(questions):
    accepted = total = 0
    for item in questions:
        for quote, pages in item['quotes']:
            for doc, number in pages[:1]:
                text = item['texts'].get(doc, {}).get(number, '')
                accepted += quote_accepted(text, quote)
                total += 1
    return dict(aceitas=accepted, conferidas=total)


def safe(control):
    return control.replace('/', '-')


if __name__ == '__main__':
    raise SystemExit(main())
