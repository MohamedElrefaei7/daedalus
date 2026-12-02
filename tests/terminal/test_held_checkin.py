"""Commit 15 Part A: a check-in held by Stop (or declined, as idle shutdown and cancel do) is still an open
question. Resuming asks it again, with no model call, and nothing finishes without an answer."""

from __future__ import annotations

from test_baselines import FIX_X, PYPROJECT_EDIT
from test_loop import UI, Runner, goal, make_loop, proj, pytest_out, turn  # noqa: F401  (proj is a fixture)


class Declines(UI):
    """Nobody answers: the front end raises EOFError, which is what idle shutdown and cancel deliver."""

    def checkin(self, info):
        self.checkins.append(info)
        raise EOFError


def held(w, fake, first_ui):
    """A goal whose one iteration edits pyproject.toml and passes its check, held at the config check-in."""
    goal(w, max_iterations=3, checkin_every=10)
    fake.responses += [*turn(PYPROJECT_EDIT, FIX_X, done="testpaths")]
    state = make_loop(w, fake, first_ui, Runner(pytest_out(passed=1, failed=1), pytest_out(passed=2))).start("hello")
    assert len(first_ui.checkins) == 1 and not state["done"]
    return state


def test_a_held_config_check_in_is_asked_again_on_resume(proj, fake) -> None:
    """Bite target: restore finish-on-resume, and the resume finishes as done with nobody asked."""
    held(proj, fake, UI(("stop", None)))
    calls = len(fake.bodies())
    ui = UI(("stop", None))
    again = make_loop(proj, fake, ui, Runner()).resume()
    assert len(ui.checkins) == 1, "the held check-in was asked again"
    info = ui.checkins[0]
    assert info.config_changed == ["pyproject.toml"] and "+testpaths" in info.net_config_diff, "the same net diff"
    assert len(fake.bodies()) == calls, "no model call to ask it again"
    assert not again["done"]


def test_stop_resume_continue_is_done(proj, fake) -> None:
    held(proj, fake, UI(("stop", None)))
    ui = UI(("continue", None))
    again = make_loop(proj, fake, ui, Runner()).resume()
    assert len(ui.checkins) == 1
    assert again["done"] and again["stop_reason"] == "done" and len(again["iterations"]) == 1


def test_stop_resume_stop_is_still_held(proj, fake) -> None:
    held(proj, fake, UI(("stop", None)))
    again = make_loop(proj, fake, UI(("stop", None)), Runner()).resume()
    assert (again["status"], again["stop_reason"], again["done"]) == ("stopped", "stopped at a check-in", False)
    third = make_loop(proj, fake, UI(("continue", None)), Runner()).resume()
    assert third["done"], "still held after the second Stop, so a third resume asks again"


def test_a_declined_check_in_is_asked_again_never_done(proj, fake) -> None:
    """Idle shutdown or cancel declines (EOFError): the run pauses at the check-in. Resume asks again; another
    decline pauses it again; only Continue finishes it."""
    first = held(proj, fake, Declines())
    assert (first["status"], first["pause"]) == ("paused", "checkin")
    again = make_loop(proj, fake, Declines(), Runner()).resume()
    assert (again["status"], again["pause"], again["done"]) == ("paused", "checkin", False)
    done = make_loop(proj, fake, UI(("continue", None)), Runner()).resume()
    assert done["done"]


def test_redirect_at_a_held_check_in_runs_an_iteration_with_the_guidance(proj, fake) -> None:
    held(proj, fake, UI(("stop", None)))
    fake.responses += [*turn(done="kept testpaths as asked")]
    ui = UI(("redirect", "keep testpaths exactly as it is"))
    again = make_loop(proj, fake, ui, Runner(pytest_out(passed=2))).resume()
    assert len(again["iterations"]) == 2 and again["done"]
    asked = [m["content"] for m in fake.bodies()[-1]["messages"] if m.get("role") == "user"]
    assert any("keep testpaths exactly as it is" in a for a in asked)
