"""Command-line interface for shell-expansion-check."""

import argparse
import sys
from typing import BinaryIO, Sequence, TextIO

from .tokenizer import Classification, classify_command


class Parser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        raise ValueError(message)


def main(argv: Sequence[str] | None = None, stdin: BinaryIO | TextIO | None = None) -> int:
    try:
        parser = Parser(add_help=False)
        parser.add_argument('file', nargs='?')
        args = parser.parse_args(argv)
        if args.file and args.file != '-':
            with open(args.file, 'rb') as source:
                data = source.read()
        else:
            source = stdin if stdin is not None else getattr(sys.stdin, 'buffer', sys.stdin)
            data = source.read()
        text = data.decode('utf-8', errors='replace') if isinstance(data, bytes) else data
        lines = text.split('\n') if text else []
        if text.endswith('\n'):
            lines.pop()
        counts = {'literal': 0, 'expands': 0, 'unknown': 0}
        output: list[str] = []
        for number, line in enumerate(lines, 1):
            if line.endswith('\r'):
                line = line[:-1]
            try:
                result = classify_command(line)
            except Exception:
                result = Classification('unknown', ('unsupported-syntax',))
            counts[result.verdict] += 1
            output.append(f"{number}: {result.verdict}: {','.join(result.reasons) if result.reasons else 'none'}")
        output.append(f"Summary: {counts['literal']} literal, {counts['expands']} expands, {counts['unknown']} unknown")
        print('\n'.join(output))
        return int(counts['expands'] > 0 or counts['unknown'] > 0)
    except Exception as error:
        print(f'Error: {error}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
