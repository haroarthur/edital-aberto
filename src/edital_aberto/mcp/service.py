"""Answers about tenders, read straight from the published DuckLake database."""
import json
from datetime import date, datetime, timedelta
from threading import Timer
from zoneinfo import ZoneInfo

import duckdb

from edital_aberto.model import FIELDS, KINDS, OPEN_KINDS, REGISTRY_KINDS, named, views
from edital_aberto.pncp.identifiers import CONTROL_PATTERNS, UFS, control_parts
from edital_aberto.tables.archive import attach_lake, catalog_info, load_extensions, month_ranges_sql, parse_source

BRASILIA = ZoneInfo('America/Sao_Paulo')
DERIVED = ('price', 'contract_item_deduced')
ENTITIES = (*KINDS, *DERIVED)
DETAIL_COLUMNS = {
    'purchase': ('deducoes',), 'item': ('urlImagem',), 'price_record': ('detalhe',),
    'contract': ('tipoContrato_descricao', 'tipoContrato_statusAtivo'),
}
SETTINGS = dict(TimeZone=BRASILIA.key, threads=8, memory_limit='1GB', temp_directory='', preserve_insertion_order=False,
                python_enable_replacements=False, autoload_known_extensions=False, autoinstall_known_extensions=False,
                allow_community_extensions=False, enable_http_metadata_cache=True)
ANSWER = 40_000  # characters, about 10,000 tokens: assistants cut or refuse longer tool answers
CHANGES_STATE_DAYS = 200  # state-days per list_changes call: up to 200 days for one state, 7 days for the whole country
PERIOD_DAYS = 120  # measured on 365-day national archive at 0.1 s/req and 1 GB limit (specs/mcp.md)
SECONDS = 20

# The words must be in the title, or in one same item with the title completing them, and that item is the one
# the benefit is asked of. A value up to 1 real is a placeholder, so it neither passes nor fails a value filter.
# Filter columns are injected only when the caller passes that filter, so DuckDB skips unused Parquet columns over HTTP.
SEARCH = r"""CREATE OR REPLACE TEMP TABLE found AS
WITH tender AS (
    SELECT purchase, strip_accents(lower(objetoCompra)) AS text, <words in text> AS words,
           <value_expr> AS value, dataEncerramentoProposta AS deadline
    FROM purchase
    WHERE <tender_where>
), judged AS (
    SELECT i.purchase, i.entity::INTEGER AS number,
           strip_accents(lower(i.descricao)) AS text, <words in text> AS words,
           coalesce(i.orcamentoSigiloso, false) AS secret,
           <benefit_expr> AS benefited
    FROM item i SEMI JOIN tender t USING (purchase)
), matched AS (
    SELECT i.purchase, bool_or(i.benefited) AS benefited, bool_or(i.secret) AS secret,
           list(i.number ORDER BY i.number) FILTER (i.benefited
           AND list_bool_or(i.words) AND list_bool_and(list_transform(list_zip(i.words, t.words), lambda pair: pair[1] OR pair[2]))) AS items
    FROM judged i JOIN tender t USING (purchase) GROUP BY i.purchase
)
SELECT t.purchase, t.deadline, m.secret, m.items,
       list_bool_and(t.words) AND <titled_benefit> AS titled,
       <valued_expr> AS valued
FROM tender t LEFT JOIN matched m USING (purchase) WHERE titled OR m.items IS NOT NULL"""

GONE = dict(history='excluída do PNCP, segundo o histórico do próprio PNCP', address='o endereço no PNCP deixou de responder')
INDEXED = {'dataEncerramentoProposta', 'situacaoCompraId'}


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


def completed(record, detail):
    """The record with what only its own address said filling what the list left blank."""
    merged = dict(record)
    for name, value in detail.items():
        if isinstance(value, dict) and isinstance(merged.get(name), dict):
            merged[name] = completed(merged[name], value)
        elif merged.get(name) is None:
            merged[name] = value
    return merged


class Reader:
    def __init__(self, source, states, now=lambda: datetime.now(BRASILIA), *, allow_http=False):
        chosen = {state.strip().upper() for state in states.split(',')}
        self.states = sorted(UFS if chosen == {'BR'} else chosen)
        if not UFS.issuperset(self.states):
            raise ValueError('informe siglas de estados, ou BR para o país inteiro')
        self.remote, self.source = parse_source(source, allow_http=allow_http)
        self.now, self.allow_http = now, allow_http
        self.db = None
        self.catalog = None

    def _connect(self):
        """Open a fresh read-only DuckDB connection attached to the DuckLake catalog, then lock external access."""
        db = duckdb.connect()
        load_extensions(db, remote=self.remote)
        if self.remote:
            db.execute("CALL enable_logging('HTTP', storage='memory')")
        allowed = [self.source.rstrip('/') + '/']
        for name, value in (SETTINGS | dict(allowed_directories=allowed)).items():
            db.execute(f'SET {name} = ?', [value])
        attach_lake(db, self.source, alias='lake', read_only=True, allow_http=self.allow_http)
        # The order matters: attach first, then close all other disk/network access and lock configuration.
        db.execute('SET enable_external_access = false')
        db.execute('SET lock_configuration = true')
        return db

    def _downloaded_bytes(self):
        if not self.remote or self.db is None:
            return 0
        row = self.db.execute("""SELECT coalesce(sum(try_cast(response.headers['Content-Length'] AS BIGINT))
            FILTER (request.type = 'GET'), 0) FROM duckdb_logs_parsed('HTTP')""").fetchone()
        return int(row[0]) if row else 0

    def ask(self, tool, arguments):
        """Answer from the edition published now."""
        if tool == 'fields':
            return self.fields(**arguments)
        for last_try in (False, True):
            db = None
            try:
                db = self._connect()
                self.db = db
                self.catalog = catalog_info(db, 'lake')
                if not self.catalog:
                    raise FileNotFoundError('edital.ducklake sem metadados')
                db.execute('SET VARIABLE now = ?', [self.now().astimezone(BRASILIA).replace(tzinfo=None)])
                answer = getattr(self, tool)(**arguments)
                if 'cobertura' in answer:
                    answer['cobertura']['baixado_bytes'] = self._downloaded_bytes()
                return answer
            except (FileNotFoundError, duckdb.IOException, duckdb.HTTPException) as error:
                if last_try:
                    raise ValueError(f'não foi possível ler do acervo: {error}') from error
            finally:
                if db is not None:
                    db.close()
                self.db = None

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

    def _create_scoped_views(self):
        """Bind each entity view to scoped_keys and the exact deadline date span covering scoped_keys."""
        bounds = self.db.execute(
            "SELECT min(deadline::DATE)::VARCHAR, max(deadline::DATE)::VARCHAR FROM scoped_keys WHERE deadline IS NOT NULL"
        ).fetchone()
        days = [r[0] for r in self.db.execute('SELECT DISTINCT unnest(days)::VARCHAR FROM scoped_keys WHERE days IS NOT NULL ORDER BY 1').fetchall()]
        if not bounds or not bounds[0]:
            for kind in OPEN_KINDS:
                self.db.execute(f'CREATE OR REPLACE TEMP VIEW {kind} AS SELECT * EXCLUDE (part_date) FROM lake.{kind} WHERE false')
            return days
        part_filter = f"part_date >= DATE '{bounds[0]}' AND part_date <= DATE '{bounds[1]}'"
        for kind in OPEN_KINDS:
            self.db.execute(f"""CREATE OR REPLACE TEMP VIEW {kind} AS
                SELECT * EXCLUDE (part_date) FROM lake.{kind}
                WHERE ({part_filter}) AND purchase IN (SELECT purchase FROM scoped_keys)""")
        return days

    def show(self, states, since, until):
        """Expose the scoped entity views and compute coverage counts directly from lake.records without rescanning entity tables."""
        if since is None and until is None:
            facts = self.load_open(states)
        elif since is None:
            raise ValueError('informe since, o primeiro dia do período')
        else:
            facts = self.load_period(states, date.fromisoformat(since),
                                     date.fromisoformat(until) if until else self.now().astimezone(BRASILIA).date())
        self.db.execute(views())
        total, oldest, unread, unawarded, failed = self.db.execute("""SELECT count(*), min(seen_at)::VARCHAR,
            count(*) FILTER (NOT coalesce(has_item, false)),
            count(*) FILTER (NOT coalesce(has_result, false)),
            count(*) FILTER (coalesce(has_gap, false))
            FROM scoped_keys""").fetchone()
        if since is not None:
            facts |= dict(sem_resultado_publicado=unawarded, com_lacunas=failed)
        return self.coverage(states, **facts, licitacoes=total, sem_itens_lidos=unread, verificacao_mais_antiga=oldest)

    def load_open(self, states):
        """The tenders open at this moment."""
        self.db.execute("""CREATE OR REPLACE TEMP TABLE scoped_keys AS
            SELECT control AS purchase, days, deadline, seen_at, has_item, has_result, has_gap FROM lake.records
            WHERE purchase IS NULL AND uf IN (SELECT unnest($1))
              AND status = 1 AND deadline > getvariable('now')
              AND gone_by IS DISTINCT FROM 'history' AND gone_by IS DISTINCT FROM 'address'""", [states])
        self._create_scoped_views()
        return dict(escopo='licitações que ainda recebem ou vão receber propostas')

    def load_period(self, states, since, until):
        """The tenders whose proposals end from since to until, open or closed."""
        if until < since:
            raise ValueError('until é anterior a since')
        span = (until - since).days + 1
        if span > PERIOD_DAYS:
            earliest = until - timedelta(days=PERIOD_DAYS - 1)
            raise ValueError(f'o período pede {span} dias, e uma pergunta lê até {PERIOD_DAYS} dias: '
                             f'use since a partir de {earliest} ou divida o período')
        self.db.execute("""CREATE OR REPLACE TEMP TABLE scoped_keys AS
            SELECT control AS purchase, days, deadline, seen_at, has_item, has_result, has_gap FROM lake.records
            WHERE purchase IS NULL AND uf IN (SELECT unnest($1))
              AND deadline::DATE BETWEEN $2 AND $3
              AND gone_by IS DISTINCT FROM 'history' AND gone_by IS DISTINCT FROM 'address'""", [states, since, until])
        days = self._create_scoped_views()
        fora = []
        if str(since) < self.catalog['first_day']:
            fora.append(f"contratações encerradas antes de {self.catalog['first_day']}, o primeiro dia do acervo")
        return dict(escopo='licitações com fim das propostas no período, abertas ou encerradas',
                    periodo_do_fim_das_propostas=dict(de=str(since), ate=str(until)),
                    dias_lidos=dict(total=len(days), primeiro=days[0] if days else None, ultimo=days[-1] if days else None),
                    fora=fora)

    def search(self, words, uf=None, municipio=None, cnpj=None, modalidade=None, prazo_ate=None, valor_minimo=None,
               valor_maximo=None, beneficio=None, since=None, until=None, limit=20, offset=0):
        [needles] = self.db.execute(r"SELECT list_distinct(regexp_extract_all(strip_accents(lower(?)), '[a-z0-9]+'))", [words]).fetchone()
        if not needles:
            raise ValueError('informe ao menos uma palavra')
        coverage = self.show(self.chosen(uf), since, until)
        words_in_text = '[' + ', '.join(rf"coalesce(regexp_matches(text, '\b{word}\b'), false)" for word in needles) + ']'
        clauses, params = ['true'], {}
        if municipio is not None:
            clauses.append('strip_accents(lower(unidadeOrgao_municipioNome)) = strip_accents(lower($municipio))')
            params['municipio'] = municipio
        if cnpj is not None:
            clauses.append(r"orgaoEntidade_cnpj = upper(regexp_replace($cnpj, '\W', '', 'g'))")
            params['cnpj'] = cnpj
        if modalidade is not None:
            clauses.append('modalidadeId = $modalidade')
            params['modalidade'] = modalidade
        if prazo_ate is not None:
            clauses.append('dataEncerramentoProposta::DATE <= $prazo_ate::DATE')
            params['prazo_ate'] = prazo_ate
        if beneficio is not None:
            benefit_expr = 'coalesce(i.tipoBeneficio = $beneficio, false)'
            titled_benefit = 'coalesce(m.benefited, false)'
            params['beneficio'] = beneficio
        else:
            benefit_expr, titled_benefit = 'true', 'true'
        if valor_minimo is not None or valor_maximo is not None:
            value_expr = 'valorTotalEstimado'
            valued_expr = "CASE WHEN t.value > 1 THEN t.value >= coalesce($valor_minimo, 0) AND t.value <= coalesce($valor_maximo, 'infinity'::DOUBLE) END"
            params |= dict(valor_minimo=valor_minimo, valor_maximo=valor_maximo)
        else:
            value_expr, valued_expr = 'NULL::DOUBLE', 'true'
        query_sql = (SEARCH
                     .replace('<words in text>', words_in_text)
                     .replace('<tender_where>', ' AND '.join(clauses))
                     .replace('<value_expr>', value_expr)
                     .replace('<benefit_expr>', benefit_expr)
                     .replace('<titled_benefit>', titled_benefit)
                     .replace('<valued_expr>', valued_expr))
        self.db.execute(query_sql, params)
        total, unpriced = self.db.execute('SELECT count(*) FILTER (valued), count(*) FILTER (valued IS NULL) FROM found').fetchone()
        if total == 0:
            return dict(resultados=[], total=0, proximo_offset=None, cobertura=coverage,
                        **(dict(fora_por_nao_ter_valor=unpriced) if unpriced else {}))
        # Open tenders that close first come first; in a period, the most recent ones.
        order = f"deadline {'ASC' if since is None else 'DESC'}, purchase"
        self.db.execute(f"""CREATE OR REPLACE TEMP TABLE page_keys AS
            SELECT purchase, deadline, secret, titled, items FROM found WHERE valued
            ORDER BY {order} LIMIT ? OFFSET ?""", [limit, offset])
        # Narrow lake scans for the <= 20 shown tenders to only their exact deadline date span.
        shown_bounds = self.db.execute(
            "SELECT min(deadline::DATE)::VARCHAR, max(deadline::DATE)::VARCHAR FROM page_keys WHERE deadline IS NOT NULL"
        ).fetchone()
        if shown_bounds and shown_bounds[0]:
            lo, hi = shown_bounds
            shown_p = f"p.part_date >= DATE '{lo}' AND p.part_date <= DATE '{hi}'"
            shown_i = f"i.part_date >= DATE '{lo}' AND i.part_date <= DATE '{hi}'"
            shown_r = f"r.part_date >= DATE '{lo}' AND r.part_date <= DATE '{hi}'"
            shown_g = f"g.part_date >= DATE '{lo}' AND g.part_date <= DATE '{hi}'"
        else:
            shown_p = shown_i = shown_r = shown_g = 'true'
        self.db.execute(f"""CREATE OR REPLACE TEMP TABLE shown AS
            SELECT p.purchase, p.seen_at, p.url, p.objetoCompra, p.orgaoEntidade_razaoSocial,
                   p.unidadeOrgao_municipioNome, p.unidadeOrgao_ufSigla, p.modalidadeNome, p.situacaoCompraNome,
                   p.dataAberturaProposta, p.dataEncerramentoProposta, p.valorTotalEstimado,
                   k.deadline, k.secret, k.titled, k.items
            FROM page_keys k JOIN lake.purchase p USING (purchase)
            WHERE ({shown_p})""")
        self.db.execute(f"""CREATE OR REPLACE TEMP TABLE shown_items AS
            SELECT i.purchase, i.numeroItem, i.descricao, i.quantidade, i.unidadeMedida,
                   i.valorUnitarioEstimado, i.orcamentoSigiloso, i.tipoBeneficioNome, i.seen_at::VARCHAR AS seen_at
            FROM lake.item i JOIN (SELECT purchase, unnest(items[:5]) AS number FROM shown WHERE items IS NOT NULL) s USING (purchase)
            WHERE ({shown_i}) AND i.entity = s.number::VARCHAR""")
        winners = {}
        has_shown_results = self.db.execute("""SELECT count(*) FROM shown s JOIN scoped_keys k USING (purchase)
            WHERE coalesce(k.has_result, false)""").fetchone()[0]
        if has_shown_results and self.db.execute('SELECT count(*) FROM shown_items').fetchone()[0]:
            for control, number, text in self.db.execute(f"""SELECT r.purchase, r.numeroItem, to_json(struct_pack(
                        tipo := 'vencedor', niFornecedor := r.niFornecedor, nomeRazaoSocialFornecedor := r.nomeRazaoSocialFornecedor,
                        valorUnitario := CASE WHEN r.valorUnitarioHomologado > 0 THEN r.valorUnitarioHomologado END,
                        unidadeMedida := i.unidadeMedida, quantidade := r.quantidadeHomologada,
                        dataPreco := r.dataResultado))::VARCHAR
                    FROM lake.result r JOIN shown_items i ON i.purchase = r.purchase AND i.numeroItem = r.numeroItem
                    WHERE ({shown_r}) AND r.situacaoCompraItemResultadoId IS DISTINCT FROM 2
                    ORDER BY r.purchase, r.numeroItem, r.entity""").fetchall():
                winners.setdefault((control, number), []).append(json.loads(text))
        first_items = {}
        for control, numero, desc, qtd, unit, val_est, sig, ben_nome, seen_at in self.db.execute(
                'SELECT purchase, numeroItem, descricao, quantidade, unidadeMedida, valorUnitarioEstimado, orcamentoSigiloso, tipoBeneficioNome, seen_at FROM shown_items ORDER BY numeroItem').fetchall():
            first_items.setdefault(control, []).append(dict(
                numeroItem=numero, descricao=desc, quantidade=qtd, unidadeMedida=unit,
                valorUnitarioEstimado=val_est, orcamentoSigiloso=sig, tipoBeneficioNome=ben_nome, visto_em=seen_at,
                **({'vencedores': found[:5]} if (found := winners.get((control, numero))) else {})))
        has_shown_gaps = self.db.execute("""SELECT count(*) FROM shown s JOIN scoped_keys k USING (purchase)
            WHERE coalesce(k.has_gap, false)""").fetchone()[0]
        gaps_expr = (f"(SELECT list({{'data': g.data, 'url': g.url, 'seen_at': g.seen_at::VARCHAR}}) "
                     f"FROM lake.gap g WHERE ({shown_g}) AND g.purchase = s.purchase)") if has_shown_gaps else 'NULL'
        rows = self.db.execute(f"""SELECT purchase, seen_at::VARCHAR, url, objetoCompra, orgaoEntidade_razaoSocial,
                unidadeOrgao_municipioNome, unidadeOrgao_ufSigla, modalidadeNome, situacaoCompraNome,
                strftime(dataAberturaProposta, '%Y-%m-%dT%H:%M:%S'), strftime(dataEncerramentoProposta, '%Y-%m-%dT%H:%M:%S'),
                valorTotalEstimado, deadline::VARCHAR, secret, titled, coalesce(len(items), 0), {gaps_expr}
            FROM shown s ORDER BY """ + order).fetchall()
        now = self.now().astimezone(BRASILIA).replace(tzinfo=None)
        hits = [dict(
            **head(control, seen_at),
            **summary(dict(
                objetoCompra=objeto, orgaoEntidade=dict(razaoSocial=orgao),
                unidadeOrgao=dict(municipioNome=municipio, ufSigla=uf_sigla),
                modalidadeNome=modalidade_nome, situacaoCompraNome=situacao_nome,
                dataAberturaProposta=abertura, dataEncerramentoProposta=encerramento,
                valorTotalEstimado=valor_est,
            ), secret),
            origem=url, palavras_no_objeto=titled,
            **({} if since is None else dict(aberta=bool(deadline and datetime.fromisoformat(deadline) > now))),
            itens_com_as_palavras=count, primeiros_itens=first_items.get(control, []),
            lacunas=[dict(json.loads(g['data']), origem=g['url'], visto_em=g['seen_at']) for g in gaps or []])
            for (control, seen_at, url, objeto, orgao, municipio, uf_sigla, modalidade_nome, situacao_nome,
                 abertura, encerramento, valor_est, deadline, secret, titled, count, gaps) in rows]
        hits, following = fit(hits, offset, total)
        return dict(resultados=hits, total=total, proximo_offset=following, cobertura=coverage,
                    **(dict(fora_por_nao_ter_valor=unpriced) if unpriced else {}))

    def get_tender(self, control, tabela=None, offset=0):
        control_parts('compra', control)
        known = self.db.execute("""SELECT uf, list_transform(days, d -> d::VARCHAR), months, event_months,
                greatest(seen_at, history_at, checked_at)::VARCHAR, gone_by, gone::VARCHAR,
                (gone IS NULL OR gone_by = 'list') AND status = 1 AND deadline > getvariable('now')
            FROM lake.records WHERE control = ?""", [control]).fetchone()
        if not known:
            return dict(**head(control, None), encontrada=False, dados=[], aviso='Não está no acervo, que guarda só licitações vistas '
                        'abertas desde o primeiro dia. Isso não prova que não exista no PNCP.', cobertura=self.coverage(UFS))
        uf, days, months, event_months, seen_at, gone_by, gone, is_open = known
        days, months, event_months = days or [], months or [], event_months or []
        part_filter = month_ranges_sql(months, 'part_date', date_type=True) if months else 'true'
        event_filter = month_ranges_sql(event_months, 'seen_at') if event_months else 'false'
        rows = []
        extra_columns = {(kind, col) for kind, col in self.db.execute('''SELECT table_name, column_name
            FROM information_schema.columns WHERE table_catalog = 'lake' AND column_name IN (SELECT unnest(?))''',
            [[col for cols in DETAIL_COLUMNS.values() for col in cols]]).fetchall()}
        for kind in KINDS:
            bound = event_filter if kind == 'event' else part_filter
            extra = ', '.join(f'"{col}"' if (kind, col) in extra_columns else 'NULL' for col in DETAIL_COLUMNS.get(kind, ()))
            for url, at, data, *added in self.db.execute(f"""SELECT url, seen_at::VARCHAR, data {', ' + extra if extra else ''}
                    FROM lake.{kind} WHERE ({bound}) AND purchase = ? ORDER BY url, try_cast(entity AS INTEGER), entity""",
                    [control]).fetchall():
                fields = named(kind, json.loads(data))
                if kind == 'purchase' and added[0] is not None:
                    deductions = json.loads(added[0])
                    fields.update(deductions, deducoes=deductions)
                elif kind == 'item' and added[0] is not None:
                    fields['urlImagem'] = added[0]
                elif kind == 'price_record' and added[0] is not None:
                    fields = completed(fields, json.loads(added[0]))
                elif kind == 'contract' and any(value is not None for value in added):
                    fields['tipoContrato'] = (fields.get('tipoContrato') or {}) | {
                        name: value for name, value in zip(('descricao', 'statusAtivo'), added) if value is not None}
                entry = dict(tabela=kind, campo=fields, origem=url, visto_em=at)
                if kind == 'contract' and fields.get('receita'):
                    entry['governo_recebe'] = True
                rows.append(entry)
        rows += self.derived(control, part_filter)
        if len(days) > 1:
            change_rows = self.db.execute("""SELECT kind, entity, url, seen_at::VARCHAR, data, previous FROM lake.changes
                WHERE day IN (SELECT unnest(?::DATE[])) AND purchase = ?
                ORDER BY day DESC, seen_at DESC, kind, entity""", [days[1:], control]).fetchall()
            rows += [dict(tabela='mudanca', campo=row) for row in (change(*r) for r in change_rows) if row.get('mudou') != {}]
        gaps = [dict(json.loads(data), origem=url, visto_em=at) for url, at, data in self.db.execute(
            f"SELECT url, seen_at::VARCHAR, data FROM lake.gap WHERE ({part_filter}) AND purchase = ? AND data IS NOT NULL ORDER BY url",
            [control]).fetchall()]
        totals = {}
        for row in rows:
            totals[row['tabela']] = totals.get(row['tabela'], 0) + 1
        purchase = next((row['campo'] for row in rows if row['tabela'] == 'purchase'), None)
        secret = any(row['campo'].get('orcamentoSigiloso') for row in rows if row['tabela'] == 'item')
        checked = max((at for at in (seen_at, *(row['visto_em'] for row in rows if row['tabela'] in KINDS and row.get('visto_em'))) if at), default=seen_at)
        rows = [row for row in rows if tabela in (None, row['tabela'])]
        page, following = fit(rows[offset:], offset, len(rows))
        return dict(**head(control, checked), encontrada=True, aberta=is_open, **(summary(purchase, secret) if purchase else {}),
                    **(dict(fora_do_pncp=dict(motivo=GONE[gone_by], desde=gone)) if gone_by in GONE else {}),
                    **(dict(fora_das_listas=dict(motivo='o endereço no PNCP responde, mas as listas deixaram de mostrá-la', desde=gone))
                       if gone_by == 'list' else {}),
                    lacunas=gaps, linhas_por_tabela=totals, dados=page, proximo_offset=following,
                    cobertura=self.coverage([uf], dias_lidos=days))

    def derived(self, control, month_filter='true'):
        """The prices and deduced links of one tender, under the same definitions as the open ones."""
        with self.db.cursor() as one:
            one.execute('SET VARIABLE tender_control = ?', [control])
            for kind in ('item', 'result', 'contract', 'amendment'):
                one.execute(f"CREATE TEMP VIEW {kind} AS SELECT * EXCLUDE (part_date) FROM lake.{kind} WHERE ({month_filter}) AND purchase = getvariable('tender_control')")
            one.execute(views().replace('c.url, c.seen_at', 'c.url, c.seen_at::VARCHAR'))
            return [dict(tabela=name, campo=json.loads(text), origem=url, visto_em=at)
                    for name, order, source in (('price', 'tipo, numeroItem, registro', 'url, seen_at'),
                                                ('contract_item_deduced', 'contrato, numeroItemDeduzido', 'NULL, NULL'))
                    for text, url, at in one.execute(
                        f'SELECT to_json(struct_pack(*COLUMNS(*)))::VARCHAR, {source} FROM {name} ORDER BY {order}').fetchall()]

    def list_changes(self, since, until=None, uf=None, limit=20, offset=0):
        states, days = self.chosen(uf), self.catalog['days']
        start, end = max(date.fromisoformat(since), date.fromisoformat(days[0])), date.fromisoformat(until or days[-1])
        end = min(end, date.fromisoformat(days[-1]))
        asked = [str(start + timedelta(n)) for n in range((end - start).days + 1)]
        published = [day for day in asked if day in days]
        if len(published) * len(states) > CHANGES_STATE_DAYS:
            raise ValueError(f'peça até {max(1, CHANGES_STATE_DAYS // len(states))} dias por vez, com since e until, ou menos estados em uf')
        coverage = self.coverage(states, desde=str(start), ate=str(end), dias_sem_dados=[day for day in asked if day not in published])
        if not published:
            return dict(resultados=[], total=0, proximo_offset=None, cobertura=coverage)
        # Rank from narrow columns without materializing full data/previous JSON; fetch JSON only for the shown page.
        self.db.execute("""CREATE OR REPLACE TEMP TABLE ranked AS
            SELECT day::VARCHAR AS day, purchase, max(seen_at)::VARCHAR AS seen_at, histogram(kind) AS totals,
                   bool_or(kind = 'purchase' AND previous IS NULL AND data IS NOT NULL) AS new,
                   CASE WHEN bool_or(kind = 'event' AND (data->>'tipoLogManutencao') = '2' OR kind = 'purchase' AND previous IS NOT NULL
                            AND ((data->>'situacaoCompraId') IS DISTINCT FROM (previous->>'situacaoCompraId')
                              OR (data->>'dataEncerramentoProposta') IS DISTINCT FROM (previous->>'dataEncerramentoProposta'))) THEN 0
                        WHEN new THEN 2 ELSE 1 END AS rank
            FROM lake.changes
            WHERE day >= $1 AND day <= $2 AND uf IN (SELECT unnest($3))
            GROUP BY day, purchase""", [start, end, states])
        total = self.db.execute('SELECT count(*) FROM ranked').fetchone()[0]
        entries = {(day, control): dict(**head(control, seen_at), dia=day, mudancas_por_tabela=totals, primeiras_mudancas=[])
                   for day, control, seen_at, totals in self.db.execute("""SELECT day, purchase, seen_at, totals FROM ranked
                       ORDER BY rank, day DESC, purchase LIMIT ? OFFSET ?""", [limit, offset]).fetchall()}
        if entries:
            for day, control, *row in self.db.execute("""SELECT r.day::VARCHAR, r.purchase, r.kind, r.entity, r.url, r.seen_at::VARCHAR, r.data, r.previous
                    FROM lake.changes r JOIN ranked k ON k.day = r.day::VARCHAR AND k.purchase = r.purchase
                    WHERE r.day >= $1 AND r.day <= $2 AND r.uf IN (SELECT unnest($3))
                      AND r.purchase IN (SELECT unnest($4)) AND (r.kind = 'purchase' OR NOT k.new)
                    QUALIFY row_number() OVER (PARTITION BY r.day, r.purchase ORDER BY r.kind <> 'purchase', r.kind <> 'event', r.kind, r.entity) <= 10
                    ORDER BY r.kind <> 'purchase', r.kind <> 'event', r.kind, r.entity""",
                    [start, end, states, [control for _, control in entries]]).fetchall():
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
        available = {name for name, in self.db.execute("SELECT table_name FROM information_schema.tables WHERE table_catalog = 'lake'").fetchall()}
        for kind in REGISTRY_KINDS:
            if kind in available:
                self.db.execute(f'CREATE TEMP VIEW {kind} AS SELECT * FROM lake.{kind}')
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
