"""Answers about tenders, read straight from the published tables."""
import json
from collections import Counter
from datetime import date, datetime, timedelta
from threading import Timer
from zoneinfo import ZoneInfo

import duckdb

from edital_aberto.model import DAY_KINDS, FIELDS, KINDS, OPEN_KINDS, named, shaped, views
from edital_aberto.pncp.identifiers import CONTROL_PATTERNS, UFS, control_parts
from edital_aberto.tables.archive import CURRENT_ROWS, PARTS, Archive, index_file, open_file, read_files, table_file

BRASILIA = ZoneInfo('America/Sao_Paulo')
DERIVED = ('price', 'contract_item_deduced')
ENTITIES = (*KINDS, *DERIVED)
SETTINGS = dict(TimeZone=BRASILIA.key, threads=4, memory_limit='1GB', temp_directory='', preserve_insertion_order=False,
                python_enable_replacements=False, autoload_known_extensions=False, autoinstall_known_extensions=False,
                allow_community_extensions=False)
ANSWER = 40_000  # characters, about 10,000 tokens: assistants cut or refuse longer tool answers
FILES = 200  # one per state and day: a week of the whole country, about 150 MB, or six months of one state
PERIOD = 1300  # state-days a question about a period may read: the whole country for 48 days
DAYS = 120  # days of one state it may read
SHARE = 30  # days of one state whose readings are compared at once
KEY = 'hash(purchase, entity, url, seen_at)'
ROW = 'kind VARCHAR, purchase VARCHAR, entity VARCHAR, url VARCHAR, seen_at TIMESTAMPTZ, data VARCHAR'
SECONDS = 20

# The words must be in the title, or in one same item with the title completing them, and that item is the one
# the benefit is asked of. A value up to 1 real is a placeholder, so it neither passes nor fails a value filter.
# Only numbers are kept until the page is known: a common word is in most items, and their content would not fit in memory.
SEARCH = r"""CREATE OR REPLACE TEMP TABLE found AS
WITH tender AS (
    SELECT purchase, strip_accents(lower(data->>'objetoCompra')) AS text, <words in text> AS words,
           (data->>'valorTotalEstimado')::DOUBLE AS value
    FROM purchase
    WHERE ($municipio IS NULL OR strip_accents(lower(data->>'$.unidadeOrgao.municipioNome')) = strip_accents(lower($municipio)))
      AND ($cnpj IS NULL OR (data->>'$.orgaoEntidade.cnpj') = upper(regexp_replace($cnpj, '\W', '', 'g')))
      AND ($modalidade IS NULL OR (data->>'modalidadeId')::INTEGER = $modalidade)
      AND ($prazo_ate IS NULL OR (data->>'dataEncerramentoProposta')::DATE <= $prazo_ate::DATE)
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


def fit(rows, offset, total):
    """The rows that fit in one answer, and where the next one starts."""
    size = kept = 0
    for row in rows:
        size += len(json.dumps(row, ensure_ascii=False))
        if kept and size > ANSWER:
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
    new, old = (named(kind, json.loads(text)) if text else None for text in (data, previous))
    shown = summary(new) if new and kind == 'purchase' else new
    said = (dict(retirado=old) if new is None else dict(novo=shown) if old is None else
            dict(mudou={k: dict(antes=old[k], depois=v) for k, v in new.items() if k in old and old[k] != v}))
    if new and old is not None and old.keys() <= INDEXED:
        said |= dict(agora=shown, aviso='O acervo já tinha este registro, de uma contratação encerrada, e o dia não guarda o valor '
                                        'anterior dos outros campos: get_tender compara os dias.')
    return dict(tabela=kind, registro=entity, **said, origem=url, visto_em=seen_at)


class Reader:
    def __init__(self, source, states, now=lambda: datetime.now(BRASILIA), cache=None):
        chosen = {state.strip().upper() for state in states.split(',')}
        self.states = sorted(UFS if chosen == {'BR'} else chosen)
        if not UFS.issuperset(self.states):
            raise ValueError('informe siglas de estados, ou BR para o país inteiro')
        self.archive, self.now = Archive(source, cache), now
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
        self.archive.downloaded = 0
        for last_try in (False, True):
            try:
                self.catalog = self.archive.catalog()
                self.db.execute('SET VARIABLE now = ?', [self.now().astimezone(BRASILIA).replace(tzinfo=None)])
                answer = getattr(self, tool)(**arguments)
                if 'cobertura' in answer:
                    answer['cobertura']['baixado_bytes'] = self.archive.downloaded
                return answer
            except (FileNotFoundError, duckdb.IOException) as error:
                if last_try:
                    raise ValueError(f'não foi possível ler do acervo: {error}') from error

    def chosen(self, uf):
        if uf is None:
            return self.states
        states = sorted({state.strip().upper() for state in uf.split(',')})
        if not set(self.states).issuperset(states):
            raise ValueError(f"escolha estados desta instalação: {', '.join(self.states)}")
        return states

    def coverage(self, states, **facts):
        """What an answer stands on. PNCP list pages that never answered may hide a tender of any state."""
        late = self.now().astimezone(BRASILIA).date() - date.fromisoformat(self.catalog['last_day'])
        gaps, short = self.catalog['gaps'], self.catalog['differences']
        return dict(estados='BR' if len(states) == len(UFS) else states, primeiro_dia=self.catalog['first_day'], ultimo_dia=self.catalog['last_day'],
                    dias_de_atraso=max(late.days - 1, 0), **facts, listas_sem_resposta=dict(total=len(gaps), primeiras=gaps[:3]),
                    listas_incompletas=None if short is None else dict(total=len(short), primeiras=[
                        dict(lista=one['list'], informados=one['total'], lidos=one['distinct']) for one in short[:3]]))

    def show(self, states, since, until):
        """Name the rows a question is about, in one table of tenders and one view for each other kind: without a
        period the open tenders, with one every tender whose proposals end in it. Say what that stands on."""
        self.db.execute('DROP TABLE IF EXISTS current')
        if since is None and until is None:
            facts = self.load_open(states)
        elif since is None:
            raise ValueError('informe since, o primeiro dia do período')
        else:
            facts = self.load_period(states, date.fromisoformat(since),
                                     date.fromisoformat(until) if until else self.now().astimezone(BRASILIA).date())
        self.db.execute(views())
        total, oldest, unread, unawarded, failed = self.db.execute("""SELECT count(*), min(seen_at)::VARCHAR,
            count(*) FILTER (purchase NOT IN (SELECT purchase FROM item)),
            count(*) FILTER (purchase NOT IN (SELECT purchase FROM result)),
            (SELECT count(DISTINCT purchase) FROM gap WHERE data IS NOT NULL) FROM purchase""").fetchone()
        if since is not None:
            facts |= dict(sem_resultado_publicado=unawarded, com_lacunas=failed)
        return self.coverage(states, **facts, licitacoes=total, sem_itens_lidos=unread, verificacao_mais_antiga=oldest)

    def load_open(self, states):
        """The tenders open at this moment: the tenders in a table, the other kinds left in the files."""
        rows = {kind: read_files(self.archive.files(open_file(self.catalog['last_day'], kind, uf) for uf in states))
                for kind in OPEN_KINDS}
        self.db.execute(f"""CREATE OR REPLACE TABLE purchase AS SELECT * EXCLUDE (kind, filename) FROM {rows.pop('purchase')}
            WHERE (data->>'dataEncerramentoProposta')::TIMESTAMP > getvariable('now')""")
        for kind, found in rows.items():
            self.db.execute(f"""CREATE OR REPLACE VIEW {kind} AS SELECT * EXCLUDE (kind, filename)
                FROM {found} WHERE purchase IN (SELECT purchase FROM purchase)""")
        return dict(escopo='licitações que ainda recebem ou vão receber propostas')

    def load_period(self, states, since, until):
        """The tenders whose proposals end from since to until, open or closed, from the days that changed them.

        Their results and contracts come after the deadline, so those days run up to the last one published. The index
        of a month names the tenders touched in it, so from the month of since on it names every tender of the period
        that anything happened to since then. A later since still reads the last month, where the open ones are."""
        if until < since:
            raise ValueError('until é anterior a since')
        most = min(DAYS, PERIOD // len(states))
        later = [day for day in self.catalog['days'] if day >= str(since)]
        if len(later) > most:
            raise ValueError(f'o período pede mais dados do que uma pergunta lê: com {len(states)} estado(s), since não pode ser '
                             f'anterior a {later[-most]}; use um período mais recente ou menos estados em uf')
        cut = min(str(since), self.catalog['last_day'])[:7]
        months = [folder for folder in self.catalog['index'] if folder[6:13] >= cut]
        parts = self.archive.files(index_file(folder, part) for folder in months for part in PARTS)
        self.db.execute('CREATE OR REPLACE TEMP TABLE period (purchase VARCHAR, uf VARCHAR, days DATE[])')
        if parts:
            self.db.execute(f"""INSERT INTO period SELECT control, last.uf, last.days FROM (
                    SELECT control, arg_max(struct_pack(uf, days, deadline, gone_by), filename) AS last
                    FROM {read_files(parts)} WHERE purchase IS NULL AND uf IN (SELECT unnest($1)) GROUP BY control)
                WHERE last.deadline::DATE BETWEEN $2 AND $3 AND last.gone_by IS DISTINCT FROM 'history'
                  AND last.gone_by IS DISTINCT FROM 'address'""", [states, since, until])
        read = self.db.execute('SELECT DISTINCT unnest(days)::VARCHAR AS day, uf FROM period ORDER BY ALL').fetchall()
        longest = max(Counter(uf for _, uf in read).values(), default=0)
        if len(read) > PERIOD or longest > DAYS:
            raise ValueError(f'o período pede {len(read)} dias de estados, até {longest} de um só, e uma pergunta lê até {PERIOD} e {DAYS}: '
                             'as contratações dele mudaram também em dias anteriores; use um período mais curto ou menos estados em uf')
        # A period holds more rows than the program's memory. Only what says which reading of a row is current is held,
        # and the rows themselves stay in the files. Histories are left out, as in the open files, with their gaps.
        paths = {(kind, state): self.archive.files(table_file(day, kind, uf) for day, uf in read if uf == state)
                 for kind in OPEN_KINDS for state in sorted({uf for _, uf in read})}
        files = {kind: read_files([path for (of, _), found in paths.items() if of == kind for path in found], by_name=True)
                 if read else None for kind in OPEN_KINDS}
        # A row is told by one number: the keys of a period weigh on every join over these tables.
        self.db.execute('CREATE TABLE current (kind VARCHAR, key UBIGINT)')
        narrow = "SELECT kind, purchase, entity, url, seen_at, if(data IS NULL, NULL, '') AS data FROM"
        asked = 'purchase IN (SELECT purchase FROM period)'
        # The newest reading is found for one kind of one state at a time, and in shares of its tenders when the state has
        # many days: all of them together would not fit. A gap is read beside the rows of its own address.
        for (kind, state), found in paths.items():
            shares = 1 + len(found) // SHARE
            for share in range(shares if kind != 'gap' else 0):
                wanted = f'{asked} AND hash(purchase) % {shares} = {share}'
                self.db.execute(f"""CREATE OR REPLACE TABLE period_rows AS
                    {narrow} {read_files(found, by_name=True)} WHERE {wanted}
                    UNION ALL {narrow} {read_files(paths['gap', state], by_name=True)}
                    WHERE {wanted} AND (data IS NULL OR (data->>'tabela') = '{kind}')""")
                self.db.execute(f"INSERT INTO current SELECT kind, {KEY} FROM current_rows('period_rows')")
        self.db.execute('DROP TABLE IF EXISTS period_rows')
        self.db.execute(f'CREATE OR REPLACE TEMP TABLE nothing ({ROW})')
        for kind, found in files.items():
            rows = (f"""SELECT * EXCLUDE (kind, filename, previous, changed) FROM {found}
                        WHERE {KEY} IN (SELECT key FROM current WHERE kind = '{kind}')""" if found
                    else f"SELECT * EXCLUDE (kind) FROM ({shaped(kind, 'nothing')})")
            self.db.execute(f"CREATE OR REPLACE {'TABLE' if kind == 'purchase' else 'VIEW'} {kind} AS {rows}")
        days = [day for day, _ in read]
        return dict(escopo='licitações com fim das propostas no período, abertas ou encerradas',
                    periodo_do_fim_das_propostas=dict(de=str(since), ate=str(until)),
                    dias_lidos=dict(total=len(set(days)), primeiro=days[0] if days else None, ultimo=days[-1] if days else None),
                    fora=[f'contratações em que nada mudou desde antes de {cut}-01 não entram, mesmo abertas: o acervo não viu resultado '
                          'delas, e as abertas aparecem na pergunta sem período',
                          *([f"contratações encerradas antes de {self.catalog['first_day']}, o primeiro dia do acervo"]
                            if str(since) < self.catalog['first_day'] else [])])

    def search(self, words, uf=None, municipio=None, cnpj=None, modalidade=None, prazo_ate=None, valor_minimo=None,
               valor_maximo=None, beneficio=None, since=None, until=None, limit=20, offset=0):
        [needles] = self.db.execute(r"SELECT list_distinct(regexp_extract_all(strip_accents(lower(?)), '[a-z0-9]+'))", [words]).fetchone()
        if not needles:
            raise ValueError('informe ao menos uma palavra')
        coverage = self.show(self.chosen(uf), since, until)
        words_in_text = '[' + ', '.join(rf"coalesce(regexp_matches(text, '\b{word}\b'), false)" for word in needles) + ']'
        self.db.execute(SEARCH.replace('<words in text>', words_in_text), dict(
            municipio=municipio, cnpj=cnpj, modalidade=modalidade, prazo_ate=prazo_ate, beneficio=beneficio,
            valor_minimo=valor_minimo, valor_maximo=valor_maximo))
        total, unpriced = self.db.execute('SELECT count(*) FILTER (valued), count(*) FILTER (valued IS NULL) FROM found').fetchone()
        # Open tenders that close first come first; in a period, the most recent ones.
        order = f"data->>'dataEncerramentoProposta' {'ASC' if since is None else 'DESC'}, purchase"
        self.db.execute(f"""CREATE OR REPLACE TEMP TABLE shown AS
            SELECT p.*, secret, titled, items FROM found JOIN purchase p USING (purchase) WHERE valued
            ORDER BY {order} LIMIT ? OFFSET ?""", [limit, offset])
        winners = {}
        for control, number, text in self.db.execute("""SELECT purchase, numeroItem, to_json(struct_pack(
                    tipo, niFornecedor := p.niFornecedor, nomeRazaoSocialFornecedor, valorUnitario, unidadeMedida, quantidade, dataPreco))::VARCHAR
                FROM price p JOIN (SELECT purchase, entity AS registro, nomeRazaoSocialFornecedor FROM result) USING (purchase, registro)
                WHERE tipo = 'vencedor' AND purchase IN (SELECT purchase FROM shown) ORDER BY purchase, numeroItem, registro""").fetchall():
            winners.setdefault((control, number), []).append(json.loads(text))
        first_items = {}
        for control, data, seen_at in self.db.execute("""SELECT purchase, data, i.seen_at::VARCHAR
                FROM item i JOIN (SELECT purchase, unnest(items[:5]) AS number FROM shown) USING (purchase)
                WHERE entity = number::VARCHAR ORDER BY number""").fetchall():
            record = json.loads(data)
            first_items.setdefault(control, []).append(dict(
                {k: record.get(k) for k in ('numeroItem', 'descricao', 'quantidade', 'unidadeMedida', 'valorUnitarioEstimado',
                                            'orcamentoSigiloso', 'tipoBeneficioNome')}, visto_em=seen_at,
                **({'vencedores': found[:5]} if (found := winners.get((control, record.get('numeroItem')))) else {})))
        rows = self.db.execute("""SELECT purchase, seen_at::VARCHAR, data, url, secret, titled, coalesce(len(items), 0),
                (SELECT list({'data': g.data, 'url': g.url, 'seen_at': g.seen_at::VARCHAR}) FROM gap g WHERE g.purchase = s.purchase)
            FROM shown s ORDER BY """ + order).fetchall()
        now = self.now().astimezone(BRASILIA).replace(tzinfo=None)
        hits = [dict(**head(control, seen_at), **summary(json.loads(data), secret), origem=url, palavras_no_objeto=titled,
                     **({} if since is None else dict(aberta=datetime.fromisoformat(json.loads(data)['dataEncerramentoProposta']) > now)),
                     itens_com_as_palavras=count, primeiros_itens=first_items.get(control, []),
                     lacunas=[dict(json.loads(g['data']), origem=g['url'], visto_em=g['seen_at']) for g in gaps or []])
                for control, seen_at, data, url, secret, titled, count, gaps in rows]
        hits, following = fit(hits, offset, total)
        return dict(resultados=hits, total=total, proximo_offset=following, cobertura=coverage,
                    **(dict(fora_por_nao_ter_valor=unpriced) if unpriced else {}))

    def rows(self, days, states):
        """SQL that reads the rows of these days and states."""
        paths = self.archive.files(table_file(day, kind, state) for day in days for kind in DAY_KINDS for state in states)
        return rf"""(SELECT kind, purchase, entity, url, seen_at, data, previous, changed,
            regexp_extract(filename, '([0-9-]{{10}})[/\\][a-z_]+[/\\][A-Z]{{2}}\.parquet$', 1) AS day
            FROM {read_files(paths, by_name=True)})"""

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
        rows = [dict(tabela=kind, campo=named(kind, json.loads(data)), origem=url, visto_em=at)
                for wanted in KINDS for kind, _, url, at, data in current if kind == wanted]
        for row in rows:
            if row['tabela'] == 'contract' and row['campo'].get('receita'):
                row['governo_recebe'] = True
        rows += self.derived()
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

    def derived(self):
        """The prices and deduced links of the one tender in table seen, under the same definitions as the open ones."""
        self.db.execute("""CREATE OR REPLACE TABLE tender_rows AS
            SELECT kind, purchase, entity, url, seen_at::VARCHAR AS seen_at, data FROM current_rows('seen')""")
        with self.db.cursor() as one:
            for kind in ('item', 'result', 'contract', 'amendment'):
                one.execute(f'CREATE TEMP VIEW {kind} AS ' + shaped(kind, f"(FROM tender_rows WHERE kind = '{kind}')"))
            one.execute(views().replace('c.url, c.seen_at', 'c.url, c.seen_at::VARCHAR'))
            found = [dict(tabela=name, campo=json.loads(text), origem=url, visto_em=at)
                     for name, order, source in (('price', 'tipo, numeroItem, registro', 'url, seen_at'),
                                                 ('contract_item_deduced', 'contrato, numeroItemDeduzido', 'NULL, NULL'))
                     for text, url, at in one.execute(
                         f'SELECT to_json(struct_pack(*COLUMNS(*)))::VARCHAR, {source} FROM {name} ORDER BY {order}').fetchall()]
        return found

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

    def fields(self, entity, limit=100, offset=0):
        found = [{k: row[k] for k in ('column', 'field', 'type', 'meaning', 'source')} for row in FIELDS if row['entity'] == entity]
        page, following = fit(found[offset:offset + limit], offset, len(found))
        return dict(resultados=page, total=len(found), proximo_offset=following)

    def query(self, sql, uf=None, since=None, until=None):
        coverage = self.show(self.chosen(uf), since, until)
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
