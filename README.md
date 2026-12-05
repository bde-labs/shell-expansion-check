# shell-expansion-check

Classify Bash command lines offline against a conservative allowlist to detect shell expansions and unsupported syntax.

[![Checks](https://github.com/bde-labs/shell-expansion-check/actions/workflows/checks.yml/badge.svg)](https://github.com/bde-labs/shell-expansion-check/actions/workflows/checks.yml) ![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue) ![Zero Dependencies](https://img.shields.io/badge/dependencies-none-brightgreen) ![MIT License](https://img.shields.io/badge/license-MIT-green)

## Quickstart

Run directly with `uvx`, install with `pipx`, or run the module from a clone (Python 3.10+, standard library only):

```sh
# Run without installing (reads from stdin)
printf 'ls -la\n' | uvx --from git+https://github.com/bde-labs/shell-expansion-check shell-expansion-check -

# Or install as a CLI command
pipx install git+https://github.com/bde-labs/shell-expansion-check
shell-expansion-check path/to/commands.txt

# Or clone and run on bundled samples
git clone https://github.com/bde-labs/shell-expansion-check.git && cd shell-expansion-check
python3 -B -m shell_expansion_check.cli samples/literal-commands.txt
python3 -B -m shell_expansion_check.cli samples/expansion-examples.txt
bash check
```

Example output on `samples/literal-commands.txt` (exits `0`):

```text
1: literal: none
2: literal: none
3: literal: none
4: literal: none
5: literal: none
Summary: 5 literal, 0 expands, 0 unknown
```

Example output on `samples/expansion-examples.txt` (exits `1`):

```text
1: expands: brace-expansion
2: expands: parameter-expansion
3: literal: none
4: unknown: unsupported-syntax
Summary: 1 literal, 2 expands, 1 unknown
```

## Usage and exit codes

```sh
shell-expansion-check [FILE]
```

Omit `FILE` or pass `-` to read standard input. Each line gets a verdict as it is read, followed by a summary line. An input error can leave partial verdicts without a summary.

- `0`: all lines are `literal`
- `1`: at least one line is `expands` or `unknown`
- `2`: input or usage error

## Conservative classification rules

Anything outside the small allowlist of syntax and expansion patterns is classified as `unknown`. Treat `unknown` like `expands` and ask a person.

- Bash double-bracket conditionals are classified as `unknown` because their arithmetic operands can expand quoted text.
- Commands containing known evaluators or assignment builtins are also `unknown`; these can re-evaluate quoted operands. This conservative check can flag evaluator names used as ordinary data.
- Assignment-like words are `unknown` because the caller can give a variable an integer or nameref attribute. Assignment-like data can also be flagged.
- Lines longer than 4096 characters are `unknown`.
- Named file-descriptor redirections such as `{fd}>file` are `unknown` because a caller can supply a nameref.
- Commands containing both a standalone dot and a redirection are `unknown`. This can include harmless dot arguments.

## Scope and non-goals

This tool does not judge whether a command is safe. Use it as one layer alongside keeping an agent's permission prompts on.

## Contributing

Bug reports, fixtures, and questions are welcome via [GitHub Issues](https://github.com/bde-labs/shell-expansion-check/issues) and [GitHub Discussions](https://github.com/bde-labs/shell-expansion-check/discussions). Run `bash check` before opening a pull request.
