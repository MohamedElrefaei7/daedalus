---
type: plan
status: accepted
created: 2026-12-27
related:
  - "[[interface-python-m-scratch2-cli-calc-with-no]]"
  - "[[decisions/interface-cli-lives-in-src-scratch2-mathx-py-as]]"
  - "[[decisions/interface-cli-parses-each-operand-as-int-when-it]]"
  - "[[decisions/interface-mathx-div-a-b-prints-str-divide-a-b]]"
  - "[[decisions/interface-add-a-subtract-subcommand-to-the-mathx]]"
shared_refs:
  - "[[practices/red-test-first]]"
  - "[[practices/one-commit-one-change]]"
project_refs: []
source: claude
supersedes: "[[calc-command-v1]]"
asked:
  - Create a small cli-based calculator. Should handle addition, subtraction, multiplication, and division.
  - Visualize the interface, make it like an actual calculator.
title: Add a calculator with a display and buttons in the terminal
summary: You open a calculator with a display and buttons in your terminal, and press them by keyboard or mouse.
decisions:
  - category: interface
    choice: "`python -m scratch2.cli_calc` with no arguments opens a full-screen calculator in the terminal, drawn with stdlib curses from src/scratch2/cli_keypad.py: a display above a 4 by 5 grid of buttons, pressed by keyboard or mouse. It works like a pocket calculator: left to right in the order pressed, with errors shown in the display while it stays open. This replaces the 'exactly three arguments' part of the earlier cli_calc decision: no arguments is now valid too. No new dependency."
    basis: new
    consequences: 2 + 3 x 4 = gives 20. With no arguments and no terminal (for example in a pipe), it exits 2 with a usage error. curses isn't in Python's standard Windows build.
    note: "[[interface-python-m-scratch2-cli-calc-with-no]]"
  - category: interface
    choice: "`python -m scratch2.cli_calc A OP B` still prints one answer and exits, with OP one of +, -, x, *, /. It calls the existing functions in mathx.py; the mathx subcommands are unchanged."
    basis: "[[decisions/interface-a-new-entry-point-python-m-scratch2]]"
  - category: interface
    choice: Numbers are parsed by the existing _number (int if valid, else float) and answers are shown with str(). In the one-line form, invalid operands or operators exit 2 through argparse.
    basis: "[[decisions/interface-cli-parses-each-operand-as-int-when-it]]"
  - category: interface
    choice: "In the one-line form, dividing by 0 or 0.0 prints `mathx: error: division by zero` on stderr, nothing on stdout, and exits 1."
    basis: "[[decisions/interface-mathx-div-a-b-prints-str-divide-a-b]]"
tasks:
  - id: t1
    agent: tests
    after: []
    goal: red
    summary: Write failing tests for the on-screen calculator (buttons, drawing, mouse and keyboard loop) and for the cli_calc entry point, using the names and cases in the plan body.
    adds: Checks for the calculator and its buttons
    files:
      - tests/test_cli_keypad.py
      - tests/test_cli_calc.py
    red_test:
      - tests/test_cli_keypad.py::test_buttons_work_out_each_operation
      - tests/test_cli_keypad.py::test_sums_chain_in_the_order_pressed
      - tests/test_cli_keypad.py::test_editing_buttons
      - tests/test_cli_keypad.py::test_errors_show_in_the_display_and_clear
      - tests/test_cli_keypad.py::test_long_numbers_fit_the_display
      - tests/test_cli_keypad.py::test_render_draws_the_display_and_every_button
      - tests/test_cli_keypad.py::test_button_at_finds_the_clicked_button
      - tests/test_cli_keypad.py::test_run_handles_keys_and_quits
      - tests/test_cli_keypad.py::test_run_handles_mouse_clicks
      - tests/test_cli_keypad.py::test_run_asks_for_a_bigger_window
      - tests/test_cli_calc.py::test_each_operator_prints_the_result
      - tests/test_cli_calc.py::test_negative_and_decimal_operands
      - tests/test_cli_calc.py::test_division_by_zero_reports_error_and_returns_1
      - tests/test_cli_calc.py::test_bad_input_exits_2
      - tests/test_cli_calc.py::test_help_shows_how_to_start_it
      - tests/test_cli_calc.py::test_module_invocation_prints_the_result
      - tests/test_cli_calc.py::test_no_arguments_opens_the_calculator
      - tests/test_cli_calc.py::test_no_arguments_without_a_terminal_exits_2
    red_test_note: All fail because scratch2.cli_keypad and scratch2.cli_calc do not exist. Import each module inside a helper called by each test, so each test fails on its own rather than at collection. Use a fake screen object; do not open a real terminal.
    done_when: pytest -q tests/test_cli_keypad.py tests/test_cli_calc.py
    max_iterations: 4
    budget_usd: 0.8
  - id: t2
    agent: cli
    after:
      - t1
    goal: green
    summary: "Add src/scratch2/cli_keypad.py: the calculator's button logic, its drawing, and a curses loop for keyboard and mouse, calling the existing mathx functions."
    adds: A calculator with a display and buttons
    files:
      - src/scratch2/cli_keypad.py
    red_test:
      - tests/test_cli_keypad.py::test_buttons_work_out_each_operation
      - tests/test_cli_keypad.py::test_sums_chain_in_the_order_pressed
      - tests/test_cli_keypad.py::test_editing_buttons
      - tests/test_cli_keypad.py::test_errors_show_in_the_display_and_clear
      - tests/test_cli_keypad.py::test_long_numbers_fit_the_display
      - tests/test_cli_keypad.py::test_render_draws_the_display_and_every_button
      - tests/test_cli_keypad.py::test_button_at_finds_the_clicked_button
      - tests/test_cli_keypad.py::test_run_handles_keys_and_quits
      - tests/test_cli_keypad.py::test_run_handles_mouse_clicks
      - tests/test_cli_keypad.py::test_run_asks_for_a_bigger_window
    done_when: pytest -q tests/test_cli_keypad.py
    max_iterations: 6
    budget_usd: 1
    protected:
      - tests/test_cli_keypad.py
      - tests/test_cli_calc.py
      - src/scratch2/mathx.py
  - id: t3
    agent: cli
    after:
      - t1
      - t2
    goal: green
    summary: "Add src/scratch2/cli_calc.py: no arguments opens the on-screen calculator; number, operator, number prints one answer."
    adds: One command that opens it, or answers a sum like 2 + 3
    files:
      - src/scratch2/cli_calc.py
    red_test:
      - tests/test_cli_calc.py::test_each_operator_prints_the_result
      - tests/test_cli_calc.py::test_negative_and_decimal_operands
      - tests/test_cli_calc.py::test_division_by_zero_reports_error_and_returns_1
      - tests/test_cli_calc.py::test_bad_input_exits_2
      - tests/test_cli_calc.py::test_help_shows_how_to_start_it
      - tests/test_cli_calc.py::test_module_invocation_prints_the_result
      - tests/test_cli_calc.py::test_no_arguments_opens_the_calculator
      - tests/test_cli_calc.py::test_no_arguments_without_a_terminal_exits_2
    done_when: pytest -q
    max_iterations: 4
    budget_usd: 0.5
    protected:
      - tests/test_cli_keypad.py
      - tests/test_cli_calc.py
      - src/scratch2/mathx.py
      - src/scratch2/cli_keypad.py
choices:
  - decision: 1
    question: Where should the calculator with a display and buttons appear?
    options:
      - name: Drawn inside the terminal
        good: It opens where you already are, works with keyboard and mouse, and needs nothing installed.
        but: It's drawn with text characters, so it looks simpler than a desktop calculator.
        changes_tasks: false
      - name: In its own desktop window
        good: It looks the most like a real calculator, with proper buttons to click.
        but: It's no longer a command line calculator, and it may need an extra window toolkit on your computer.
        changes_tasks: true
    suggested:
      why: You first asked for a cli-based calculator, and this keeps it on the command line.
      basis: asked
leaves_alone: The existing word commands, such as add 2 3, keep working exactly as they do now.
not_included:
  - "Brackets, or multiplying before adding: sums are worked out in the order you press the buttons"
  - Memory, percent and square root buttons
  - "A short command name to install: it's started through Python, like the spread command"
  - "A written guide: the calculator's own help explains how to start it and which keys to use"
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

# Add a calculator with a display and buttons in the terminal

You open a calculator with a display and buttons in your terminal, and press them by keyboard or mouse.

## Context and non-obvious decisions

Mohamed asked to "visualize the interface, make it like an actual calculator". The calculator now opens on screen with a display and buttons. Whether that is in the terminal or in a desktop window isn't settled anywhere, so it is decision 1; the tasks build the terminal version.

**Relation to version 1.** Version 1 was built on its own branch and isn't in the checkout read for this plan: `src/scratch2/cli_calc.py` and `tests/test_cli_calc.py` are absent there. This plan therefore creates both again and includes everything version 1 did. It replaces that branch; merging both would conflict.

**Layout.** Plain ASCII, drawn from row 0, column 0. Each button cell is 6 characters wide, so the whole is 29 wide and 15 high:

```text
+---------------------------+
|                       2 + |
|                         3 |
+------+------+------+------+
|  C   | +/-  | DEL  |  /   |
+------+------+------+------+
|  7   |  8   |  9   |  x   |
+------+------+------+------+
|  4   |  5   |  6   |  -   |
+------+------+------+------+
|  1   |  2   |  3   |  +   |
+------+------+------+------+
|  0   |  .   |  =   | OFF  |
+------+------+------+------+
```

The upper display line shows the waiting number and operator, and is blank otherwise. One line of key hints goes below the grid: `Keys: n +/-  c clear  q off`.

**Names in `cli_keypad.py`, shared by tests and code**

- `Keypad`, with `press(label: str) -> None`, and the strings `display` and `pending`. Labels are the button texts above. `OFF` is handled by `run`, not by `press`.
- `render(keypad) -> list[str]`: the lines above, including the hint line.
- `button_at(row: int, col: int) -> str | None`: the label of the clicked cell, or None on borders, the display and outside.
- `run(screen) -> None`: the loop. It uses only `getmaxyx`, `erase`, `addstr`, `refresh` and `getch` on the screen, so a fake screen can drive it.
- `open_keypad() -> int`: calls `curses.wrapper`, hides the cursor where supported, sets the mouse mask to `BUTTON1_PRESSED` with `mouseinterval(0)`, calls `run`, and returns 0. Ctrl-C also closes it cleanly.

**Keyboard.** Digits, `.`, `+`, `-`, `/` and `=` press their own button. `x` and `*` multiply; Enter (10, 13, `KEY_ENTER`) is `=`; Backspace (8, 127, `KEY_BACKSPACE`) is `DEL`; `c`, `n` and `q` are `C`, `+/-` and `OFF`. Letters work in either case. Other keys do nothing.

**Button rules**

- It starts at `0`. A number holds at most 15 digits and one decimal point; further ones are ignored.
- An operator pressed after a complete second number works out the waiting sum first. Two operators in a row: the last one counts.
- `=` without a second number does nothing. After `=`, a digit starts a new sum and an operator continues from the answer.
- `DEL` removes the last typed character, down to `0`, and ignores answers. `+/-` flips a typed number or an answer, and ignores zero or a second number not yet typed. `C` resets everything.
- Arithmetic goes through the existing `mathx` functions. A `ValueError` shows its own message, `division by zero`. An `OverflowError` or a non-finite answer (checked with `math.isfinite`, which itself raises `OverflowError` for huge ints) shows `number too large`. After an error, `C` resets, a digit starts afresh, and other buttons do nothing.
- Answers are shown with `str()`. Only when that is longer than 22 characters is it shown with `.10g`; the exact value is kept for the next step.

**Test cases for the keypad**

- Each operation: `2 + 3 =` shows `5`; `5 - 3 =` shows `2`; `4 x 5 =` shows `20`; `6 / 3 =` shows `2.0`; `1 . 5 + 2 =` shows `3.5`.
- Order: `2 + 3 x 4 =` shows `20`; `2 + x 3 =` shows `6`; after `2 +`, `pending` is `2 +`.
- Editing, errors and long numbers: one case for each rule above, including repeated multiplication until the number is too large.
- Drawing: all lines before the hint are 29 wide, and every label and the current display appear.
- Clicks: the centre of all 20 cells gives its label; a border, the display and a point outside give None.
- Loop: a fake screen feeds `2`, `+`, `3`, Enter, `q`; `5` is drawn and `run` returns. A mouse test does the same with `KEY_MOUSE` and a patched `curses.getmouse`, ending on `OFF`.
- Small window: when the screen is smaller than the drawing, it draws `Window too small` (cut to fit) and keeps waiting; `q` still quits, and a resize redraws.

**The entry point.** `cli_calc.main(argv: list[str] | None = None) -> int` uses `sys.argv[1:]` when `argv` is None. With no arguments it checks `_in_terminal()` (stdin and stdout are both terminals): if true it returns `open_keypad()`, otherwise it calls `parser.error`, which exits 2. Tests patch `_in_terminal` and `open_keypad` in `cli_calc`. With arguments, argparse takes number, operator, number, with `prog="mathx"` as in `cli_spread.py`.

**Test cases for the entry point**

- `2 + 3` prints `5`; `5 - 3` prints `2`; `4 x 5` and `4 * 5` print `20`; `6 / 3` prints `2.0`; each returns 0.
- `-3 + 5` prints `2`; `5 - -3` prints `8`; `-2.5 x 2` prints `-5.0`.
- Division by `0` and `0.0` returns 1, with empty stdout and exactly `mathx: error: division by zero` and a newline on stderr.
- `2 + abc`, `2 ^ 3`, `2 +` and `2 + 3 + 4` exit 2.
- `--help` exits 0 and contains `python -m scratch2.cli_calc`, the example `python -m scratch2.cli_calc 2 + 3`, and the keys. Use a raw description formatter, and say that `*` needs quotes in the shell.
- In a subprocess with `PYTHONPATH` set to `src`, `2 + 3` exits 0 and prints `5`; `1 / 0` exits 1 with no traceback.

**What the tests don't show.** They drive the loop with a fake screen, so they don't prove how it looks or how mouse clicks arrive in a real terminal. After the run, open it once with `PYTHONPATH=src python -m scratch2.cli_calc` and try a sum with keys and one with clicks.
