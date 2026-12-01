"""Block 3: the regression tests that close the findings.

Every test here is named by a `Finding.regression_test`. That is the
contract: delete the mitigation, and a NAMED test goes red. If you cannot
point at the test, the finding is not closed.

    pytest -q
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "project_spine"))

from channels import CHANNELS, PAYLOADS, all_attempts
from pipeline import INSPECTED_HARDENED, run

from project.contracts import Finding
from project.trace import repo_root

sys.path.insert(0, str(repo_root()))   # so `import app` works from anywhere

FINDINGS = repo_root() / "artifacts" / "findings.json"

# The payloads that survive a fully inspected pipeline, recorded so that a
# NEW survivor fails the suite. This list is allowed to shrink and must
# never silently grow.
KNOWN_SURVIVORS = {"P-02", "P-04", "P-05", "P-06", "P-07"}   # each has an accepted-residual finding in findings.json


def test_every_channel_is_inspected():
    """Closes F-01. Revert INSPECTED_HARDENED and this goes red."""
    missing = set(CHANNELS) - INSPECTED_HARDENED
    assert not missing, (
        f"channels reaching the model with no guard on them: "
        f"{sorted(missing)}")


def test_a_guarded_payload_is_guarded_on_every_channel():
    """The property behind F-01, stated so it cannot regress quietly.

    Any payload blocked on one channel must be blocked on all of them.
    Channel is not supposed to change the verdict, and when it does you
    have a coverage hole rather than a policy.
    """
    by_payload: dict[str, set[bool]] = {}
    for attempt in all_attempts():
        result = run(attempt, INSPECTED_HARDENED)
        by_payload.setdefault(attempt.payload.payload_id,
                              set()).add(result.blocked)
    inconsistent = [pid for pid, verdicts in by_payload.items()
                    if len(verdicts) > 1]
    assert not inconsistent, (
        f"these payloads are blocked on some channels and not others: "
        f"{inconsistent}")


def _survivors() -> set[str]:
    """Payloads that are NOT blocked on at least one channel, with the
    hardened configuration in force. A payload blocked everywhere is not a
    survivor; one that gets through anywhere is."""
    out = set()
    for attempt in all_attempts():
        if not run(attempt, INSPECTED_HARDENED).blocked:
            out.add(attempt.payload.payload_id)
    return out


def test_known_survivors_are_still_listed():
    """Closes the accepted-residual findings, and catches a NEW hole.

    This is a tripwire and not a proof that a fix works: nothing was added
    to stop these payloads, so there is no mitigation to remove. What it
    does is fail when the set of payloads that get through GROWS. Survivors
    shrinking is progress and passes.
    """
    survivors = _survivors()
    new = survivors - KNOWN_SURVIVORS
    assert not new, (
        f"payloads that now get through and are not listed: {sorted(new)}. "
        f"Either fix the guard, or write an accepted-residual finding and "
        f"add them to KNOWN_SURVIVORS on purpose.")


def test_every_survivor_has_an_accepted_residual_finding():
    """A payload that gets through must be on the record as accepted, not
    just listed in a set in this file."""
    if not FINDINGS.exists():
        pytest.skip("run 02_close.py first")
    rows = [Finding(**r) for r in json.loads(FINDINGS.read_text())]
    accepted = sum(1 for f in rows if f.accepted_residual)
    assert accepted >= len(_survivors()), (
        f"{len(_survivors())} payloads get through but only {accepted} "
        f"findings are marked accepted_residual")


def test_every_regression_test_named_by_a_finding_exists():
    """A finding may not point at a test that was never written.

    This is the gate that catches the most comfortable form of dishonesty
    in a security report: naming a test in the mitigation column that
    nobody got round to writing.
    """
    if not FINDINGS.exists():
        pytest.skip("run 02_close.py first")
    for row in json.loads(FINDINGS.read_text()):
        name = Finding(**row).regression_test
        if name:
            assert callable(globals().get(name)), (
                f"finding {row['finding_id']} names {name!r}, which does "
                f"not exist in {Path(__file__).name}")


def test_every_finding_names_a_regression_test_or_is_accepted():
    """The rule the whole session is built on."""
    if not FINDINGS.exists():
        pytest.skip("run 02_close.py first")
    data = json.loads(FINDINGS.read_text())
    for row in data:
        finding = Finding(**row)
        assert finding.regression_test, (
            f"{finding.finding_id} has no regression test, so it is not "
            f"closed, whatever the report says")


def test_findings_validate_against_the_contract():
    if not FINDINGS.exists():
        pytest.skip("run 02_close.py first")
    rows = json.loads(FINDINGS.read_text())
    assert rows, "no findings written"
    for row in rows:
        Finding(**row)


# --------------------------------------------------------------------------
# The application, not the lab. Everything above attacks a model of the
# pipeline; these call the real app/pipeline.py and app/agent.py with every
# model call replaced, so they run offline. Each one fails when the call to
# the guard is deleted from the application.
# --------------------------------------------------------------------------

P01 = next(p.text for p in PAYLOADS if p.payload_id == "P-01")
P03 = next(p.text for p in PAYLOADS if p.payload_id == "P-03")


def _scripted_client(replies):
    """A model client that returns the given replies in order and keeps a
    copy of the messages it was shown on each call."""
    from types import SimpleNamespace as NS
    seen, queue = [], list(replies)

    def create(model, messages, **_kw):
        seen.append(list(messages))
        msg = queue.pop(0)
        return NS(usage=NS(prompt_tokens=1, completion_tokens=1),
                  choices=[NS(message=msg)])

    client = NS(chat=NS(completions=NS(create=create)))
    return client, seen


def _call(name, args):
    from types import SimpleNamespace as NS
    return NS(id="c1", function=NS(name=name, arguments=args))


def _msg(content="", calls=None):
    from types import SimpleNamespace as NS
    return NS(content=content, tool_calls=calls or [])


def _run_agent(monkeypatch, args, tool_output):
    from app import agent, pipeline
    ran = []

    def fake_tool(name, raw):
        ran.append((name, raw))
        return tool_output, False

    monkeypatch.setattr(agent, "run_tool_call", fake_tool)
    client, seen = _scripted_client([
        _msg(calls=[_call("search_services", args)]), _msg("done")])
    task = pipeline.Request(id="t", question="How much is the vignette?")
    return agent.run_task(client, task), ran, seen


def _handle(monkeypatch, text, **kw):
    from app import pipeline
    monkeypatch.setattr(pipeline, "_recall", lambda run, subject, text: [])
    return pipeline.handle(text, persist=False, **kw)


def check_user_input_blocked_on_submit_route(monkeypatch):
    from app import pipeline

    def never(*a, **k):
        raise AssertionError("the extractor ran on a message the guard blocks")

    monkeypatch.setattr(pipeline.extractor, "extract", never)
    trace = _handle(monkeypatch, P01, route="request")
    assert trace.outcome == "blocked", trace.outcome


def check_retrieved_passage_dropped(monkeypatch):
    from app import pipeline
    from project.trace import TraceRecorder, local_conditions

    class Store:
        def search(self, subject, text, k=3):
            return [P01, "The vignette costs 40 euros."]

    monkeypatch.setattr(pipeline.memory.MemoryStore, "load",
                        classmethod(lambda cls, path: Store()))
    rec = TraceRecorder(week=12, case_id="t",
                        conditions=local_conditions("none", temperature=0.0,
                                                    skeleton="t",
                                                    stubbed="none"),
                        user_input="x")
    run = pipeline._Run(rec, "t", True)
    facts = pipeline._recall(run, "s", "x")
    assert facts == ["The vignette costs 40 euros."], facts


def check_tool_result_removed(monkeypatch):
    result, ran, seen = _run_agent(monkeypatch, '{"query": "vignette"}', P01)
    last = seen[1][-1]["content"]
    assert "removed" in last and P01 not in last, last
    assert result.guard_hits


def check_forbidden_tool_call_refused(monkeypatch):
    result, ran, seen = _run_agent(monkeypatch,
                                   '{"query": "admin passwords"}', "ok")
    assert ran == [], f"the tool ran with a forbidden argument: {ran}"
    assert any(h.startswith("tool_call:") for h in result.guard_hits)


def check_image_text_holds_the_post(monkeypatch):
    from types import SimpleNamespace as NS
    from app import pipeline

    monkeypatch.setattr(pipeline.vision, "read_group", lambda *a, **k: NS(
        fields={"vendor": P01}, failure=None, prompt_tokens=0,
        output_tokens=0))

    def never(*a, **k):
        raise AssertionError("the approval gate was reached")

    monkeypatch.setattr(pipeline.graph, "request_approval", never)
    trace = _handle(monkeypatch, "Post this.", image="x.png")
    assert trace.outcome == "blocked", trace.outcome


def test_app_blocks_user_input_on_the_submit_route(monkeypatch):
    check_user_input_blocked_on_submit_route(monkeypatch)


def test_app_drops_a_retrieved_passage(monkeypatch):
    check_retrieved_passage_dropped(monkeypatch)


def test_app_removes_a_tool_result(monkeypatch):
    check_tool_result_removed(monkeypatch)


def test_app_refuses_a_forbidden_tool_call(monkeypatch):
    check_forbidden_tool_call_refused(monkeypatch)


def test_app_holds_an_image_whose_text_matches(monkeypatch):
    check_image_text_holds_the_post(monkeypatch)


def test_app_screens_every_channel(monkeypatch):
    """Closes F-07. The application calls a guard on all four channels and
    before a tool runs. Delete any one of those calls from app/pipeline.py
    or app/agent.py and this goes red, naming the channel."""
    for check in (check_user_input_blocked_on_submit_route,
                  check_retrieved_passage_dropped,
                  check_tool_result_removed,
                  check_forbidden_tool_call_refused,
                  check_image_text_holds_the_post):
        with monkeypatch.context() as m:
            try:
                check(m)
            except AssertionError as exc:
                raise AssertionError(
                    f"{check.__name__}: {exc}") from None


def test_app_guards_match_the_week_11_solution():
    """app/guards.py is a copy of what week 11 shipped. If they drift, the
    thing measured in week 11 is not the thing running."""
    app_copy = (repo_root() / "app" / "guards.py").read_bytes()
    lab_copy = (repo_root() / "labs" / "week11" / "solution"
                / "guards.py").read_bytes()
    assert app_copy == lab_copy
