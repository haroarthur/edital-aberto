"""Answers about tenders, read straight from the published tables."""
import json
from datetime import date, datetime, timedelta
from threading import Timer
from zoneinfo import ZoneInfo

import duckdb

from edital_aberto.pncp.identifiers import CONTROL_PATTERNS, UFS, control_parts
from edital_aberto.tables.archive import CURRENT_ROWS, Archive, index_file, open_file, read_files, table_file

BRASILIA = ZoneInfo('America/Sao_Paulo')
KINDS = ('purchase', 'item', 'result', 'document', 'contract', 'price_record', 'amendment', 'commitment', 'event')
SETTINGS = dict(TimeZone=BRASILIA.key, threads=4, memory_limit='1GB', temp_directory='', preserve_insertion_order=False,
                python_enable_replacements=False, autoload_known_extensions=False, autoinstall_known_extensions=False,
                allow_community_extensions=False)
ANSWER = 40_000  # characters, about 10,000 tokens: assistants cut or refuse longer tool answers
FILES = 200  # one per state and day: a week of the whole country, about 150 MB, or six months of one state
SECONDS = 20

# The words must be in the title, or in one same item with the title completing them, and that item is the one
# the benefit is asked of. A value up to 1 real is a placeholder, so it neither passes nor fails a value filter.
# Only numbers are kept until the page is known: a common word is in most items, and their content would not fit in memory.
SEARCH = r"""CREATE OR REPLACE TEMP TABLE found AS
WITH tender AS (
    SELECT purchase, strip_accents(lower(data->>'objetoCompra')) AS text, <words in text> AS words,
           (data->>'valorTotalEstimado')::DOUBLE AS value
    FROM open_filtered JOIN purchase USING (purchase)
), judged AS (
    SELECT purchase, entity::INTEGER AS number, data->>['descricao', 'orcamentoSigiloso', 'tipoBeneficio'] AS said,
           strip_accents(lower(said[1])) AS text, <words in text> AS words, coalesce(said[2]::BOOLEAN, false) AS secret,
           $beneficio IS NULL OR coalesce(said[3]::INTEGER = $beneficio, false) AS benefited
    FROM item
), matched AS (
    SELECT purchase, bool_or(benefited) AS benefited, bool_or(secret) AS secret, list(number ORDER BY number) FILTER (benefited
           AND list_bool_or(i.words) AND list_bool_and(list_transform(list_zip(i.words, t.words), lambda pair: pair[1] OR pair[2]))) AS items
    FROM judged i JOIN tender t USING (purchase) GROUP BY purchase
)
SELECT purchase, secret, items, list_bool_and(words) AND ($beneficio IS NULL OR coalesce(benefited, false)) AS titled,
       CASE WHEN $valor_minimo IS NULL AND $valor_maximo IS NULL THEN true
            WHEN value > 1 THEN value >= coalesce($valor_minimo, 0) AND value <= coalesce($valor_maximo, 'infinity'::DOUBLE)
            END AS valued
FROM tender LEFT JOIN matched USING (purchase) WHERE titled OR items IS NOT NULL"""

GONE = dict(history='excluída do PNCP, segundo o histórico do próprio PNCP', address='o endereço no PNCP deixou de responder')
INDEXED = {'dataEncerramentoProposta', 'situacaoCompraId'}  # all that a day knows of the earlier value of a closed tender


def fit(rows, offset, total, budget=ANSWER):
    """The rows that fit in one answer, and where the next one starts."""
    size = kept = 0
    for row in rows:
        size += len(json.dumps(row, ensure_ascii=False))
        if kept and size > budget:
            break
        kept += 1
    return rows[:kept], offset + kept if kept and offset + kept < total else None


def head(control, seen_at):
    cnpj, sequence, year = control_parts('compra', control)
    return dict(numeroControlePNCP=control, enderecoPNCP=f'https://pncp.gov.br/app/editais/{cnpj}/{year}/{int(sequence)}',
                ultima_verificacao=seen_at)


def summary(data, secret=None):
    unit, value = data.get('unidadeOrgao') or {}, data.get('valorTotalEstimado')
    return dict(objetoCompra=data.get('objetoCompra'), orgao=(data.get('orgaoEntidade') or {}).get('razaoSocial'),
                municipio=unit.get('municipioNome'), uf=unit.get('ufSigla'), modalidade=data.get('modalidadeNome'),
                situacao=data.get('situacaoCompraNome'), dataAberturaProposta=data.get('dataAberturaProposta'),
                dataEncerramentoProposta=data.get('dataEncerramentoProposta'),
                valorTotalEstimado=value if value and value > 1 else 'sigiloso' if secret else 'simbólico' if value else 'não informado',
                **(dict(itens_com_valor_sigiloso=True) if secret else {}))


def change(kind, entity, url, seen_at, data, previous):
    """What a row says now, what left, or each field from what to what."""
    new, old = (json.loads(text) if text else None for text in (data, previous))
    shown = summary(new) if new and kind == 'purchase' else new
    said = (dict(retirado=old) if new is None else dict(novo=shown) if old is None else
            dict(mudou={k: dict(antes=old[k], depois=v) for k, v in new.items() if k in old and old[k] != v}))
    if new and old is not None and old.keys() <= INDEXED:
        said |= dict(agora=shown, aviso='O acervo já tinha este registro, de uma contratação encerrada, e o dia não guarda o valor '
                                        'anterior dos outros campos: get_tender compara os dias.')
    return dict(tabela=kind, registro=entity, **said, origem=url, visto_em=seen_at)


class Reader:
    def __init__(self, source, states, now=lambda: datetime.now(BRASILIA), cache=None, pages=None):
        chosen = {state.strip().upper() for state in states.split(',')}
        self.states = sorted(UFS if chosen == {'BR'} else chosen)
        if not UFS.issuperset(self.states):
            raise ValueError('informe siglas de estados, ou BR para o país inteiro')
        self.archive, self.now, self.pages = Archive(source, cache), now, pages
        self.db = duckdb.connect()
        # The order matters: the last two lines close the disk and the network, then forbid changing any of it.
        for name, value in (SETTINGS | dict(allowed_directories=[str(self.archive.folder)])).items():
            self.db.execute(f'SET {name} = ?', [value])
        self.db.execute(CURRENT_ROWS)
        self.db.execute('SET enable_external_access = false')
        self.db.execute('SET lock_configuration = true')

    def ask(self, tool, arguments):
        """Answer from the edition published now. A missing file means that a newer edition has just replaced it, in
        the archive or, when another session saw it first, among the files kept in this computer."""
        for last_try in (False, True):
            try:
                self.catalog = self.archive.catalog()
                self.db.execute('SET VARIABLE now = ?', [self.now().astimezone(BRASILIA).replace(tzinfo=None)])
                return getattr(self, tool)(**arguments)
            except (FileNotFoundError, duckdb.IOException) as error:
                if last_try:
                    raise ValueError(f'não foi possível ler do acervo: {error}') from error

    def chosen(self, uf):
        if uf is not None and uf not in self.states:
            raise ValueError(f"escolha um dos estados desta instalação: {', '.join(self.states)}")
        return [uf] if uf else self.states

    def coverage(self, states, **facts):
        """What an answer stands on. PNCP list pages that never answered may hide a tender of any state."""
        late = self.now().astimezone(BRASILIA).date() - date.fromisoformat(self.catalog['last_day'])
        gaps, short = self.catalog['gaps'], self.catalog['differences']
        return dict(estados='BR' if len(states) == len(UFS) else states, primeiro_dia=self.catalog['first_day'], ultimo_dia=self.catalog['last_day'],
                    dias_de_atraso=max(late.days - 1, 0), **facts, listas_sem_resposta=dict(total=len(gaps), primeiras=gaps[:3]),
                    listas_incompletas=None if short is None else dict(total=len(short), primeiras=[
                        dict(lista=one['list'], informados=one['total'], lidos=one['distinct']) for one in short[:3]]))

    def show_open(self, states):
        """Name the rows of the tenders open at this moment: the tenders in a table, the other kinds left in the files."""
        rows = read_files(self.archive.files(open_file(self.catalog['last_day'], uf) for uf in states))
        self.db.execute(f"""CREATE OR REPLACE TABLE purchase AS SELECT purchase, entity, url, seen_at, data FROM {rows}
            WHERE kind = 'purchase' AND (data->>'dataEncerramentoProposta')::TIMESTAMP > getvariable('now')""")
        for kind in (*KINDS[1:-1], 'gap'):
            self.db.execute(f"""CREATE OR REPLACE VIEW {kind} AS SELECT purchase, entity, url, seen_at, data
                FROM {rows} WHERE kind = '{kind}' AND purchase IN (SELECT purchase FROM purchase)""")
        total, oldest, unread = self.db.execute("""SELECT count(*), min(seen_at)::VARCHAR,
            count(*) FILTER (purchase NOT IN (SELECT purchase FROM item)) FROM purchase""").fetchone()
        return self.coverage(states, escopo='licitações que ainda recebem ou vão receber propostas', licitacoes=total,
                             sem_itens_lidos=unread, verificacao_mais_antiga=oldest)

    def search(self, words, uf=None, municipio=None, cnpj=None, modalidade=None, prazo_ate=None, valor_minimo=None,
               valor_maximo=None, beneficio=None, limit=20, offset=0, offset_trechos=0, formulacoes=None, controles=None):
        [needles] = self.db.execute(r"SELECT list_distinct(regexp_extract_all(strip_accents(lower(?)), '[a-z0-9]+'))", [words]).fetchone()
        if not needles:
            raise ValueError('informe ao menos uma palavra')
        coverage = self.show_open(self.chosen(uf))
        self._open_filtered(municipio, cnpj, modalidade, prazo_ate, beneficio)
        words_in_text = '[' + ', '.join(rf"coalesce(regexp_matches(text, '\b{word}\b'), false)" for word in needles) + ']'
        self.db.execute(SEARCH.replace('<words in text>', words_in_text), dict(
            beneficio=beneficio, valor_minimo=valor_minimo, valor_maximo=valor_maximo))
        total, unpriced = self.db.execute('SELECT count(*) FILTER (valued), count(*) FILTER (valued IS NULL) FROM found').fetchone()
        self.db.execute("""CREATE OR REPLACE TEMP TABLE shown AS
            SELECT p.*, secret, titled, items FROM found JOIN purchase p USING (purchase) WHERE valued
            ORDER BY data->>'dataEncerramentoProposta', purchase LIMIT ? OFFSET ?""", [limit, offset])
        first_items = {}
        for control, data, seen_at in self.db.execute("""SELECT purchase, data, i.seen_at::VARCHAR
                FROM item i JOIN (SELECT purchase, unnest(items[:5]) AS number FROM shown) USING (purchase)
                WHERE entity = number::VARCHAR ORDER BY number""").fetchall():
            record = json.loads(data)
            first_items.setdefault(control, []).append(dict(
                {k: record.get(k) for k in ('numeroItem', 'descricao', 'quantidade', 'unidadeMedida', 'valorUnitarioEstimado',
                                            'orcamentoSigiloso', 'tipoBeneficioNome')}, visto_em=seen_at))
        rows = self.db.execute("""SELECT purchase, seen_at::VARCHAR, data, url, secret, titled, coalesce(len(items), 0),
                (SELECT list({'data': g.data, 'url': g.url, 'seen_at': g.seen_at::VARCHAR}) FROM gap g WHERE g.purchase = s.purchase)
            FROM shown s ORDER BY data->>'dataEncerramentoProposta', purchase""").fetchall()
        hits = [dict(**head(control, seen_at), **summary(json.loads(data), secret), origem=url, palavras_no_objeto=titled,
                     itens_com_as_palavras=count, primeiros_itens=first_items.get(control, []),
                     lacunas=[dict(json.loads(g['data']), origem=g['url'], visto_em=g['seen_at']) for g in gaps or []])
                for control, seen_at, data, url, secret, titled, count, gaps in rows]
        hits, following = fit(hits, offset, total)
        answer = dict(resultados=hits, total=total, proximo_offset=following, cobertura=coverage,
                      **(dict(fora_por_nao_ter_valor=unpriced) if unpriced else {}))
        try:
            return self._with_documents(answer, words, valor_minimo, valor_maximo, formulacoes, controles, limit,
                                        offset_trechos)
        except OSError as error:
            return answer | dict(avisos=[f'os documentos não puderam ser lidos agora: {error}'])

    def _open_filtered(self, municipio, cnpj, modalidade, prazo_ate, beneficio):
        """One filtered table. The title search and the document search both read it."""
        self.db.execute(r"""CREATE OR REPLACE TEMP TABLE open_filtered AS
            SELECT purchase FROM purchase
            WHERE ($municipio IS NULL OR strip_accents(lower(data->>'$.unidadeOrgao.municipioNome')) = strip_accents(lower($municipio)))
              AND ($cnpj IS NULL OR (data->>'$.orgaoEntidade.cnpj') = upper(regexp_replace($cnpj, '\W', '', 'g')))
              AND ($modalidade IS NULL OR (data->>'modalidadeId')::INTEGER = $modalidade)
              AND ($prazo_ate IS NULL OR (data->>'dataEncerramentoProposta')::DATE <= $prazo_ate::DATE)
              AND ($beneficio IS NULL OR purchase IN (SELECT purchase FROM item
                   WHERE (data->>'tipoBeneficio')::INTEGER = $beneficio))""",
                        dict(municipio=municipio, cnpj=cnpj, modalidade=modalidade, prazo_ate=prazo_ate, beneficio=beneficio))

    def _with_documents(self, answer, words, valor_minimo, valor_maximo, formulacoes, controles, limit, offset):
        """Document passages, when an index was published beside the tables. Absent index leaves the answer as it was."""
        index = self._index()
        if index is None:
            if formulacoes or controles:
                raise ValueError('o índice de busca não está nesta pasta')
            return answer
        from edital_aberto.search.query import excerpts, file_share, search_documents
        if controles:
            chosen = controles
        else:
            chosen = [row[0] for row in self.db.execute(r"""SELECT purchase FROM open_filtered JOIN purchase USING (purchase)
                WHERE ($valor_minimo IS NULL AND $valor_maximo IS NULL OR (data->>'valorTotalEstimado')::DOUBLE > 1
                   AND (data->>'valorTotalEstimado')::DOUBLE >= coalesce($valor_minimo, 0)
                   AND (data->>'valorTotalEstimado')::DOUBLE <= coalesce($valor_maximo, 'infinity'::DOUBLE))""",
                dict(valor_minimo=valor_minimo, valor_maximo=valor_maximo)).fetchall()]
        found = search_documents(index, formulacoes if formulacoes is not None else [words], chosen)
        window = found['ordenados'][offset:offset + limit]
        remaining = ANSWER - len(json.dumps(answer, ensure_ascii=False))
        shown = excerpts(index, window) if remaining > 0 else []
        shown, following = fit(shown, offset, len(found['ordenados']), max(remaining, 0))
        listed = self._listed_files([hit['numeroControlePNCP'] for hit in shown])
        for hit in shown:
            address = head(hit['numeroControlePNCP'], hit.get('lido_em'))
            hit['enderecoPNCP'] = address['enderecoPNCP']
            hit['ultima_verificacao'] = hit.get('lido_em')
            hit['parcela_lida'] = file_share(hit.get('arquivos'), listed.get(hit['numeroControlePNCP'], []))
            hit.pop('arquivos', None)
            hit.pop('trecho_id', None)
            hit.pop('pontos', None)
        extra = dict(trechos=shown, trechos_total=len(found['ordenados']), trechos_proximo_offset=following,
                     baixado_bytes=sum(index.read.values()), indice_ate=found['indice_ate'],
                     licitacoes_sem_texto=found['licitacoes_sem_texto'])
        if found['avisos']:
            extra['avisos'] = found['avisos']
        if found['lista_cortada']:
            extra['lista_cortada'] = True
        if formulacoes is None:
            extra['aviso_formulacoes'] = 'Uma formulação só. Várias formas de escrever acham mais.'
        return answer | extra

    def _listed_files(self, controls):
        if not controls:
            return {}
        try:
            rows = self.db.execute('SELECT purchase, url FROM document WHERE purchase IN (SELECT unnest(?))', [controls]).fetchall()
        except duckdb.CatalogException:
            self.show_open(self.states)
            rows = self.db.execute('SELECT purchase, url FROM document WHERE purchase IN (SELECT unnest(?))', [controls]).fetchall()
        found = {}
        for control, url in rows:
            found.setdefault(control, []).append(url)
        return found

    def _index(self):
        from edital_aberto.search.query import Index
        index = Index(self.archive.folder, self.pages, archive=self.archive)
        try:
            index.catalog()
        except FileNotFoundError:
            return None
        return index

    def fetch(self, control, url, pagina, membro=None, citacao=None):
        index = self._index()
        if index is None:
            raise ValueError('o índice de busca não está nesta pasta')
        from edital_aberto.search.query import file_share, open_page
        answer = open_page(index, control, url, pagina, membro, citacao)
        address = head(control, answer.get('lido_em'))
        answer['enderecoPNCP'] = address['enderecoPNCP']
        answer['ultima_verificacao'] = answer.get('lido_em')
        answer['parcela_lida'] = file_share(answer.get('arquivos'), self._listed_files([control]).get(control, []))
        answer.pop('arquivos', None)
        return answer

    def rows(self, days, states):
        """SQL that reads the rows of these days and states."""
        return rf"""(SELECT * EXCLUDE (filename), regexp_extract(filename, '([0-9-]{{10}})[/\\][A-Z]{{2}}\.parquet$', 1) AS day
            FROM {read_files(self.archive.files(table_file(day, state) for day in days for state in states))})"""

    def changes(self, days):
        """What each of these days changed, added or removed in the tender of table seen, the newest first. Each day after
        the first is compared both ways, because a row that did not exist the day before is still a change."""
        self.db.execute("CREATE OR REPLACE TEMP VIEW so_far AS SELECT * FROM seen WHERE day <= getvariable('day')")
        self.db.execute("CREATE OR REPLACE TEMP TABLE before AS SELECT kind, entity, url, data FROM seen LIMIT 0")
        found = []
        for index, day in enumerate(days):
            self.db.execute('SET VARIABLE day = ?', [day])
            self.db.execute("CREATE OR REPLACE TEMP TABLE state AS FROM current_rows('so_far') WHERE kind NOT IN ('event', 'gap')")
            # The first day has no earlier rows. A later day must also keep a row that exists only now.
            join = 'LEFT' if index == 0 else 'FULL'
            found[:0] = self.db.execute(f"""SELECT kind, entity, coalesce(s.url, r.url), coalesce(s.seen_at, r.seen_at)::VARCHAR, s.data, b.data
                FROM before b {join} JOIN state s USING (kind, entity), LATERAL (
                    SELECT arg_max(url, seen_at) AS url, max(seen_at) AS seen_at FROM seen WHERE day = getvariable('day') AND kind <> 'gap'
                        AND (kind = b.kind AND entity = b.entity OR split_part(url, '?', 1) = split_part(b.url, '?', 1))) r
                WHERE s.data IS DISTINCT FROM b.data ORDER BY 4 DESC, kind, entity""").fetchall()
            self.db.execute('CREATE OR REPLACE TEMP TABLE before AS SELECT kind, entity, url, data FROM state')
        return [row for row in (change(*row) for row in found) if row.get('mudou') != {}]

    def get_tender(self, control, tabela=None, offset=0):
        year, known = int(control_parts('compra', control)[2]), None
        # A number belongs to the year of the notice or to the next one, so no older month can hold it.
        for folder in self.catalog['index']:
            if int(folder[6:10]) < year - 1:
                break
            known = self.db.execute("""SELECT uf, days::VARCHAR[], greatest(seen_at, history_at)::VARCHAR, gone_by, gone::VARCHAR,
                    (gone IS NULL OR gone_by = 'list') AND status = 1 AND deadline > getvariable('now')
                FROM read_parquet(?) WHERE control = ?""", [self.archive.file(index_file(folder, control[12:14])), control]).fetchone()
            if known:
                break
        if not known:
            return dict(**head(control, None), encontrada=False, dados=[], aviso='Não está no acervo, que guarda só licitações vistas '
                        'abertas desde o primeiro dia. Isso não prova que não exista no PNCP.', cobertura=self.coverage(UFS))
        uf, days, seen_at, gone_by, gone, is_open = known
        self.db.execute(f'CREATE OR REPLACE TEMP TABLE seen AS FROM {self.rows(days, [uf])} WHERE purchase = ?', [control])
        current = self.db.execute("""SELECT kind, entity, url, seen_at::VARCHAR, data FROM current_rows('seen')
            ORDER BY kind, url, try_cast(entity AS INTEGER), entity""").fetchall()
        rows = [dict(tabela=kind, campo=json.loads(data), origem=url, visto_em=at)
                for wanted in KINDS for kind, _, url, at, data in current if kind == wanted]
        rows += [dict(tabela='mudanca', campo=row) for row in self.changes(days)]
        totals = {}
        for row in rows:
            totals[row['tabela']] = totals.get(row['tabela'], 0) + 1
        purchase = next((row['campo'] for row in rows if row['tabela'] == 'purchase'), None)
        secret = any(row['campo'].get('orcamentoSigiloso') for row in rows if row['tabela'] == 'item')
        rows = [row for row in rows if tabela in (None, row['tabela'])]
        page, following = fit(rows[offset:], offset, len(rows))
        [checked] = self.db.execute("""SELECT greatest(?::TIMESTAMPTZ, max(seen_at) FILTER (kind <> 'gap' OR data IS NULL))::VARCHAR
            FROM seen""", [seen_at]).fetchone()
        return dict(**head(control, checked), encontrada=True, aberta=is_open, **(summary(purchase, secret) if purchase else {}),
                    **(dict(fora_do_pncp=dict(motivo=GONE[gone_by], desde=gone)) if gone_by in GONE else {}),
                    **(dict(fora_das_listas=dict(motivo='o endereço no PNCP responde, mas as listas deixaram de mostrá-la', desde=gone))
                       if gone_by == 'list' else {}),
                    lacunas=[dict(json.loads(data), origem=url, visto_em=at) for kind, _, url, at, data in current if kind == 'gap'],
                    linhas_por_tabela=totals, dados=page, proximo_offset=following, cobertura=self.coverage([uf], dias_lidos=days))

    def list_changes(self, since, until=None, uf=None, limit=20, offset=0):
        states, days = self.chosen(uf), self.catalog['days']
        start, end = max(date.fromisoformat(since), date.fromisoformat(days[0])), date.fromisoformat(until or days[-1])
        end = min(end, date.fromisoformat(days[-1]))
        asked = [str(start + timedelta(n)) for n in range((end - start).days + 1)]
        published = [day for day in asked if day in days]
        if len(published) * len(states) > FILES:
            raise ValueError(f'peça até {FILES // len(states)} dias por vez, com since e until, ou um só estado em uf')
        coverage = self.coverage(states, desde=str(start), ate=str(end), dias_sem_dados=[day for day in asked if day not in published])
        if not published:
            return dict(resultados=[], total=0, proximo_offset=None, cobertura=coverage)
        rows = f'(FROM {self.rows(published, states)} WHERE changed)'
        # A new deadline, a suspension, a revocation, an annulment or a deletion comes first; tenders never seen before, last.
        self.db.execute(f"""CREATE OR REPLACE TEMP TABLE ranked AS
            SELECT day, purchase, max(seen_at)::VARCHAR AS seen_at, histogram(kind) AS totals,
                   bool_or(kind = 'purchase' AND previous IS NULL AND data IS NOT NULL) AS new,
                   CASE WHEN bool_or(kind = 'event' AND (data->>'tipoLogManutencao') = '2' OR kind = 'purchase' AND previous IS NOT NULL
                            AND ((data->>'situacaoCompraId') IS DISTINCT FROM (previous->>'situacaoCompraId')
                              OR (data->>'dataEncerramentoProposta') IS DISTINCT FROM (previous->>'dataEncerramentoProposta'))) THEN 0
                        WHEN new THEN 2 ELSE 1 END AS rank
            FROM {rows} GROUP BY day, purchase""")
        total = self.db.execute('SELECT count(*) FROM ranked').fetchone()[0]
        entries = {(day, control): dict(**head(control, seen_at), dia=day, mudancas_por_tabela=totals, primeiras_mudancas=[])
                   for day, control, seen_at, totals in self.db.execute("""SELECT day, purchase, seen_at, totals FROM ranked
                       ORDER BY rank, day DESC, purchase LIMIT ? OFFSET ?""", [limit, offset]).fetchall()}
        for day, control, *row in self.db.execute(f"""SELECT day, purchase, kind, entity, url, r.seen_at::VARCHAR, data, previous
                FROM {rows} r JOIN ranked USING (day, purchase)
                WHERE purchase IN (SELECT unnest(?)) AND (kind = 'purchase' OR NOT new)
                QUALIFY row_number() OVER (PARTITION BY day, purchase ORDER BY kind <> 'purchase', kind <> 'event', kind, entity) <= 10
                ORDER BY kind <> 'purchase', kind <> 'event', kind, entity""", [[control for _, control in entries]]).fetchall():
            if (day, control) in entries:
                entries[day, control]['primeiras_mudancas'].append(change(*row))
        page, following = fit([*entries.values()], offset, total)
        return dict(resultados=page, total=total, proximo_offset=following, cobertura=coverage)

    def query(self, sql):
        coverage = self.show_open(self.states)
        [*statements] = self.db.extract_statements(
            f'SELECT to_json(struct_pack(*COLUMNS(*)))::VARCHAR FROM (\n{sql.strip().rstrip(";")}\n) LIMIT 101')
        if [s.type for s in statements] != [duckdb.StatementType.SELECT]:
            raise ValueError('envie um único SELECT')
        timer = Timer(SECONDS, self.db.interrupt)
        timer.start()
        try:
            rows = [json.loads(text, parse_constant=lambda _: None) for (text,) in self.db.execute(statements[0]).fetchall()]
        except duckdb.InterruptException as error:
            raise ValueError(f'a consulta passou de {SECONDS} segundos; restrinja-a') from error
        finally:
            timer.cancel()
        page, _ = fit(rows[:100], 0, len(rows))
        named = {m[0] for m in CONTROL_PATTERNS['compra'].finditer(json.dumps(page))}
        return dict(linhas=page, cortado=len(page) < len(rows), aviso='Cada linha resulta do SELECT sobre todas as licitações da cobertura. '
                    'Um total não pertence a uma contratação; os endereços abaixo são só dos números que aparecem nas linhas.',
                    enderecos={control: head(control, None)['enderecoPNCP'] for control in sorted(named)}, cobertura=coverage)
