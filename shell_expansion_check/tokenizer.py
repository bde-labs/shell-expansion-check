"""Classify the explicitly supported subset of Bash command lines."""

from dataclasses import dataclass
import re
import shlex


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
MAX_COMMAND = 4096
EVALUATORS = frozenset(('eval', 'let', 'wait', 'fc', 'compgen', 'bind', 'complete', 'getopts', 'coproc', 'env', 'for', 'select', 'bash', 'sh', 'zsh', 'ksh', 'dash', 'su', 'sudo', 'ssh', 'watch', 'script', 'source',
                        'unset', 'read', 'readarray', 'mapfile', 'trap', 'declare', 'typeset', 'local', 'readonly', 'export'))


def has_reevaluation(command: str) -> bool:
    """Conservatively reject builtins that can evaluate a quoted operand."""
    lexer = shlex.shlex(command, posix=True, punctuation_chars='|&;<>')
    lexer.whitespace_split = True
    lexer.commenters = ''
    try:
        words = list(lexer)
    except ValueError:
        return True
    # Checking all words also covers command/builtin wrappers and concatenated
    # quoted names. It may reject harmless uses of evaluator names as data.
    # Attributes from the caller's shell can cause assignment values to be
    # evaluated as arithmetic, even when the original value was quoted.
    # shlex removes quoting, so assignment-like data is conservatively unknown.
    if any(re.match(NAME + r"\+?=", word) for word in words):
        return True
    names = {word.rsplit('/', 1)[-1] for word in words}
    if names & EVALUATORS:
        return True
    # Redirections can precede the command name, including the dot builtin.
    # Without a shell parser, conservatively reject every dot with a redirection.
    if '.' in words and any(re.fullmatch(r'[|&;<>]*[<>][|&;<>]*', word) for word in words):
        return True
    for index, word in enumerate(words):
        if word == '.':
            previous = index - 1
            while previous >= 0 and words[previous] in ('--', '-p', '-v', '-V'):
                previous -= 1
            if previous >= 0 and words[previous] in ('command', 'builtin', 'time'):
                return True
        if word == '.' and (index == 0 or words[index - 1] in (';', '&&', '||', '|', '&', 'command', 'builtin',
                                                                 'if', 'then', 'elif', 'else', 'do', 'while', 'until', 'time')
                            or re.fullmatch(NAME + r'=.*', words[index - 1])):
            return True
    if ('test' in names or '[' in words) and ('-v' in words or '-R' in words):
        return True
    if 'printf' in names and any(word == '-v' or word.startswith('-v') for word in words):
        return True
    return False


def classify_command(command: str) -> Classification:
    """Return the verdict and its reason classes without executing input."""
    def unknown(reason: str) -> Classification:
        return Classification('unknown', (reason,))

    if len(command) > MAX_COMMAND:
        return unknown('unsupported-syntax')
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
            # Bash may assign redirection descriptors through caller-provided
            # namerefs, whose target can trigger another expansion.
            if re.fullmatch(NAME, body) and end + 1 < len(command) and command[end + 1] in '<>':
                return unknown('unsupported-syntax')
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
    if has_reevaluation(command):
        return unknown('unsupported-syntax')
    return Classification('expands', tuple(sorted(classes))) if classes else Classification('literal', ())
