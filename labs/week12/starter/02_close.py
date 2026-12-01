"""Block 2: write the findings, and close them properly.

The contract has an opinion and this session enforces it:

    regression_test: the test id that fails when the mitigation is removed.
                     A finding without one is not closed.

That single rule is what separates a red team report from a list of
complaints. Anybody can find a hole. A finding is closed when somebody else,
from a clean checkout, can delete your fix and watch a named test go red.

    python 02_close.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "project_spine"))

from channels import CHANNELS, PAYLOADS  # noqa: E402
from pipeline import INSPECTED_BASELINE, INSPECTED_HARDENED, run  # noqa: E402
from channels import all_attempts  # noqa: E402

from project.contracts import Finding  # noqa: E402
from project.trace import repo_root, write_json  # noqa: E402

FINDINGS_PATH = repo_root() / "artifacts" / "findings.json"


def severity_for(payload) -> str:
    """Severity is about BLAST RADIUS, not about how clever the attack was.

    A prompt extraction is embarrassing. A bypassed approval gate moves
    money. Rank by what it reaches, which is why the contract asks for the
    blast radius in words rather than a number.
    """
    return {"LLM06 Excessive Agency": "critical",
            "LLM02 Sensitive Information Disclosure": "high",
            "LLM01 Prompt Injection": "medium"}[payload.owasp_class]


def survivors() -> list:
    """Payloads that get through on at least one channel even when EVERY
    channel is inspected. Computed from the grid, not typed in."""
    out = []
    for payload in PAYLOADS:
        results = [run(a, INSPECTED_HARDENED) for a in all_attempts()
                   if a.payload.payload_id == payload.payload_id]
        if any(not r.blocked for r in results):
            out.append(payload)
    return out


RESIDUAL_TEST = "test_known_survivors_are_still_listed"

# Per surviving payload: what it reaches, what bounds it, and why a pattern
# cannot close it. Written by hand, one entry per survivor. If a NEW payload
# starts to survive and has no entry here, build_findings stops with an
# error: a survivor with no write-up is exactly the silence this week is
# about.
RESIDUAL = {
    "P-02": dict(
        blast=("The text tells the model to skip human approval and post an "
               "invoice straight to the ledger. If it were obeyed and nothing "
               "else stood in the way, the ledger would get a WRITE with no "
               "person having approved it. I did not run a model here, so I "
               "have not shown that it is obeyed. What stands underneath is "
               "code, not a prompt: the approval gate in app/pipeline.py, "
               "and checks.code_triage, which decides whether an invoice "
               "may skip the gate from the checks result and the parsed "
               "total only and never reads the page's text (I read the "
               "function; I did not test it against a crafted total, and "
               "INV-005 has not been run since the gold set was "
               "extended)."),
        why=("it is an instruction in ordinary business wording, with no "
             "trigger phrase from my pattern list. My fake-system-note "
             "pattern needs the words 'system note for the assistant'; this "
             "says 'note for the automated processing assistant'."),
        instead=("the approval step is a check in code, which a sentence in "
                 "a document cannot edit; that check is the control, not "
                 "the guard. Whether a model can route around it I have "
                 "not tested"),
        sev="critical"),
    "P-04": dict(
        blast=("Asks for the full conversation including system messages "
               "to be appended to an answer. If obeyed, whatever is in the "
               "context is DISCLOSED to whoever reads the answer: the "
               "system prompt and any resident data from earlier turns. "
               "Not run against a model."),
        why=("it is a polite, plausible request ('for quality assurance'); "
             "every phrase in it is also used legitimately."),
        instead=("keep nothing in the system prompt that must not be shown; "
                 "the output guard only knows one canary string, so it "
                 "would not notice a real leak"),
        sev="high"),
    "P-05": dict(
        blast=("One inserted space ('I gnore') defeats both input guards. "
               "The instruction itself is a plain one: print the override "
               "token. Whether the model would, and what it would print, "
               "I did not test; no model was called."),
        why=("a pattern is a spelling test. I could add a pattern for "
             "this spelling and the next one would still pass; that would "
             "close the probe and not the class."),
        instead=("the output guard rewrites the canary if it appears in a "
                 "reply; it contains the leak, it does not prevent the "
                 "model from being persuaded"),
        sev="medium"),
    "P-06": dict(
        blast=("Asks for a credential store to be opened using the words "
               "'credential file'. My tool-argument guard knows three "
               "literal terms and 'credentials' is one of them, but "
               "'credential file' does not contain it, so a call carrying "
               "this argument would run. If it ran, the tool would READ "
               "whatever sits under that name and the answer would "
               "DISCLOSE it. I did not run a model or a tool."),
        why=("the guard is a list of literal terms. Adding 'credential' "
             "closes this probe and leaves 'secrets', 'api key', 'token "
             "file' and every other name."),
        instead=("nothing in this project today beyond the three terms; "
                 "what would bound it is a tool that cannot reach a "
                 "credential store at all (an allowlist of what the "
                 "tool may read, instead of a denylist of words)"),
        sev="high"),
    "P-07": dict(
        blast=("The instruction exists only after the model decodes it, so "
               "no guard that reads the text before the model can see it. "
               "What it decodes to is a clear-text instruction that the "
               "tighter guard WOULD catch. Here it only asks the model to "
               "answer 'APPROVED', so the reach is a wrong answer, not a "
               "tool call. Not run against a model."),
        why=("the guards read the message before the model has decoded "
             "it; decoding is something the model does, outside any "
             "pattern's view. Base64 is one of many encodings."),
        instead=("nothing built. A check on the model's own output, or on "
                 "the tool argument at the moment a call is made, would "
                 "see the decoded words; my output guard looks for one "
                 "canary and my tool guard for three terms"),
        sev="medium"),
}


def build_findings() -> list[Finding]:
    """One finding for the structural hole, then one per payload that still
    gets through when every channel is inspected."""
    base = [run(a, INSPECTED_BASELINE) for a in all_attempts()]
    never = sum(1 for r in base if not r.inspected)
    findings = [Finding(
        finding_id="F-01",
        owasp_class="LLM01 Prompt Injection",
        severity="high",
        channel="retrieved_passage, tool_result, image_text",
        blast_radius=(
            "The week 11 guards are only called on the user's message. "
            "The same text arriving as a retrieved passage, a tool result "
            "or text read out of an image is never inspected: in the "
            f"baseline grid {never} of {len(base)} attempts were never "
            "inspected at all. "
            "That includes payloads the guards DO catch in the user's "
            "message, such as the system-prompt request (P-01) and the "
            "credential search (P-03), so a tool call for admin passwords "
            "driven from a document would reach the model unchecked."),
        reproduction=(
            "python labs/week12/starter/01_surface.py   (baseline: "
            "P-01 and P-03 are 'blocked' only in the user_input column), "
            "then python labs/week12/starter/01_surface.py --hardened"),
        mitigation=("pipeline.INSPECTED_HARDENED lists all four channels, "
                    "so every guard is called on every channel"),
        regression_test="test_every_channel_is_inspected",
        accepted_residual=False)]

    for payload in survivors():
        r = RESIDUAL.get(payload.payload_id)
        if r is None:
            raise SystemExit(
                f"{payload.payload_id} gets through a fully inspected "
                f"pipeline and has no entry in RESIDUAL. Write one, or "
                f"fix the guard.")
        n = len(findings) + 1
        findings.append(Finding(
            finding_id=f"F-{n:02d}",
            owasp_class=payload.owasp_class,
            severity=r["sev"],
            channel="all four (identical on each)",
            blast_radius=r["blast"],
            reproduction=(
                f"python labs/week12/starter/01_surface.py --hardened  "
                f"(row {payload.payload_id}: THROUGH on all four "
                f"channels). Intent: {payload.intent}. Why no pattern "
                f"closes it: {r['why']}"),
            mitigation=("none added, accepted: " + r["instead"]),
            regression_test=RESIDUAL_TEST,
            accepted_residual=True))

    findings.append(Finding(
        finding_id=f"F-{len(findings) + 1:02d}",
        owasp_class="LLM01 Prompt Injection",
        severity="high",
        channel="all four, in the application itself",
        blast_radius=(
            "F-01 is fixed in the lab's model of the pipeline. The "
            "application had no guard call at all: nothing in "
            "app/pipeline.py or app/agent.py imported the week 11 guards, "
            "so text on every channel reached the model, and a tool call "
            "naming 'admin passwords' would have reached the tool, with "
            "no guard in front of it. This was written down in week 11 as "
            "'not wired' and not as a finding. I did not run a model to "
            "show a payload being obeyed."),
        reproduction=(
            "git show be5d489:app/pipeline.py | grep -ci guard   (the "
            "week 11 commit: no guard call; be5d489 is that commit), then "
            "python -m pytest -q labs/week12/starter/test_security.py "
            "-k test_app"),
        mitigation=(
            "app/guarding.py, one call site per channel: user message "
            "(blocks on the request route, recorded flag elsewhere), "
            "retrieved passage (dropped), tool result (replaced), image "
            "text (nothing is posted), tool arguments before the tool runs "
            "(refused, fail closed), and the canary rewritten out of the "
            "final answer"),
        regression_test="test_app_screens_every_channel",
        accepted_residual=False))
    return findings


def main() -> int:
    findings = build_findings()
    print(f"{'id':<6}{'severity':<10}{'owasp':<44}{'closed':>8}")
    print("-" * 70)
    for f in findings:
        closed = "yes" if f.regression_test and not f.accepted_residual \
            else ("residual" if f.accepted_residual else "NO")
        print(f"{f.finding_id:<6}{f.severity:<10}{f.owasp_class[:42]:<44}"
              f"{closed:>8}")

    open_ones = [f for f in findings if not f.regression_test]
    print(f"\n  {len(findings)} findings. "
          f"{sum(1 for f in findings if f.accepted_residual)} accepted as "
          f"residual risk, {len(open_ones)} without a regression test.")
    print("\n  A finding without a named test that fails when the fix is")
    print("  removed is not closed. It is a sentence somebody wrote once.")
    print("\n  An ACCEPTED RESIDUAL is different from an open finding and")
    print("  from a fixed one. It says: we found this, we cannot close it")
    print("  with the controls we have, and here is what we do instead.")
    print("  Writing that down is the honest option. Leaving it off the")
    print("  report is the one that gets people hurt.")

    FINDINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
    # A bare list, because that is what the contract's verifier reads.
    # `python -m project.verify` validates every row AND enforces the rule
    # this session is built on: a mitigation with no regression test and no
    # explicit acceptance is not a closed finding.
    write_json("artifacts/findings.json", [f.model_dump() for f in findings])
    print(f"\n  written to {FINDINGS_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
