# shell-expansion-check

This offline tool checks Bash command lines against a small allowlist of syntax and expansion patterns. Anything outside the allowlist is unknown. Treat unknown like expands and ask a person. This tool does not judge whether a command is safe. Use it as one layer alongside keeping an agent's permission prompts on.

Bash double-bracket conditionals are classified as unknown because their arithmetic operands can expand quoted text.
Commands containing known evaluators or assignment builtins are also unknown; these can re-evaluate quoted operands. This conservative check can flag evaluator names used as ordinary data. Assignment-like words are unknown because the caller can give a variable an integer or nameref attribute. Assignment-like data can also be flagged.
Lines longer than 4096 characters are unknown.

Named file-descriptor redirections such as `{fd}>file` are unknown because a caller can supply a nameref.

Commands containing both a standalone dot and a redirection are unknown. This can include harmless dot arguments.

Run `python3 -B -m shell_expansion_check.cli [FILE]` from this directory. Omit the file or use `-` to read standard input. Each line gets a verdict and the tool prints a summary. The exit status is 0 for all literal lines, 1 if any line expands or is unknown, and 2 for input or usage errors.
The tool prints verdicts as it reads. An input error can leave partial verdicts without a summary.

Run `bash check` to run the tests and a smoke check.
