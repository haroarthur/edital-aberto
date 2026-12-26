"""The model of the archive: fields.csv names each entity's fields, and their typed columns come from it alone."""
import csv
from importlib.resources import files

FIELDS = list(csv.DictReader(files(__package__).joinpath('fields.csv').read_text(encoding='utf-8').splitlines()))
KINDS = ('purchase', 'item', 'result', 'document', 'contract', 'price_record', 'amendment', 'commitment', 'event')
REGISTRY_KINDS = ('organization', 'unit', 'domain_code')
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


def shaped(kind, source, extra='', derived=None, completion=None):
    """SQL for the rows of one kind with the typed columns of its entity beside the whole record. `completion` names a
    second record of the same entity, whose values fill the columns the record leaves blank."""
    fields = [row for row in FIELDS if row['entity'] == kind and row['column']]
    paths, columns = [], []
    for row in fields:
        column = row['column']
        if derived and column in derived:
            columns.append(f'{derived[column]} AS "{column}"')
            continue
        found, completed = [], []
        for name in row['field'].split(' | '):
            if row['type'] == 'JSON':
                found.append(f"nullif(data::JSON->'$.{name}', 'null'::JSON)")
            else:
                paths.append(f"'$.{name}'")
                found.append(f'named[{len(paths)}]')
                if completion:
                    completed.append(f'completing[{len(paths)}]')
        found += completed
        value = found[0] if len(found) == 1 else f"coalesce({', '.join(found)})"
        if row['type'] not in ('JSON', 'VARCHAR'):
            value = f"try_cast({value} AS {row['type']})"
        columns.append(f'{value} AS "{row["column"]}"')
    values = f", json_extract_string(data, [{', '.join(paths)}]) AS named" if paths else ''
    if completion:
        values += f", json_extract_string({completion}, [{', '.join(paths)}]) AS completing"
    return (f"SELECT {', '.join(['kind, purchase, entity, url, seen_at', *columns, 'data'])}{extra} "
            f'FROM (SELECT *{values} FROM {source})')


def views():
    """SQL for the shapes that join entities: prices, and the one link the project deduces."""
    return files(__package__).joinpath('views.sql').read_text(encoding='utf-8')
