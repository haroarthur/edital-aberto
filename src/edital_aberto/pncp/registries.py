"""Identity checks for archive catalogues; a malformed list must not replace the previous one."""
from urllib.parse import unquote, urlsplit

from . import endpoints as e


def registry_rows(route, url, status, body):
    disposition, rows, _ = e.payload_rows(e.REGISTRY[route], status, body)
    # No PNCP list is ever empty, so an empty answer is as unreadable as a malformed one.
    if disposition != 'ok':
        return None
    if route == 'organization':
        cnpj = urlsplit(url).path.rsplit('/', 1)[-1]
        return {cnpj: rows[0][1]} if rows[0][1].get('cnpj') == cnpj else None
    if route == 'unit':
        cnpj, _, unit = map(unquote, urlsplit(url).path.rsplit('/', 3)[-3:])
        data = rows[0][1]
        org = data.get('orgao')
        return {f'{cnpj}/{unit}': data} if isinstance(org, dict) and org.get('cnpj') == cnpj and data.get('codigoUnidade') == unit else None
    found = {}
    for _, row in rows:
        key = row.get('id')
        if type(key) not in (str, int) or key == '' or str(key) in found:
            return None
        found[str(key)] = row
    return found
