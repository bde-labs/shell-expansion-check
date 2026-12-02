"""Command-line interface for shell-expansion-check."""

import argparse
import codecs
from contextlib import nullcontext
import sys
from typing import BinaryIO, Sequence, TextIO

from .tokenizer import Classification, MAX_COMMAND, classify_command


class Parser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        raise ValueError(message)


def input_lines(source: BinaryIO | TextIO):
    """Yield bounded lines, retaining enough text to classify long lines unknown."""
    decoder = None
    pending = ''
    saw_data = False
    while True:
        chunk = (source.read1(4096) if hasattr(source, 'read1') else source.read(4096))
        if decoder is None and isinstance(chunk, bytes):
            decoder = codecs.getincrementaldecoder('utf-8')(errors='replace')
        text = decoder.decode(chunk, final=not chunk) if decoder is not None else chunk
        pieces = text.split('\n')
        for index, piece in enumerate(pieces):
            if piece:
                saw_data = True
                pending = (pending + piece)[:MAX_COMMAND + 2]
            if index < len(pieces) - 1:
                yield pending[:-1] if pending.endswith('\r') else pending
                pending = ''
                saw_data = False
        if not chunk:
            if saw_data:
                yield pending[:-1] if pending.endswith('\r') else pending
            return


def main(argv: Sequence[str] | None = None, stdin: BinaryIO | TextIO | None = None) -> int:
    try:
        parser = Parser(add_help=False)
        parser.add_argument('file', nargs='?')
        args = parser.parse_args(argv)
        counts = {'literal': 0, 'expands': 0, 'unknown': 0}
        source_context = (open(args.file, 'rb') if args.file and args.file != '-' else
                          nullcontext(stdin if stdin is not None else getattr(sys.stdin, 'buffer', sys.stdin)))
        with source_context as source:
            for number, line in enumerate(input_lines(source), 1):
                try:
                    result = classify_command(line)
                except Exception:
                    result = Classification('unknown', ('unsupported-syntax',))
                counts[result.verdict] += 1
                print(f"{number}: {result.verdict}: {','.join(result.reasons) if result.reasons else 'none'}", flush=True)
        print(f"Summary: {counts['literal']} literal, {counts['expands']} expands, {counts['unknown']} unknown")
        return int(counts['expands'] > 0 or counts['unknown'] > 0)
    except Exception as error:
        print(f'Error: {error}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
