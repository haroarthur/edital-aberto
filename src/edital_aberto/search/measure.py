"""Download the 52 needs and 236 questions from one commit and measure what a question reads."""
import argparse
import json
import subprocess
import sys
from pathlib import Path

from edital_aberto.search.index import index_day
from edital_aberto.search.query import Index, quote_accepted, search_documents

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
    report = measure(sets, out / 'index', out / 'pages')
    report['commit'] = subprocess.run(['git', '-C', str(repo), 'rev-parse', args.commit],
                                      check=True, capture_output=True, text=True).stdout.strip()
    (out / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({k: report[k] for k in ('necessidades', 'perguntas', 'recall', 'bytes_mediana')}, ensure_ascii=False))
    return 0


def measure(sets, dest, pages):
    needs = json.loads((sets / 'tests/acceptance/search/needs.json').read_text(encoding='utf-8'))
    questions = load_questions(sets)
    written = write_pages(sets, pages, questions)
    files = sorted(pages.glob('*.jsonl'))
    index_day(dest, '2026-01-01', files)
    index = Index(dest, pages)
    tenders, asked = {}, []
    for item in questions:
        if item['tender'] in tenders:
            continue
        text_chars = sum(len(text) for pages in item['texts'].values() for text in pages.values())
        declared = item['declared_chars']
        tenders[item['tender']] = dict(contratacao=item['tender'], controle=item['control'],
                                       paginas_no_commit=item['pages_present'], paginas_declaradas=item['declared_pages'],
                                       caracteres_no_commit=text_chars, caracteres_declarados=declared,
                                       parcela_lida=None if not declared else round(text_chars / declared, 4))
    for item in questions:
        if item['skipped']:
            continue
        try:
            hits, downloaded = search_documents(index, [item['question']], [item['control']])
        except ValueError:
            hits, downloaded = [], 0
        cited = cited_bytes(index, item)
        asked.append(dict(id=item['id'], contratacao=item['tender'], baixado_bytes=downloaded + cited,
                          busca_bytes=downloaded, pagina_citada_bytes=cited, trecho=bool(hits)))
    quotes = quote_checks(questions)
    sizes = sorted(row['baixado_bytes'] for row in asked)
    return dict(necessidades=len(needs), perguntas=len(asked), perguntas_baixadas=len(questions),
                recall=None, recall_motivo='os 1.336 textos de edital não estão neste commit; a medida não inventa o recall',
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
                               pages_present=sum(len(pages) for pages in texts.values()), url=f'https://pncp.gov.br/app/editais/{meta["k"]}',
                               files=texts))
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
                               pages_present=present, url=sources[tender]['urls'][0], files=texts))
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


def write_pages(sets, pages, questions):
    pages.mkdir(parents=True, exist_ok=True)
    written, seen = [], set()
    for item in questions:
        key = item['control']
        if key in seen:
            continue
        seen.add(key)
        for doc, body in item['files'].items():
            path = pages / f'{safe(key)}-{doc}.jsonl'
            receipt = dict(url=item['url'], control=key, title=doc, at='2026-01-01T12:00:00-03:00', attempt=1,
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
        path = index.pages / name
        if path.is_file() and f'pages/{name}' not in index.read:
            opened += path.stat().st_size
            text, _ = index.page_text(name, number, doc)
            item.setdefault('checked', []).append((text, number))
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
