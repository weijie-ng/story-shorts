"""The wording checks for narration: each line of narration.json with its delivery, and the locked voice paragraph that
goes with every line, read as the TTS model will receive them (`narrate.line_style`: the voice, then the delivery).

A rule joins this file when a failure is documented or measured, and says where in its CHECKS entry. A delivery that quotes the line's own words is not a rule: on 19
lines of one film it flagged 3 of 17 lines that were not read aloud and neither of the 2 that were. Nothing here
reads an audio tag as a fault: Gemini 3.x TTS takes tags such as [whispers] as a feature.

`Rules(root, style)` has `voice()` for the locked voice and `line(line)` for one line. Advice only: they never change
the exit code, and they make no network call."""
import re

from story_shorts import model_table
from story_shorts.prompt_check_types import Check, Finding

LONG_DELIVERY = 35  # words. An unvalidated ceiling: just above the longest delivery (32) on a calibration film that was not read aloud
QUOTED = re.compile(r'"[^"\n]+\s[^"\n]+"|“[^”\n]+\s[^”\n]+”')  # a quoted run of two words or more
SAYS = re.compile(r"\b(?:says?|saying|reads?|read aloud|speaks?)\s*:", re.I)

CHECKS = [
    Check("T1", "tts", model_table.TTS_BACKEND,
          "narrate.duration_warning: a delivery that is long enough can be read aloud as words (the take is then closer "
          "to the delivery's length than to the line's); on 19 lines of one film the longest delivery that was not read "
          "aloud was 32 words, and the two that were read aloud were short, so 35 is a ceiling chosen only to stay silent on that film, not a measured read-aloud length, and this is advice", "advice",
          {"id": "N01", "text": "A short line.", "delivery": " ".join(["gentle"] * 36)}),
    Check("T2", "tts", model_table.TTS_BACKEND,
          "art-designer skill: never put words to be spoken in the locked voice paragraph; it is sent with every line "
          "and the model may speak them", "documented",
          {"id": "N01", "text": "A short line.", "style": 'A warm narrator who says: "once upon a time" before every line.'}),
    Check("T3", "tts", model_table.TTS_BACKEND,
          "narrate: a line with no words has nothing to speak; the call is billed and the take is empty", "documented",
          {"id": "N01", "text": "   "}),
]


class Rules:
    """The narration rules for one run (see prompt_checks.tts_warnings)."""

    def __init__(self, root, style: str = ""):
        self.root, self.style = root, style

    def voice(self) -> list[Finding]:
        """T2 on the locked voice paragraph."""
        if QUOTED.search(self.style) or SAYS.search(self.style):
            return [Finding("the locked voice holds words to be spoken (quoted text, or 'says:'); describe how the "
                            "voice sounds and put the words in the lines", "T2")]
        return []

    def line(self, line: dict) -> list[Finding]:
        text, delivery = str(line.get("text") or ""), str(line.get("delivery") or "").strip()
        if not text.strip():
            return [Finding("the line has no text; nothing is spoken and the call is still billed", "T3")]
        out = []
        if len(delivery.split()) > LONG_DELIVERY:
            out.append(Finding(f"the delivery is {len(delivery.split())} words, over {LONG_DELIVERY}; a long delivery "
                               "may be read aloud, so keep it to a short phrase about pace and feeling", "T1"))
        return out
