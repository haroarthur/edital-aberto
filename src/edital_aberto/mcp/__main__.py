"""Serve the structured Edital Aberto tools over MCP stdio."""
import argparse
import inspect
import json
import sqlite3
import sys
from types import UnionType
from typing import get_args, get_origin

import duckdb

from edital_aberto.mcp.service import Catalog, TABLES

TOOLS = {
    'search': ('search', 'Busca palavras em objetos e itens de licitações abertas nos estados escolhidos.'),
    'get_tender': ('get_tender', 'Abre uma contratação pelo número de controle completo do PNCP.'),
    'list_changes': ('list_changes', 'Lista observações que mudaram desde a data informada (AAAA-MM-DD).'),
    'query': ('query', 'Executa SELECT SQLite sobre as abertas. Inclua purchase no resultado. '
              'Tabelas: ' + ', '.join(TABLES) + '. Colunas: purchase, entity, url, seen_at, data (JSON).'),
}
VERSIONS = ('2025-11-25', '2025-06-18', '2025-03-26', '2024-11-05')
TYPES = {str: 'string', int: 'integer', float: 'number'}


def properties(method):
    result, required = {}, []
    for name, param in inspect.signature(method).parameters.items():
        type_ = param.annotation
        if get_origin(type_) is UnionType:
            typ, _ = get_args(type_)
            result[name] = {'type': [TYPES[typ], 'null']}
        else:
            result[name] = {'type': TYPES[type_]}
        if param.default is inspect.Parameter.empty:
            required.append(name)
    return dict(type='object', properties=result, required=required, additionalProperties=False)


def request(catalog, method, params):
    if method == 'initialize':
        preferred = params.get('protocolVersion')
        return dict(protocolVersion=preferred if preferred in VERSIONS else VERSIONS[0],
                    capabilities={'tools': {}}, serverInfo={'name': 'edital-aberto', 'version': '0.1.0'})
    if method == 'ping':
        return {}
    if method == 'tools/list':
        return dict(tools=[dict(name=name, description=description, inputSchema=properties(getattr(catalog, attribute)),
                                annotations={'readOnlyHint': True})
                           for name, (attribute, description) in TOOLS.items()])
    if method == 'tools/call':
        attribute, _ = TOOLS[params['name']]
        tool = getattr(catalog, attribute)
        args = params.get('arguments', {})
        schema = properties(tool)
        actual = {str: 'string', int: 'integer', float: 'number', type(None): 'null'}
        for key, value in args.items():
            allowed = schema['properties'][key]['type']
            if isinstance(allowed, str):
                allowed = [allowed]
            kind = actual.get(type(value))
            if kind not in allowed and not (kind == 'integer' and 'number' in allowed):
                raise TypeError(f'argumento inválido: {key}')
        try:
            data = tool(**args)
        except (ValueError, OSError, sqlite3.Error, duckdb.Error, TypeError) as error:
            return dict(isError=True, content=[dict(type='text', text=str(error))])
        return dict(content=[dict(type='text', text=json.dumps(data, ensure_ascii=False))], structuredContent=data)
    raise NotImplementedError(method)


def serve(catalog, stdin, stdout):
    for line in stdin:
        response = {'jsonrpc': '2.0', 'id': None}
        try:
            message = json.loads(line)
            if not isinstance(message, dict) or message.get('jsonrpc') != '2.0' or not isinstance(message.get('method'), str):
                response['error'] = {'code': -32600, 'message': 'Requisição inválida'}
            elif 'id' not in message:
                continue
            else:
                response['id'] = message['id']
                response['result'] = request(catalog, message['method'], message.get('params') or {})
        except json.JSONDecodeError:
            response['error'] = {'code': -32700, 'message': 'JSON inválido'}
        except NotImplementedError:
            response['error'] = {'code': -32601, 'message': 'Método desconhecido'}
        except (TypeError, KeyError, AttributeError):
            response['error'] = {'code': -32602, 'message': 'Parâmetros inválidos'}
        print(json.dumps(response, ensure_ascii=True), file=stdout, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data', required=True, help='endereço HTTPS ou pasta de derivados')
    parser.add_argument('--states', required=True, help='siglas separadas por vírgula')
    args = parser.parse_args()
    try:
        catalog = Catalog(args.data, [s.strip().upper() for s in args.states.split(',')])
    except ValueError as error:
        parser.error(str(error))
    serve(catalog, sys.stdin, sys.stdout)


if __name__ == '__main__':
    main()
