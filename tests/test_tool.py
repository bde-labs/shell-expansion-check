import contextlib
import io
import json
import select
import subprocess
import sys
from pathlib import Path
import unittest
from unittest.mock import patch

from shell_expansion_check import cli
from shell_expansion_check.tokenizer import Classification, classify_command


class ClassifierTests(unittest.TestCase):
    def test_brace_list(self) -> None:
        self.assertEqual(classify_command('echo {a,b}'), Classification('expands', ('brace-expansion',)))

    def test_brace_integer_range(self) -> None:
        self.assertEqual(classify_command('echo {1..3}'), Classification('expands', ('brace-expansion',)))

    def test_brace_negative_range(self) -> None:
        self.assertEqual(classify_command('echo {-3..3}'), Classification('expands', ('brace-expansion',)))

    def test_brace_letter_step(self) -> None:
        self.assertEqual(classify_command('echo {a..e..2}'), Classification('expands', ('brace-expansion',)))

    def test_brace_empty_item(self) -> None:
        self.assertEqual(classify_command('find . {-delete,}'), Classification('expands', ('brace-expansion',)))

    def test_named_descriptor_redirections_are_unknown(self) -> None:
        for command in (': {fd}>/dev/null', ': {fd}>>/dev/null', ': {fd}</dev/null',
                        ': {fd}<>/dev/null', ': {fd}>&1', '{fd}>/dev/null echo ok'):
            with self.subTest(command=command):
                self.assertEqual(classify_command(command), Classification('unknown', ('unsupported-syntax',)))
        for command in ('echo {fd}', 'echo "{fd}>file"', "echo '{fd}>file'"):
            with self.subTest(command=command):
                self.assertEqual(classify_command(command), Classification('literal', ()))

    def test_named_descriptor_can_reevaluate_a_nameref(self) -> None:
        script = "declare -n fd='a[$(printf REEVALUATED >&2)0]'; : {fd}>/dev/null"
        result = subprocess.run(['bash', '-c', script], text=True, capture_output=True, check=True)
        self.assertEqual(result.stderr, 'REEVALUATED')
        self.assertEqual(classify_command(': {fd}>/dev/null'), Classification('unknown', ('unsupported-syntax',)))

    def test_parameter_name(self) -> None:
        self.assertEqual(classify_command('echo $HOME'), Classification('expands', ('parameter-expansion',)))

    def test_parameter_digit(self) -> None:
        self.assertEqual(classify_command('echo $1'), Classification('expands', ('parameter-expansion',)))

    def test_parameter_quoted_braces(self) -> None:
        self.assertEqual(classify_command('echo "${HOME}"'), Classification('expands', ('parameter-expansion',)))

    def test_parameter_default(self) -> None:
        self.assertEqual(classify_command('ls ${d:-/etc}'), Classification('expands', ('parameter-expansion',)))

    def test_parameter_assignment(self) -> None:
        self.assertEqual(classify_command('echo ${x:=}'), Classification('expands', ('parameter-expansion',)))

    def test_parameter_pid(self) -> None:
        self.assertEqual(classify_command('echo $$'), Classification('expands', ('parameter-expansion',)))

    def test_command_substitution_quoted(self) -> None:
        self.assertEqual(classify_command('echo "$(date)"'), Classification('expands', ('command-substitution',)))

    def test_command_substitution_args(self) -> None:
        self.assertEqual(classify_command('echo $(date +%s)'), Classification('expands', ('command-substitution',)))

    def test_glob_star(self) -> None:
        self.assertEqual(classify_command('ls *.md'), Classification('expands', ('unquoted-glob',)))

    def test_glob_question(self) -> None:
        self.assertEqual(classify_command('ls a?.txt'), Classification('expands', ('unquoted-glob',)))

    def test_multiple_classes(self) -> None:
        self.assertEqual(classify_command('echo {a,b} $HOME *'), Classification('expands', ('brace-expansion', 'parameter-expansion', 'unquoted-glob')))

    def test_literals(self) -> None:
        cases = ['ls -la', "find . -name '*.md'", "ls '*.md'", 'echo "{a,b}"', 'echo "a ~ b * c"', "grep -E 'a{1,3}' f.txt", r'ls \*.md', r'echo \{a,b\}', 'echo {}', 'echo {id}', 'echo {a..1}', '[ -f foo ]', "awk '{print $1}' f.txt", 'ls -la | wc -l > out.txt', '', ' \t']
        for command in cases:
            with self.subTest(command=command):
                self.assertEqual(classify_command(command), Classification('literal', ()))

    def test_tilde(self) -> None:
        self.assertEqual(classify_command('echo ~'), Classification('unknown', ('unsupported-syntax',)))

    def test_arithmetic_brackets(self) -> None:
        self.assertEqual(classify_command('echo $[1+2]'), Classification('unknown', ('unsupported-syntax',)))

    def test_double_bracket_conditions_are_unknown(self) -> None:
        for command in ("[[ 'a[$(printf EXPANDED >&2)0]' -eq 0 ]]", '[[ -f a ]]',
                        'echo before; [[ 1 -eq 1 ]]', '[[ "$value" == x ]]'):
            with self.subTest(command=command):
                self.assertEqual(classify_command(command), Classification('unknown', ('unsupported-syntax',)))
        self.assertEqual(classify_command("echo '[[ harmless ]]'"), Classification('literal', ()))

    def test_quoted_operands_of_evaluators_are_unknown(self) -> None:
        commands = ["eval 'echo $HOME'", "e''val 'echo $HOME'", r"\eval 'echo $HOME'",
                    "command eval 'echo $HOME'", "let 'x[$(printf HIT >&2)0]'",
                    "test -v 'a[$(printf HIT >&2)0]'", "[ -v 'a[$(printf HIT >&2)0]' ]",
                    "printf -v 'a[$(printf HIT >&2)0]' x", "bash -c 'echo $HOME'",
                    "unset 'a[$(printf HIT >&2)0]'", ". 'script'"]
        for command in commands:
            with self.subTest(command=command):
                self.assertEqual(classify_command(command), Classification('unknown', ('unsupported-syntax',)))
        self.assertEqual(classify_command("printf '%s' '$HOME'"), Classification('literal', ()))

    def test_watch_commands_are_unknown(self) -> None:
        for command in ("watch 'echo $HOME'", "watch 'echo $(id)'", "command /usr/bin/watch 'echo $HOME'", "w''atch 'echo $HOME'", "watch -x echo '$HOME'"):
            with self.subTest(command=command):
                self.assertEqual(classify_command(command), Classification('unknown', ('unsupported-syntax',)))
        self.assertEqual(classify_command("printf '%s' '$HOME'"), Classification('literal', ()))

    def test_ssh_remote_commands_are_unknown(self) -> None:
        for command in ("ssh host 'echo $HOME'", "ssh host 'echo $(id)'",
                        "command /usr/bin/ssh host 'echo $HOME'",
                        "s''sh host 'echo $HOME'"):
            with self.subTest(command=command):
                self.assertEqual(classify_command(command), Classification('unknown', ('unsupported-syntax',)))
        self.assertEqual(classify_command("printf '%s' '$HOME'"), Classification('literal', ()))

    def test_script_command_operands_are_unknown(self) -> None:
        for command in ("script -qec 'printf $HOME' /dev/null",
                        "script --command 'echo $HOME' /dev/null",
                        "command /usr/bin/script -c 'echo $HOME'",
                        "scr''ipt -c 'echo $HOME'"):
            with self.subTest(command=command):
                self.assertEqual(classify_command(command), Classification('unknown', ('unsupported-syntax',)))
        self.assertEqual(classify_command("printf '%s' '$HOME'"), Classification('literal', ()))

    def test_sudo_commands_are_unknown(self) -> None:
        for command in ("sudo -s echo '$HOME'", "sudo --shell echo '$HOME'",
                        "sudo -i echo '$HOME'", "command /usr/bin/sudo -s echo '$HOME'",
                        "su''do -s echo '$HOME'", "sudo echo ordinary"):
            with self.subTest(command=command):
                self.assertEqual(classify_command(command), Classification('unknown', ('unsupported-syntax',)))
        self.assertEqual(classify_command("printf '%s' '$HOME'"), Classification('literal', ()))

    def test_su_command_operands_are_unknown(self) -> None:
        for command in ("su -c 'printf \"$HOME\"' user",
                        "su --command 'echo $HOME' user",
                        "su --session-command 'echo $HOME' user",
                        "command /usr/bin/su -c 'echo $HOME' user",
                        "s''u -c 'echo $HOME' user"):
            with self.subTest(command=command):
                self.assertEqual(classify_command(command), Classification('unknown', ('unsupported-syntax',)))
        self.assertEqual(classify_command("printf '%s' '$HOME'"), Classification('literal', ()))

    def test_dot_after_reserved_words_and_attached_printf_destination_are_unknown(self) -> None:
        for command in ("if . 'script'; then true; fi", "while true; do . 'script'; done",
                        "printf -v'x[$(printf HIT >&2)0]' %s value"):
            with self.subTest(command=command):
                self.assertEqual(classify_command(command), Classification('unknown', ('unsupported-syntax',)))
        self.assertEqual(classify_command('find . files'), Classification('literal', ()))

    def test_quoted_assignments_may_be_reevaluated(self) -> None:
        for command in ("RANDOM='a[$(printf HIT >&2)0]'", "x='literal'",
                        "x+='literal'", "true; x='literal'", "x='literal' command true",
                        "echo 'x=y'"):
            with self.subTest(command=command):
                self.assertEqual(classify_command(command), Classification('unknown', ('unsupported-syntax',)))
        self.assertEqual(classify_command("echo 'ordinary text'"), Classification('literal', ()))

    def test_fc_can_reevaluate_quoted_arguments(self) -> None:
        for command in ("fc -s 'SAFE=$(printf HIT >&2)'", "command f''c -s 'x'", "builtin fc -s 'x'"):
            with self.subTest(command=command):
                self.assertEqual(classify_command(command), Classification('unknown', ('unsupported-syntax',)))

    def test_wait_destination_can_reevaluate_array_subscript(self) -> None:
        for command in ("sleep 0.01 & wait -n -p 'a[$(printf marker >&2)0]'",
                        "wait -p'a[$(printf marker >&2)0]'", 'wait 123'):
            with self.subTest(command=command):
                self.assertEqual(classify_command(command), Classification('unknown', ('unsupported-syntax',)))

    def test_compgen_command_operand_is_not_literal(self) -> None:
        for command in ("compgen -C 'printf marker >&2' x", "command compgen -C 'echo $HOME' x", 'compgen -A file'):
            with self.subTest(command=command):
                self.assertEqual(classify_command(command), Classification('unknown', ('unsupported-syntax',)))

    def test_wrapped_dot_and_delayed_evaluators_are_unknown(self) -> None:
        for command in ("builtin -- . 'script'", "command -- . 'script'",
                        "command -p -- . 'script'", "bind -x '\"x\":echo $HOME'",
                        "complete -C 'echo $HOME' demo"):
            with self.subTest(command=command):
                self.assertEqual(classify_command(command), Classification('unknown', ('unsupported-syntax',)))
        self.assertEqual(classify_command('find -- .'), Classification('literal', ()))

    def test_getopts_coprocess_and_timed_dot_are_unknown(self) -> None:
        for command in ('getopts a ref', "coproc . 'payload'", "coproc worker . 'payload'", "time -p . 'payload'"):
            with self.subTest(command=command):
                self.assertEqual(classify_command(command), Classification('unknown', ('unsupported-syntax',)))

    def test_dot_with_redirection_is_unknown(self) -> None:
        for command in (">/dev/null . 'payload'", "command >/dev/null . 'payload'",
                        "2>/dev/null 3</dev/null . 'payload'", "echo safe; >/dev/null . 'payload'",
                        "find . >/dev/null"):
            with self.subTest(command=command):
                self.assertEqual(classify_command(command), Classification('unknown', ('unsupported-syntax',)))
        self.assertEqual(classify_command('find -- .'), Classification('literal', ()))

    def test_env_split_string_is_unknown(self) -> None:
        for command in ("env -S 'printf ${HOME}'", "env --split-string='printf ${HOME}'",
                        "command /usr/bin/env -S 'printf ${HOME}'", "env -S'printf ${HOME}'"):
            with self.subTest(command=command):
                self.assertEqual(classify_command(command), Classification('unknown', ('unsupported-syntax',)))

    def test_loop_assignments_can_reevaluate_values(self) -> None:
        for command in ("for x in 'a[$(printf HIT >&2)0]'; do :; done",
                        "select x in 'a[$(printf HIT >&2)0]'; do :; done",
                        "for x in safe; do :; done"):
            with self.subTest(command=command):
                self.assertEqual(classify_command(command), Classification('unknown', ('unsupported-syntax',)))

    def test_long_command_is_unknown_before_tokenization(self) -> None:
        self.assertEqual(classify_command('a' * 4097), Classification('unknown', ('unsupported-syntax',)))
        self.assertEqual(classify_command('a' * 4096), Classification('literal', ()))

    def test_brackets_with_quoted_space(self) -> None:
        self.assertEqual(classify_command('echo [a" "b]'), Classification('unknown', ('unsupported-syntax',)))

    def test_brace_with_space(self) -> None:
        self.assertEqual(classify_command('echo {a, b}'), Classification('unknown', ('unsupported-syntax',)))

    def test_assignment_tilde(self) -> None:
        self.assertEqual(classify_command('x="a b":~'), Classification('unknown', ('unsupported-syntax',)))

    def test_brace_process_substitution(self) -> None:
        self.assertEqual(classify_command('echo {a,<(x)}'), Classification('unknown', ('unsupported-syntax',)))

    def test_bracket_word(self) -> None:
        self.assertEqual(classify_command('echo []a]'), Classification('unknown', ('unsupported-syntax',)))

    def test_bracket_glob(self) -> None:
        self.assertEqual(classify_command('ls [ab].txt'), Classification('unknown', ('unsupported-syntax',)))

    def test_arithmetic_substitution(self) -> None:
        self.assertEqual(classify_command('echo $((2*3))'), Classification('unknown', ('unsupported-syntax',)))

    def test_ansi_quote(self) -> None:
        self.assertEqual(classify_command("echo $'x'"), Classification('unknown', ('unsupported-syntax',)))

    def test_locale_quote(self) -> None:
        self.assertEqual(classify_command('echo $"x"'), Classification('unknown', ('unsupported-syntax',)))

    def test_backticks(self) -> None:
        self.assertEqual(classify_command('echo `ls`'), Classification('unknown', ('unsupported-syntax',)))

    def test_process_substitution(self) -> None:
        self.assertEqual(classify_command('diff <(sort a) <(sort b)'), Classification('unknown', ('unsupported-syntax',)))

    def test_heredoc(self) -> None:
        self.assertEqual(classify_command('cat <<EOF'), Classification('unknown', ('unsupported-syntax',)))

    def test_parameter_length(self) -> None:
        self.assertEqual(classify_command('echo ${#x}'), Classification('unknown', ('unsupported-syntax',)))

    def test_nested_parameter(self) -> None:
        self.assertEqual(classify_command('echo ${x:-$(date)}'), Classification('unknown', ('unsupported-syntax',)))

    def test_nested_command(self) -> None:
        self.assertEqual(classify_command('echo $(echo $HOME)'), Classification('unknown', ('unsupported-syntax',)))

    def test_comment(self) -> None:
        self.assertEqual(classify_command('echo foo #bar'), Classification('unknown', ('unsupported-syntax',)))

    def test_quoted_exclamation(self) -> None:
        self.assertEqual(classify_command('echo "!x"'), Classification('unknown', ('unsupported-syntax',)))

    def test_quoted_backslash(self) -> None:
        self.assertEqual(classify_command('echo "a\\b"'), Classification('unknown', ('unsupported-syntax',)))

    def test_non_ascii_brace(self) -> None:
        self.assertEqual(classify_command('echo {1..٣}'), Classification('unknown', ('unsupported-syntax',)))

    def test_incomplete_command(self) -> None:
        self.assertEqual(classify_command('echo $(ls'), Classification('unknown', ('unsupported-syntax',)))

    def test_incomplete_parameter(self) -> None:
        self.assertEqual(classify_command('echo ${x'), Classification('unknown', ('unsupported-syntax',)))

    def test_prior_expansion(self) -> None:
        self.assertEqual(classify_command('echo * ~'), Classification('unknown', ('unsupported-syntax',)))

    def test_delete_character(self) -> None:
        self.assertEqual(classify_command('echo \x7f'), Classification('unknown', ('unsupported-syntax',)))

    def test_unicode_separator(self) -> None:
        self.assertEqual(classify_command('echo \u2028'), Classification('unknown', ('unsupported-syntax',)))

    def test_escaped_tab(self) -> None:
        self.assertEqual(classify_command('echo \\\t'), Classification('unknown', ('unsupported-syntax',)))

    def test_unterminated_single_quote(self) -> None:
        self.assertEqual(classify_command("echo 'abc"), Classification('unknown', ('unterminated-quote',)))

    def test_unterminated_double_quote(self) -> None:
        self.assertEqual(classify_command('echo "abc'), Classification('unknown', ('unterminated-quote',)))

    def test_unterminated_escape(self) -> None:
        self.assertEqual(classify_command('echo abc\\'), Classification('unknown', ('unterminated-escape',)))

    def test_decision_table(self) -> None:
        path = Path(__file__).parent.parent / 'samples' / 'pr-30338-table.json'
        rows = json.loads(path.read_text(encoding='utf-8'))
        for row in rows:
            with self.subTest(command=row['command']):
                result = classify_command(row['command'])
                if row['verdict'] == 'literal':
                    self.assertEqual(result.verdict, 'literal')
                else:
                    self.assertNotEqual(result.verdict, 'literal')


class CliTests(unittest.TestCase):
    def test_pipe_receives_verdict_before_input_closes(self) -> None:
        process = subprocess.Popen([sys.executable, '-B', '-m', 'shell_expansion_check.cli'], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            process.stdin.write(b'hello\n')
            process.stdin.flush()
            self.assertTrue(select.select([process.stdout], [], [], 3)[0])
            self.assertEqual(process.stdout.readline(), b'1: literal: none\n')
        finally:
            process.stdin.close()
            process.wait(timeout=3)
            process.stdout.close()
            process.stderr.close()

    def test_bounded_streaming_and_long_line_recovery(self) -> None:
        class BoundedInput(io.BytesIO):
            def read(self, size: int = -1) -> bytes:
                if size < 0 or size > 4096:
                    raise AssertionError('unbounded read')
                return super().read(size)
            def read1(self, size: int = -1) -> bytes:
                return self.read(size)
        output, errors = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            status = cli.main([], BoundedInput(b'a' * 100000 + b'\nhello\n'))
        self.assertEqual(status, 1)
        self.assertEqual(output.getvalue(), '1: unknown: unsupported-syntax\n2: literal: none\nSummary: 1 literal, 0 expands, 1 unknown\n')
        self.assertEqual(errors.getvalue(), '')

    def test_stream_line_limit_and_crlf_boundary(self) -> None:
        data = b'a' * 4096 + b'\r\n' + b'a' * 4097 + b'\r\n'
        self.assertEqual(self.run_cli(data), (1, '1: literal: none\n2: unknown: unsupported-syntax\nSummary: 1 literal, 0 expands, 1 unknown\n', ''))
    def run_cli(self, data: bytes, args: list[str] | None = None) -> tuple[int, str, str]:
        output, errors = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            status = cli.main(args if args is not None else [], io.BytesIO(data))
        return status, output.getvalue(), errors.getvalue()

    def test_lines_and_crlf(self) -> None:
        self.assertEqual(self.run_cli(b'a\r\nb\n'), (0, '1: literal: none\n2: literal: none\nSummary: 2 literal, 0 expands, 0 unknown\n', ''))

    def test_empty_input_has_no_command_lines(self) -> None:
        self.assertEqual(self.run_cli(b''), (0, 'Summary: 0 literal, 0 expands, 0 unknown\n', ''))
        self.assertEqual(self.run_cli(b'\n'), (0, '1: literal: none\nSummary: 1 literal, 0 expands, 0 unknown\n', ''))

    def test_other_line_terminators_and_invalid_utf8(self) -> None:
        for data in [b'echo x\vecho y', b'echo \xff', b'echo x\fecho y', 'echo \u0085\u2028'.encode()]:
            with self.subTest(data=data):
                self.assertEqual(self.run_cli(data), (1, '1: unknown: unsupported-syntax\nSummary: 0 literal, 0 expands, 1 unknown\n', ''))

    def test_mixed_and_nested(self) -> None:
        status, output, errors = self.run_cli(b'echo *\nls\n' + b'$(' * 1000)
        self.assertEqual((status, errors), (1, ''))
        self.assertEqual(output, '1: expands: unquoted-glob\n2: literal: none\n3: unknown: unsupported-syntax\nSummary: 1 literal, 1 expands, 1 unknown\n')

    def test_thousand_nested_substitutions(self) -> None:
        self.assertEqual(self.run_cli(b'$(' * 1000), (1, '1: unknown: unsupported-syntax\nSummary: 0 literal, 0 expands, 1 unknown\n', ''))

    def test_errors(self) -> None:
        for args in [['--bad'], ['a', 'b'], ['missing-file-for-shell-expansion-check'], ['.']]:
            with self.subTest(args=args):
                status, output, errors = self.run_cli(b'', args)
                self.assertEqual((status, output), (2, ''))
                self.assertTrue(errors)

    def test_text_input_and_unexpected_classifier_error(self) -> None:
        output = io.StringIO()
        with contextlib.redirect_stdout(output), patch.object(cli, 'classify_command', side_effect=RuntimeError):
            status = cli.main(['-'], io.StringIO('hello'))
        self.assertEqual(status, 1)
        self.assertEqual(output.getvalue(), '1: unknown: unsupported-syntax\nSummary: 0 literal, 0 expands, 1 unknown\n')


if __name__ == '__main__':
    unittest.main()
