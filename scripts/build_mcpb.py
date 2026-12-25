"""Build one cross-platform Claude Desktop extension (.mcpb) using the MCPB 0.4 uv runtime."""
import argparse
import json
import tomllib
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

RUNTIME_FILES = (
    'src/edital_aberto/__init__.py',
    'src/edital_aberto/pncp/__init__.py',
    'src/edital_aberto/pncp/identifiers.py',
    'src/edital_aberto/tables/__init__.py',
    'src/edital_aberto/tables/archive.py',
    'src/edital_aberto/mcp/__init__.py',
    'src/edital_aberto/mcp/__main__.py',
    'src/edital_aberto/mcp/service.py',
    'src/edital_aberto/search/__init__.py',
    'src/edital_aberto/search/passages.py',
    'src/edital_aberto/search/query.py',
)
LEGAL_FILES = ('LICENSE', 'DATA.md', 'DEPENDENCIES.md')
SERVER = """\"\"\"Start the Edital Aberto MCP stdio server from an unpacked MCPB bundle.\"\"\"
import os
import sys
from pathlib import Path

if sys.platform == 'darwin' and os.path.exists('/etc/ssl/cert.pem'):
    # Standalone Python on macOS may not locate the system root bundle unless pointed at it.
    os.environ.setdefault('SSL_CERT_FILE', '/etc/ssl/cert.pem')
sys.path.insert(0, str(Path(__file__).resolve().parent / 'src'))

from edital_aberto.mcp.__main__ import main

if __name__ == '__main__':
    main()
"""


def write_entry(bundle, name, data):
    info = ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
    info.compress_type = ZIP_DEFLATED
    info.external_attr = 0o644 << 16
    bundle.writestr(info, data)


def bundle_pyproject(project):
    deps = ',\n'.join(f'  {json.dumps(item)}' for item in project['dependencies'])
    return (
        '[project]\n'
        f'name = {json.dumps(project["name"])}\n'
        f'version = {json.dumps(project["version"])}\n'
        f'description = {json.dumps(project["description"], ensure_ascii=False)}\n'
        f'requires-python = {json.dumps(project["requires-python"])}\n'
        f'dependencies = [\n{deps},\n]\n\n'
        '[tool.uv]\n'
        'package = false\n'
    )


def build_bundle(output, root=None):
    root = Path(root) if root is not None else Path(__file__).resolve().parent.parent
    project = tomllib.loads((root / 'pyproject.toml').read_text(encoding='utf-8'))['project']
    manifest = {
        'manifest_version': '0.4',
        'name': project['name'],
        'version': project['version'],
        'description': 'Consulte licitações e suas mudanças no PNCP.',
        'author': {'name': 'Edital Aberto'},
        'license': project['license'],
        'compatibility': {
            'platforms': ['darwin', 'win32', 'linux'],
            'runtimes': {'python': project['requires-python']},
        },
        'server': {
            'type': 'uv',
            'entry_point': 'server.py',
            'mcp_config': {
                'command': 'uv',
                'args': [
                    'run', '--directory', '${__dirname}', '--python', '3.13', 'server.py',
                    '--data', '${user_config.acervo}', '--states', '${user_config.estados}',
                    '--pages=${user_config.paginas}',
                ],
            },
        },
        'user_config': {
            'acervo': {
                'type': 'string',
                'title': 'Acervo de consulta',
                'description': 'Endereço HTTPS dos derivados publicados.',
                'required': True,
            },
            'estados': {
                'type': 'string',
                'title': 'Estados',
                'required': True,
                'description': 'Siglas separadas por vírgula, ou BR para o país inteiro.',
            },
            'paginas': {
                'type': 'string',
                'title': 'Páginas',
                'required': False,
                'default': '',
                'description': 'Endereço HTTPS ou pasta das páginas, se não estiverem na pasta pages do acervo.',
            },
        },
    }
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    entries = {
        '.python-version': b'3.13\n',
        'manifest.json': (json.dumps(manifest, ensure_ascii=False, indent=2) + '\n').encode('utf-8'),
        'pyproject.toml': bundle_pyproject(project).encode('utf-8'),
        'server.py': SERVER.encode('utf-8'),
        **{name: (root / name).read_bytes() for name in (*RUNTIME_FILES, *LEGAL_FILES)},
    }
    with ZipFile(output, 'w', compression=ZIP_DEFLATED) as bundle:
        for name in sorted(entries):
            write_entry(bundle, name, entries[name])
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    build_bundle(args.output)


if __name__ == '__main__':
    main()
