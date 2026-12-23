"""Build a native Claude Desktop extension without a runtime Python or Node dependency."""
import argparse
import json
import platform
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    target = {'Darwin': 'darwin', 'Windows': 'win32'}[platform.system()]
    binary = 'edital-aberto' + ('.exe' if target == 'win32' else '')
    entry = f'server/{binary}'
    manifest = dict(manifest_version='0.3', name='edital-aberto', version='0.1.0',
                    description='Consulte licitações e suas mudanças no PNCP.',
                    author={'name': 'Edital Aberto'}, compatibility={'platforms': [target]},
                    server={'type': 'binary', 'entry_point': entry,
                            'mcp_config': {'command': '${__dirname}/' + entry, 'args': [
                                '--data', '${user_config.acervo}', '--states', '${user_config.estados}']}},
                    user_config={
                        'acervo': {'type': 'string', 'title': 'Acervo de consulta',
                                   'description': 'Endereço HTTPS dos derivados publicados.', 'required': True},
                        'estados': {'type': 'string', 'title': 'Estados', 'required': True,
                                    'description': 'Siglas separadas por vírgula, ou BR para o país inteiro.'}})
    root = Path(__file__).resolve().parent.parent
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=args.output.parent) as tmp:
        work = Path(tmp)
        start = 'from edital_aberto.mcp.__main__ import main\nmain()\n'
        if target == 'darwin':
            # Python looks for certificates in a folder of the computer that built it. Every Mac has its own here.
            start = "import os\nos.environ.setdefault('SSL_CERT_FILE', '/etc/ssl/cert.pem')\n" + start
        (work / 'main.py').write_text(start, encoding='utf-8')
        subprocess.run([sys.executable, '-m', 'PyInstaller', '--noconfirm', '--onedir', '--console',
                        '--name', 'edital-aberto', '--paths', str(root / 'src'), '--collect-data', 'tzdata',
                        '--hidden-import', 'uuid', '--hidden-import', 'decimal', '--workpath', str(work / 'build'),
                        '--distpath', str(work / 'dist'), '--specpath', str(work), str(work / 'main.py')], cwd=root, check=True)
        server = work / 'dist' / 'edital-aberto'
        with ZipFile(args.output, 'w', compression=ZIP_DEFLATED) as bundle:
            bundle.writestr('manifest.json', json.dumps(manifest, ensure_ascii=False))
            for path in sorted(server.rglob('*')):
                target = 'server/' + path.relative_to(server).as_posix()
                if path.is_symlink():
                    # Zip extraction is not required to recreate symlinks.
                    if path.is_file():
                        bundle.write(path.resolve(), target)
                    elif path.is_dir():
                        for child in path.resolve().rglob('*'):
                            if child.is_file():
                                bundle.write(child.resolve(), target + '/' + child.relative_to(path.resolve()).as_posix())
                elif path.is_file():
                    bundle.write(path, target)
            for name in ('LICENSE', 'DATA.md', 'DEPENDENCIES.md'):
                bundle.write(root / name, name)


if __name__ == '__main__':
    main()
