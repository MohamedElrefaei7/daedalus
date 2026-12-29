---
type: plan
status: accepted
created: 2026-12-27
related:
  - "[[interface-a-new-entry-point-python-m-scratch2]]"
  - "[[decisions/interface-cli-lives-in-src-scratch2-mathx-py-as]]"
  - "[[decisions/interface-cli-parses-each-operand-as-int-when-it]]"
  - "[[decisions/interface-mathx-div-a-b-prints-str-divide-a-b]]"
  - "[[decisions/interface-add-a-subtract-subcommand-to-the-mathx]]"
shared_refs:
  - "[[practices/red-test-first]]"
  - "[[practices/one-commit-one-change]]"
project_refs: []
source: claude
asked:
  - Create a small cli-based calculator. Should handle addition, subtraction, multiplication, and division.
title: Add a small calculator you type sums into
summary: You can type a sum like 2 + 3 on the command line and get the answer, for all four operations.
decisions:
  - category: interface
    choice: "A new entry point, `python -m scratch2.cli_calc A OP B`, in src/scratch2/cli_calc.py as main(argv: list[str] | None = None) -> int, takes exactly three arguments: number, operator, number. OP is one of +, -, x, *, /; x and * both multiply. It calls the existing add, subtract, multiply and divide in mathx.py. The mathx subcommands are unchanged."
    basis: new
    consequences: The four operations can be reached in two ways, sharing one implementation. An unquoted * is expanded by the shell, so x is the form shown in the help. Longer expressions would need a new decision.
    note: "[[interface-a-new-entry-point-python-m-scratch2]]"
  - category: interface
    choice: Operands are parsed by the existing _number (int if valid, else float) and the result is printed with str() on one line. Invalid operands or operators exit 2 through argparse.
    basis: "[[decisions/interface-cli-parses-each-operand-as-int-when-it]]"
  - category: interface
    choice: "Dividing by 0 or 0.0 prints `mathx: error: division by zero` on stderr, nothing on stdout, and exits 1."
    basis: "[[decisions/interface-mathx-div-a-b-prints-str-divide-a-b]]"
tasks:
  - id: t1
    agent: tests
    after: []
    goal: red
    summary: "Write failing tests for the calc entry point: four operations, negatives and decimals, division by zero, bad input, help and module invocation."
    adds: Checks for the new calculator
    files:
      - tests/test_cli_calc.py
    red_test:
      - tests/test_cli_calc.py::test_each_operator_prints_the_result
      - tests/test_cli_calc.py::test_negative_and_decimal_operands
      - tests/test_cli_calc.py::test_division_by_zero_reports_error_and_returns_1
      - tests/test_cli_calc.py::test_bad_input_exits_2
      - tests/test_cli_calc.py::test_help_shows_an_example
      - tests/test_cli_calc.py::test_module_invocation_prints_the_result
    red_test_note: All fail because scratch2.cli_calc does not exist. Import main inside a helper called by each test, so each test fails on its own rather than at collection. The exact cases are in the plan body.
    done_when: pytest -q tests/test_cli_calc.py
    max_iterations: 3
    budget_usd: 0.5
  - id: t2
    agent: cli
    after:
      - t1
    goal: green
    summary: "Add src/scratch2/cli_calc.py: an argparse main() taking number, operator, number, and calling the existing mathx functions."
    adds: A calculator for sums like 2 + 3
    files:
      - src/scratch2/cli_calc.py
    red_test:
      - tests/test_cli_calc.py::test_each_operator_prints_the_result
      - tests/test_cli_calc.py::test_negative_and_decimal_operands
      - tests/test_cli_calc.py::test_division_by_zero_reports_error_and_returns_1
      - tests/test_cli_calc.py::test_bad_input_exits_2
      - tests/test_cli_calc.py::test_help_shows_an_example
      - tests/test_cli_calc.py::test_module_invocation_prints_the_result
    done_when: pytest -q
    max_iterations: 4
    budget_usd: 0.5
    protected:
      - tests/test_cli_calc.py
      - src/scratch2/mathx.py
choices:
  - decision: 1
    question: Adding, subtracting, multiplying and dividing already work as word commands. What's next?
    options:
      - name: A new calculator for sums like 2 + 3
        good: You write the sum the way you'd write it on paper.
        but: There are two ways to do the same four sums. Multiply is typed as x, or as * in quotes.
        changes_tasks: false
      - name: A calculator that stays open and asks for sums
        good: You can do many sums in a row without starting it again.
        but: It's more to build, and harder to use from a script.
        changes_tasks: true
      - name: Keep the word commands you have
        good: "There's nothing new to build: add 2 3 and the other three already work."
        but: You type words instead of signs, and nothing explains the commands yet.
        changes_tasks: true
    suggested:
      why: All four operations already work there as word commands, so typing a sum with signs is what would be new.
      basis: file:src/scratch2/mathx.py
leaves_alone: The existing word commands, such as add 2 3, keep working exactly as they do now.
not_included:
  - Sums with more than two numbers, or with brackets
  - "A short command name to install: it's started through Python, like the spread command"
  - "A written guide: the calculator's own help shows an example"
context_used:
  - path: src/scratch2/mathx.py
    in_set: true
    reason: Already holds add, subtract, multiply, divide plus a full argparse CLI (add, subtract, mul, div, and more) — the feature Mohamed describes appears to exist here already.
  - path: tests/test_cli.py
    in_set: true
    reason: Existing CLI tests for add/subtract/mul/div, including div-by-zero exit code and stderr message.
  - path: tests/test_multiply.py
    in_set: true
    reason: Existing unit tests for multiply().
  - path: tests/test_divide.py
    in_set: true
    reason: Existing unit tests for divide(), including division by zero.
  - path: README.md
    in_set: true
    reason: Only documents spread; mathx is not documented anywhere in README or docs/.
  - note: scratch2:decisions/interface-cli-lives-in-src-scratch2-mathx-py-as.md
    in_set: true
    reason: "The accepted shape of the CLI: mathx.py, main(argv)->int, argparse subcommands, no new dependency."
  - note: scratch2:decisions/interface-cli-parses-each-operand-as-int-when-it.md
    in_set: true
    reason: How operands are parsed and results printed (int if valid int else float, str(result)).
  - note: scratch2:decisions/interface-mathx-div-a-b-prints-str-divide-a-b.md
    in_set: true
    reason: "Agreed division-by-zero behaviour: stderr message, exit 1, exit 2 reserved for argparse."
  - note: scratch2:decisions/interface-add-a-subtract-subcommand-to-the-mathx.md
    in_set: true
    reason: Precedent for subcommand naming and negative operands.
  - note: shared:practices/red-test-first.md
    in_set: true
    reason: Accepted practice applying to any code change in this project.
  - note: shared:practices/one-commit-one-change.md
    in_set: true
    reason: Accepted practice applying to any code change in this project.
  - path: pyproject.toml
    in_set: false
    reason: To see whether any command is installed and how the package is run
  - path: src/scratch2/cli_spread.py
    in_set: false
    reason: To follow the pattern of the existing separate command
  - path: src/scratch2/parsing.py
    in_set: false
    reason: To see if number parsing can be reused
  - path: src/scratch2/cli_format.py
    in_set: false
    reason: To see if output and error formatting can be reused
  - path: tests/test_cli_module.py
    in_set: false
    reason: To see how running a command as a module is tested
  - path: tests/test_docs_spread.py
    in_set: false
    reason: To see how docs are tested, so a calculator page fits
  - path: docs/spread.md
    in_set: false
    reason: To match the style of the existing usage page
  - path: tests/test_docstrings.py
    in_set: false
    reason: To see what rules new functions must meet
spec: "[[mathx-cli-spec]]"
---

# Add a small calculator you type sums into

You can type a sum like 2 + 3 on the command line and get the answer, for all four operations.

## Context and non-obvious decisions

All four operations Mohamed names already work in `src/scratch2/mathx.py`, as `add`, `subtract`, `mul` and `div`. Nothing in his words or the accepted decisions says whether he wants a different front end, so that is decision 1 and his to choose. The tasks build the first option.

**Shape.** `src/scratch2/cli_calc.py` is a separate module, like `cli_spread.py`, with `main(argv: list[str] | None = None) -> int` and the usual `raise SystemExit(main())` guard. It uses `argparse` with three positionals: `a` and `b` with `type=_number` (imported from `scratch2.mathx`), and an operator restricted by `choices`. It maps operators to the existing functions and has no arithmetic of its own. No dependency is added.

**Program name.** Use `prog="mathx"`, as `cli_spread.py` does, so errors keep the agreed `mathx: error: ...` form. Because the usage line then doesn't show how to start it, the help carries an example containing `python -m scratch2.cli_calc 2 + 3` and says that `x` multiplies, or `*` in quotes. Use a raw description formatter so the example isn't wrapped.

**Multiplication.** Shells expand a bare `*` into file names, so `x` is accepted as well.

**Test cases**

- Each operator, returning 0: `2 + 3` prints `5`; `5 - 3` prints `2`; `4 x 5` and `4 * 5` print `20`; `6 / 3` prints `2.0`.
- Negatives and decimals: `-3 + 5` prints `2`; `5 - -3` prints `8`; `-2.5 x 2` prints `-5.0`.
- Division by zero, with `0` and `0.0`: returns 1, stdout is empty, stderr is exactly `mathx: error: division by zero` and a newline.
- Bad input raises `SystemExit` with code 2: `2 + abc`, `2 ^ 3`, `2 +`, and `2 + 3 + 4`.
- `--help` exits 0 and its output contains `python -m scratch2.cli_calc 2 + 3`.
- Module invocation runs in a subprocess with `PYTHONPATH` set to `src`, as `tests/test_cli_module.py` does: `2 + 3` exits 0 and prints `5`; `1 / 0` exits 1 with no traceback.

Negative operands in scientific notation, such as `-1e3`, stay out of scope, as already decided for `subtract`.
