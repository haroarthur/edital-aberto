"""Build the keyword index of one day's pages, or rebuild every day after a method change."""
import argparse
import sys
from pathlib import Path

from edital_aberto.search.index import index_day, join_month, rebuild


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('dest', type=Path, help='pasta dos derivados')
    parser.add_argument('--day', help='AAAA-MM-DD; indexa só os arquivos nomeados em seguida')
    parser.add_argument('pages', nargs='*', type=Path)
    parser.add_argument('--rebuild', type=Path, metavar='REGISTRO', help='refaz cada dia do registro, um por vez')
    parser.add_argument('--join', metavar='AAAA-MM', help='une os arquivos diários desse mês, ordenados')
    parser.add_argument('--work', type=Path, help='disco temporário do cálculo')
    args = parser.parse_args(argv)
    try:
        if args.rebuild:
            catalog = rebuild(args.dest, args.rebuild, work=args.work)
        elif args.join:
            catalog = join_month(args.dest, args.join, work=args.work)
        elif args.day and args.pages:
            catalog = index_day(args.dest, args.day, args.pages, work=args.work)
        else:
            parser.error('informe --day e os arquivos do dia, --rebuild ou --join')
    except (ValueError, OSError) as error:
        print(error, file=sys.stderr)
        return 1
    print(f"método {catalog['method']}; dias {', '.join(catalog['days'])}")
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
