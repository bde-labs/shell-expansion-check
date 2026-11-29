"""Classify the explicitly supported subset of Bash command lines."""

from dataclasses import dataclass
import re


@dataclass(frozen=True)
class Classification:
    verdict: str
    reasons: tuple[str, ...]


SAFE = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789 \t-_./=,:@%+'
NAME = r'[A-Za-z_][A-Za-z0-9_]*'
DOLLAR = re.compile(r'\$(' + NAME + r'|[0-9@*#?\-$!])')
PARAMETER = re.compile(r'\$\{' + NAME + r'(?:(?::-|-|:=|=|:\+|\+|:\?|\?)[A-Za-z0-9 \t_./=,:@%+\-]*)?\}')
COMMAND = re.compile(r'\$\([A-Za-z0-9 \t_./=,:@%+\-]+\)')
SEQUENCE = re.compile(r'(?:[+-]?[0-9]+\.\.[+-]?[0-9]+|[A-Za-z]\.\.[A-Za-z])(?:\.\.[+-]?[0-9]+)?\Z')
ITEMS = re.compile(r'[A-Za-z0-9_./-]*(?:,[A-Za-z0-9_./-]*)+\Z')
ITEM = re.compile(r'[A-Za-z0-9_./-]*\Z')


def classify_command(command: str) -> Classification:
    """Return the verdict and its reason classes without executing input."""
    def unknown(reason: str) -> Classification:
        return Classification('unknown', (reason,))

    if any(ord(c) > 126 or (ord(c) < 32 and c != '\t') for c in command):
        return unknown('unsupported-syntax')
    classes: set[str] = set()
    i = 0
    double = False
    # Track the raw unquoted word boundaries for the bracket-only operators.
    word_start = 0
    while i < len(command):
        c = command[i]
        if c == '$':
            match = PARAMETER.match(command, i) or COMMAND.match(command, i) or DOLLAR.match(command, i)
            if not match:
                return unknown('unsupported-syntax')
            classes.add('command-substitution' if command.startswith('$(', i) else 'parameter-expansion')
            i = match.end()
            continue
        if double:
            if c == '"':
                double = False
            elif c in '\\`!':
                return unknown('unsupported-syntax')
            i += 1
            continue
        if c in SAFE:
            if c in ' \t':
                word_start = i + 1
            i += 1
        elif c in '|;&<>':
            if command.startswith(('<<', '<(', '>('), i):
                return unknown('unsupported-syntax')
            i += 1
        elif c == "'":
            end = command.find("'", i + 1)
            if end < 0:
                return unknown('unterminated-quote')
            i = end + 1
        elif c == '"':
            double = True
            i += 1
        elif c == '\\':
            if i + 1 == len(command):
                return unknown('unterminated-escape')
            if command[i + 1] == '\t':
                return unknown('unsupported-syntax')
            i += 2
        elif c in '*?':
            classes.add('unquoted-glob')
            i += 1
        elif c == '{':
            end = command.find('}', i + 1)
            if end < 0:
                return unknown('unsupported-syntax')
            body = command[i + 1:end]
            if SEQUENCE.fullmatch(body) or ITEMS.fullmatch(body):
                classes.add('brace-expansion')
            elif not ITEM.fullmatch(body):
                return unknown('unsupported-syntax')
            i = end + 1
        elif c in '[]':
            end = i
            while end < len(command) and command[end] not in ' \t':
                end += 1
            # Bash evaluates [[ arithmetic operands even when single-quoted.
            # The allowlist does not parse conditional expression context.
            if command[word_start:end] in ('[[', ']]'):
                return unknown('unsupported-syntax')
            if command[word_start:end] not in ('[', ']'):
                return unknown('unsupported-syntax')
            i = end
        else:
            return unknown('unsupported-syntax')
    if double:
        return unknown('unterminated-quote')
    return Classification('expands', tuple(sorted(classes))) if classes else Classification('literal', ())
