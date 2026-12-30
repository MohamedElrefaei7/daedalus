"""A project's checks (commit 26a): which there can be, and what a report by test name says. The reports are real ones, shortened."""

from __future__ import annotations

import pytest

from daedalus.core import checks, goals, needs, weblinks
from daedalus.sandbox.config import ProjectConfig

ALLOW = ("pytest", "vitest", "node", "jest", "eslint")
ONE = {"name": "The page's tests", "kind": "test", "run": "vitest run"}
VITEST, NODE = (checks.parse([{**ONE, "run": r}], ALLOW)[0] for r in ("vitest run", "node --test"))

NODE_XML = """<?xml version="1.0" encoding="utf-8"?>
<testsuites>
	<testcase name="web/broken.test.js" time="0.07" classname="test" file="/copy/web/broken.test.js" failure="test failed">
		<failure type="testCodeFailure" message="test failed">[Error: test failed]</failure>
	</testcase>
	<testcase name="adds two" time="0.0007" classname="test" file="/copy/web/good.test.js"/>
	<testsuite name="a group" tests="2" skipped="1">
		<testcase name="has one" time="0.00007" classname="test" file="/copy/web/good.test.js"/>
		<testcase name="later" time="0.00005" classname="test" file="/copy/web/good.test.js"><skipped type="skipped" message="true"/></testcase>
	</testsuite>
	<testcase name="fails" time="0.0001" classname="test" file="/copy/web/good.test.js" failure="it was 3"><failure type="testCodeFailure" message="it was 3">at good.test.js:5</failure></testcase>
	<!-- tests 5 -->
</testsuites>"""
VITEST_XML = """<?xml version="1.0" encoding="UTF-8" ?>
<testsuites name="vitest tests" tests="5" failures="2" errors="0">
    <testsuite name="web/broken.test.js" tests="1" failures="1"><testcase classname="web/broken.test.js" name="web/broken.test.js" time="0"><failure message="Failed to parse source" type="Error">x</failure></testcase></testsuite>
    <testsuite name="web/good.test.js" tests="4" failures="1" skipped="1">
        <testcase classname="web/good.test.js" name="adds two" time="0.0008"></testcase>
        <testcase classname="web/good.test.js" name="a group &gt; has one" time="0.00005"></testcase>
        <testcase classname="web/good.test.js" name="a group &gt; later" time="0"><skipped/></testcase>
        <testcase classname="web/good.test.js" name="fails" time="0.001"><failure message="it was 3" type="Error">at good.test.js:5</failure></testcase>
    </testsuite>
</testsuites>"""
GOOD, BROKEN = "web/good.test.js", "web/broken.test.js"
BOTH = pytest.mark.parametrize("xml", [NODE_XML, VITEST_XML], ids=["node", "vitest"])


@BOTH
def test_both_runners_reports_say_the_same(xml) -> None:
    r = checks.read(xml, "/copy", [GOOD, BROKEN])
    assert r.passed == [f"{GOOD}::adds two", f"{GOOD}::a group > has one"] and r.skipped == [f"{GOOD}::a group > later"]
    assert list(r.failed) == [f"{GOOD}::fails"] and list(r.unloaded) == [BROKEN]


def how(xml: str, code: int, *wanted: str) -> str:
    return goals.classify_run(*checks.said(checks.read(xml, "/copy", [GOOD, BROKEN]), code, wanted, ""))


@BOTH
def test_a_file_that_cant_be_loaded_is_never_a_failing_test(xml) -> None:
    """★ Break 26a/2 target."""
    assert how(xml, 1, BROKEN) == "error" and how(xml, 1, f"{BROKEN}::never") == "error"
    assert how(xml, 1, f"{GOOD}::fails") == "red" and how(xml, 1, f"{GOOD}::adds two") == "pass" and how(xml, 1, f"{GOOD}::gone") == "absent"
    assert how(xml, 1, f"{GOOD}::a group") == "pass", "a whole group"


@BOTH
def test_a_whole_run_with_a_broken_file_fails(xml) -> None:
    code, out = checks.said(checks.read(xml, "/copy", [GOOD, BROKEN]), 1, (), "")
    assert code == 1 and f"ERROR {BROKEN} - it couldn't be loaded" in out and "1 failed, 2 passed, 1 skipped, 1 error in" in out


def test_no_report_and_a_file_it_doesnt_mention_are_no_pass() -> None:
    assert checks.said(None, 0, (), "ok")[0] != 0, "it ended well, and nothing says which tests ran"
    empty = checks.read("<testsuites/>", "/copy", [GOOD])
    assert empty.unloaded and checks.said(empty, 0, (), "")[0] == 1
    for bad in ("", "<oops", '<!DOCTYPE x [<!ENTITY a "b">]><testsuites/>'):
        assert checks.read(bad, "/copy", [GOOD]) is None
    code, out = checks.said(checks.read('<testsuites><testcase name="a" file="/copy/web/good.test.js"/></testsuites>', "/copy", [GOOD]), 7, (), "unhandled rejection")
    assert code == 1 and "unhandled rejection" in out, "every test passed, and the command itself failed"


def test_two_tests_of_one_name_both_count() -> None:
    xml = '<testsuites><testsuite name="web/good.test.js"><testcase name="a"/><testcase name="a"><failure message="x"/></testcase></testsuite></testsuites>'
    r = checks.read(xml, "/copy", [GOOD])
    assert r.passed == [f"{GOOD}::a"] and list(r.failed) == [f"{GOOD}::a (2)"]


@pytest.mark.parametrize(("table", "why"), [
    ({**ONE, "run": "jest"}, "can't be a test check"), ({**ONE, "run": "vitest"}, "must start with `vitest run`"), ({**ONE, "run": "node web/x.js"}, "must start with `node --test`"),
    ({**ONE, "run": "curl x"}, "sandbox.allow"), ({**ONE, "run": "./x"}, "one command"), ({**ONE, "kind": "smoke"}, "kind"), ({**ONE, "name": ""}, "name"), ({**ONE, "runs": 1}, "unknown key"),
    ({**ONE, "covers": []}, "covers"), ({**ONE, "run": "pytest"}, "a check already"), ({**ONE, "run": "jest --out={report}"}, "covers must say"), ({**ONE, "kind": "lint", "run": "vitest run"}, "run")])
def test_what_cant_be_a_check_says_why(table, why) -> None:
    """★ One that can't name its tests can't be a test check: "it failed first" couldn't be shown."""
    with pytest.raises(checks.CheckError, match=why.replace(".", r"\.")):
        checks.parse([table], ALLOW)


def test_another_tool_that_writes_the_report_can_be_one() -> None:
    (c,) = checks.parse([{**ONE, "run": "jest --out={report}", "covers": ["web/**/*.js"]}], ALLOW)
    assert c.covers_file("web/a.js") and not c.covers_file("src/a.js")


def test_the_command_asks_for_the_report_on_the_named_files(tmp_path) -> None:
    (tmp_path / "web").mkdir()
    for p in (tmp_path / GOOD, tmp_path / "vault/x.test.js", tmp_path / "node_modules/a/y.test.js"):
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("")
    assert checks.command(["vitest", "run"], VITEST, tmp_path) == ["vitest", "run", "--reporter=junit", "--outputFile={report}", GOOD]
    assert checks.command(["node", "--test", f"{GOOD}::a", f"{GOOD}::b"], NODE, tmp_path)[-1:] == [GOOD]
    assert checks.running([f"{GOOD}::a"], [VITEST]) == ["vitest", "run", f"{GOOD}::a"] and checks.running([GOOD, "tests/test_x.py"], [checks.PYTHON_TESTS, VITEST]) is None


def test_what_no_check_covers() -> None:
    """★ Break 26a/4 target."""
    every = (checks.PYTHON_TESTS, VITEST)
    assert checks.unchecked(["src/a.py", "web/a.js", "web/a.css", "web/a.html", "tests/test_a.py", GOOD], every) == ["web/a.css", "web/a.html"]
    assert checks.unchecked(["web/a.js"], every[:1]) == ["web/a.js"]


# What a plan brings ---------------------------------------------------------------------------------------------------------------------

PACK = {"name": "vitest", "for": "A tool for testing the page", "from": "npm"}


@pytest.mark.parametrize("name", ["https://evil.example/x.tgz", "../x", "git+ssh://x", "file:x", "--registry=x", "x y", "", "x@latest", "github:a/b"])
def test_only_a_name_on_the_package_site_is_a_package(name) -> None:
    assert needs.package_problem(name, "npm") and needs.problems({"packages": [{**PACK, "name": name}]}, None)
    assert name in ("",) or needs.package_problem(name, "python")


def test_packages_and_checks_are_checked_together() -> None:
    config = ProjectConfig(("pytest",))
    ok = {"packages": [PACK], "checks": [ONE]}
    assert needs.problems(ok, config) == [] and not needs.problems({}, None)
    then = needs.with_plan(config, needs.of(ok))
    assert then.allow == ("pytest", "vitest") and [c.name for c in then.tests] == ["The Python tests", "The page's tests"]
    assert "twice" in needs.problems({"packages": [PACK, {**PACK, "name": "vitest@4.0.0"}]}, None)[0]
    assert "as Mohamed would" in needs.problems({"packages": [{**PACK, "for": "devDependency for `npm test`"}]}, None)[0]
    first = needs.with_plan(None, needs.of({"packages": [{"name": "pytest", "for": "A tool for testing", "from": "python"}]}))
    assert first.allow == ("pytest",) and first.has_python and first.tests == (checks.PYTHON_TESTS,)


# What a web file uses ------------------------------------------------------------------------------------------------------------------------

FILES = {"web/index.html": '<link rel="stylesheet" href="css/site.css"><script type="module" src="/main.ts"></script><!-- <script src="old.js"></script> --><a href="https://x.example/a.js">x</a><img src="logo.svg?v=2">',
         "web/main.ts": 'import { a } from "./lib/a.js";\nimport "./side.js"\nimport React from "react"; // import x from "./nope.js"\nconst b = await import("./lazy.jsx");\nexport * from "./lib";\n',
         "web/css/site.css": '@import "./base.css";\nbody { background: url("../logo.svg") }\n', "web/css/base.css": "", "web/lib/a.ts": "", "web/lib/index.ts": "", "web/side.js": "const u = './old.js';",
         "web/lazy.jsx": "", "web/logo.svg": "", "web/old.js": "", "web/nope.js": "", "src/a.py": ""}


def test_a_page_and_a_script_are_linked_to_what_they_use(tmp_path) -> None:
    for name, text in FILES.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text)
    assert weblinks.all_of(tmp_path, FILES) == {"web/index.html": weblinks.of("web/index.html", FILES["web/index.html"], FILES),
                                                "web/main.ts": ["web/lib/a.ts", "web/side.js", "web/lazy.jsx", "web/lib/index.ts"],
                                                "web/css/site.css": ["web/css/base.css", "web/logo.svg"]}
    assert sorted(weblinks.of("web/index.html", FILES["web/index.html"], FILES)) == ["web/css/site.css", "web/logo.svg", "web/main.ts"]
    assert weblinks.of_a_page(tmp_path, FILES) == set(FILES) - {"web/old.js", "web/nope.js", "src/a.py"}
