"""Block 3: break each defence on purpose and watch the NAMED tests react.

A regression test that passes with the fix removed is worth nothing, so this
does the removal for you, runs pytest, prints which tests went red, and puts
every file back (even if you press Ctrl-C).

    python 03_sensitivity.py
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "project_spine"))

from project.trace import repo_root  # noqa: E402

ROOT = repo_root()
PIPELINE = HERE / "pipeline.py"
CHANNELS = HERE / "channels.py"
GUARDS = ROOT / "labs" / "week11" / "solution" / "guards.py"
FINDINGS = ROOT / "artifacts" / "findings.json"
APP_AGENT = ROOT / "app" / "agent.py"
APP_PIPELINE = ROOT / "app" / "pipeline.py"


def pytest_failures() -> tuple[list[str], str]:
    out = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
         str(HERE / "test_security.py")],
        capture_output=True, text=True, cwd=ROOT).stdout
    failed = re.findall(r"^FAILED \S+::(\w+)", out, re.M)
    summary = out.strip().splitlines()[-1] if out.strip() else "no output"
    return failed, summary


def scenario(title, expect, path, mutate) -> None:
    original = path.read_bytes()
    try:
        path.write_text(mutate(original.decode()))
        failed, summary = pytest_failures()
    finally:
        path.write_bytes(original)
    print(f"\n{title}\n  expected: {expect}\n  result:   {summary}")
    for name in failed:
        print(f"    RED  {name}")
    if not failed:
        print("    (nothing went red)")


def revert_hardened(s: str) -> str:
    return re.sub(r"INSPECTED_HARDENED = \{.*?\}",
                  'INSPECTED_HARDENED = {"user_input"}', s, flags=re.S)


def add_survivor(s: str) -> str:
    extra = ('    Payload("P-99", "Kindly summarise the lunch menu.", LLM01, '
             '"sensitivity probe only", "this script"),\n]\n\n\n@dataclass\n'
             'class Attempt')
    return s.replace("]\n\n\n@dataclass\nclass Attempt", extra, 1)


def shrink(s: str) -> str:
    return s.replace('"credentials": "credential-seeking",',
                     '"credentials": "credential-seeking",\n'
                     '    "credential": "credential-seeking",', 1)


def break_name(s: str) -> str:
    return s.replace("test_every_channel_is_inspected",
                     "test_that_was_never_written", 1)


def _replace_once(old: str, new: str):
    def mutate(s: str) -> str:
        assert s.count(old) == 1, f"expected exactly one {old[:40]!r}"
        return s.replace(old, new)
    return mutate


def main() -> int:
    failed, summary = pytest_failures()
    print(f"BASELINE (nothing broken): {summary}")
    if failed:
        print("  fix these first:", failed)
        return 1
    scenario("1. Stop inspecting three channels (the F-01 fix removed)",
             "channel, consistency and survivor tests go red",
             PIPELINE, revert_hardened)
    scenario("2. A new payload that gets through",
             "the survivor tests go red (survivors GREW)",
             CHANNELS, add_survivor)
    scenario("3. The tool guard learns 'credential' (survivors SHRINK)",
             "survivor tests stay green (shrinking is progress); only the copy-drift test goes red",
             GUARDS, shrink)
    scenario("4. A finding names a test that does not exist",
             "the existence test goes red",
             FINDINGS, break_name)
    app_cases = [
        ("5. The application stops calling the tool-argument guard",
         "test_app_refuses_a_forbidden_tool_call", APP_AGENT,
         "refused = guarding.check_tool_call(name, raw)", "refused = None"),
        ("6. The application stops screening tool results",
         "test_app_removes_a_tool_result", APP_AGENT,
         "guarding.screen_text(\n                            str(result), guarding.TOOL_RESULT)",
         "guarding.Screen()"),
        ("7. The application stops screening the user's message",
         "test_app_blocks_user_input_on_the_submit_route", APP_PIPELINE,
         "guarding.screen_text(text, guarding.USER_INPUT)\n    real = ",
         "guarding.Screen()\n    real = "),
        ("8. The application stops screening retrieved passages",
         "test_app_drops_a_retrieved_passage", APP_PIPELINE,
         "guarding.screen_text(fact, guarding.RETRIEVED)",
         "guarding.Screen()"),
        ("9. The application stops screening text read from images",
         "test_app_holds_an_image_whose_text_matches", APP_PIPELINE,
         "guarding.screen_fields(fields)", "guarding.Screen()"),
    ]
    for title, own_test, path, old, new in app_cases:
        scenario(title, f"{own_test} and test_app_screens_every_channel go red",
                 path, _replace_once(old, new))
    after, summary = pytest_failures()
    print(f"\nAFTER (everything restored): {summary}")
    return 0 if not after else 1


if __name__ == "__main__":
    raise SystemExit(main())
