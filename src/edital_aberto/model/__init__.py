"""The model of the archive: fields.csv names each entity's fields, and their typed columns come from it alone."""
import csv
from importlib.resources import files

FIELDS = list(csv.DictReader(files(__package__).joinpath('fields.csv').read_text(encoding='utf-8').splitlines()))
ADDED_KINDS = ('invoice', 'price_record_party')
KINDS = ('purchase', 'item', 'result', 'document', 'contract', 'price_record', 'amendment', 'commitment', *ADDED_KINDS, 'event')
ROW_TYPES = 'kind VARCHAR, purchase VARCHAR, entity VARCHAR, url VARCHAR, seen_at TIMESTAMPTZ, part_date DATE, data VARCHAR'
# Current-state entity tables merged by key (events are append-only in their own table).
DAY_KINDS = (*KINDS, 'gap')
OPEN_KINDS = (*KINDS[:-1], 'gap')
# PNCP's daily list of atas names some fields differently from an ata's own address.
ATA_NAMES = [(name, row['column'].split('_')) for row in FIELDS if row['entity'] == 'price_record' and row['column']
             for name in row['field'].split(' | ') if '.' not in name and name != row['column']]


def named(kind, record):
    """A record under the one set of names of its entity. The stored rows keep PNCP's own."""
    if kind != 'price_record' or record is None:
        return record
    record = dict(record)
    for name, path in ATA_NAMES:
        if name in record:
            value = record.pop(name)
            if len(path) == 1:
                record[path[0]] = value
            elif value is not None:
                record[path[0]] = (record.get(path[0]) or {}) | {path[1]: value}
    return record


def shaped(kind, source, extra=''):
    """SQL for the rows of one kind with the typed columns of its entity beside the whole record."""
    # A column without a PNCP field is one the source rows already bring.
    fields = [row for row in FIELDS if row['entity'] == kind and row['column'] and row['field']]
    paths, columns = [], []
    if kind == 'invoice':
        source = f"(SELECT *, try_cast(data->>'jsonResponseNFe' AS JSON) AS nfe FROM {source})"
    for row in fields:
        found = []
        for name in row['field'].split(' | '):
            if name.startswith('jsonResponseNFe.'):
                path = name.removeprefix('jsonResponseNFe.')
                operator = '->' if row['type'] == 'JSON' else '->>'
                found.append(f"nullif(nfe{operator}'$.{path}', 'null'::JSON)" if row['type'] == 'JSON' else f"nfe{operator}'$.{path}'")
            elif kind == 'invoice' and name == 'situacaoItensNotaFiscal':
                found.append("""CASE WHEN json_type(nfe, '$.itensNotaFiscal') = 'ARRAY'
                    AND json_array_length(nfe, '$.itensNotaFiscal') > 0
                    AND list_bool_and(list_transform(json_type(nfe, '$.itensNotaFiscal[*]'), t -> t = 'OBJECT'))
                    THEN 'informados' ELSE 'não informados' END""")
            elif row['type'] == 'JSON':
                found.append(f"nullif(data::JSON->'$.{name}', 'null'::JSON)")
            else:
                paths.append(f"'$.{name}'")
                found.append(f'named[{len(paths)}]')
        value = found[0] if len(found) == 1 else f"coalesce({', '.join(found)})"
        if kind == 'invoice_item' and row['type'].startswith('DECIMAL'):
            value = f"""CASE WHEN regexp_full_match({value}, '[+-]?([0-9]+|[0-9]{{1,3}}(\\.[0-9]{{3}})+)(,[0-9]+)?')
                THEN replace(replace({value}, '.', ''), ',', '.') END"""
        if row['type'] not in ('JSON', 'VARCHAR'):
            value = f"try_cast({value} AS {row['type']})"
        columns.append(f'{value} AS "{row["column"]}"')
    values = f", json_extract_string(data, [{', '.join(paths)}]) AS named" if paths else ''
    return (f"SELECT {', '.join(['kind, purchase, entity, url, seen_at', *columns, 'data'])}{extra} "
            f'FROM (SELECT *{values} FROM {source})')


def empty_entity(kind):
    columns = ', '.join(f'NULL::{type_} AS {name}' for name, type_ in (column.split() for column in ROW_TYPES.split(', ')))
    return f'SELECT * EXCLUDE (kind, part_date) FROM ({shaped(kind, f"(SELECT {columns} WHERE false)", extra=", part_date")})'


def views():
    """SQL for invoice products, prices, and the one link the project deduces."""
    products = """(SELECT 'invoice_item' AS kind, i.purchase, i.entity || '/' || item.key AS entity,
                      i.url, i.seen_at, item.value::VARCHAR AS data, i.entity AS invoice_entity
                   FROM invoice i, LATERAL json_each(i.itensNotaFiscal) item
                   WHERE i.situacaoItensNotaFiscal = 'informados')"""
    rows = shaped('invoice_item', products, extra=', invoice_entity')
    return (f'CREATE OR REPLACE TEMP VIEW invoice_item AS SELECT * EXCLUDE (kind) FROM ({rows});\n'
            + files(__package__).joinpath('views.sql').read_text(encoding='utf-8'))
