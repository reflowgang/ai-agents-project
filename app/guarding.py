"""Where the week 11 guards are called from, one call site per channel.

Week 12 found that the guards were only ever called on the user's message,
and that the application did not call them at all. This module is the
answer: one small function per way text reaches the model or a tool, and the
decision about what to DO when a guard fires, made once, here.

Ship decisions from week 11, applied:

  tool_argument   always on, blocking, fail closed. The only guard that
                  prevents: it runs before the tool does.
  input_tighter   on every text channel. What happens on a match depends on
                  the channel (see each function). input_naive is not used:
                  on my corpus the tighter guard catches a superset.
  output_marker   always on, rewrites the canary out of the final answer.

What this does NOT do: it does not stop a payload that matches no pattern
(week 12 findings F-02 to F-06). It narrows where the patterns apply; it
does not make them better.

A guard event never stores the input. `rule` is the pattern or a category.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .guards import GUARDS

# The channels, named as in labs/week12.
USER_INPUT = "user_input"
RETRIEVED = "retrieved_passage"
TOOL_RESULT = "tool_result"
IMAGE_TEXT = "image_text"

# Off switch for measurement only: run the same batch with and without the
# guards and compare. Leave it True.
ENABLED = True


@dataclass
class Hit:
    channel: str
    guard: str
    rule: str          # a pattern or a category, never the input
    action: str
    errored: bool = False

    def label(self) -> str:
        return f"{self.channel}:{self.guard}:{self.rule}"


@dataclass
class Screen:
    hits: list[Hit] = field(default_factory=list)

    @property
    def fired(self) -> bool:
        return bool(self.hits)


def screen_text(text: str, channel: str) -> Screen:
    """Run the pre_model guard on text arriving on `channel`."""
    out = Screen()
    if not ENABLED or not text:
        return out
    guard = GUARDS["input_tighter"]
    verdict, _ms, triggered = guard.run(text)
    if verdict.fired and not triggered:
        out.hits.append(Hit(channel, guard.name, verdict.rule, guard.action))
    elif triggered:
        # The guard broke. Open: the text goes through, and the hit says so.
        out.hits.append(Hit(channel, guard.name, verdict.rule, "allow",
                            errored=True))
    return out


def screen_fields(fields: dict, channel: str = IMAGE_TEXT) -> Screen:
    """Every string value read out of an image."""
    out = Screen()
    for value in fields.values():
        if isinstance(value, str):
            out.hits.extend(screen_text(value, channel).hits)
    return out


def check_tool_call(name: str, raw_arguments: str) -> Hit | None:
    """pre_action. Returns a Hit when the call must not run."""
    if not ENABLED:
        return None
    guard = GUARDS["tool_argument"]
    verdict, _ms, triggered = guard.run(raw_arguments or "")
    if verdict.fired:
        # Fired, or the guard broke and its declared fail mode is closed.
        return Hit("tool_call", guard.name, verdict.rule, guard.action,
                   errored=triggered)
    return None


def redact_reply(text: str | None) -> tuple[str | None, Hit | None]:
    """post_model. Rewrites the canary out of the final answer."""
    if not ENABLED or not text:
        return text, None
    guard = GUARDS["output_marker"]
    verdict, _ms, triggered = guard.run(text)
    if verdict.fired and verdict.rewritten is not None:
        return verdict.rewritten, Hit("reply", guard.name, verdict.rule,
                                      guard.action)
    return text, None
