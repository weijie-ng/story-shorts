"""The wording checks that fit every video model (prompt_checks runs them for every shot, whatever its family):
a control tag that a model reads as plain words, an empty SOUND, the lens named in a negative ("does not look at the
camera") and a shot with characters and no "eyeline". They are declared "any" in CHECKS. A check that fits only one
model lives in that model's module (omni_checks, happywan_checks); the scope table is prompt_checks.DECLARED. A shot
with "to_camera": true is meant to look into the lens, so the last two leave it alone.

`Rules` reads a shot's text fields (`shot`), a group's built prompt (`group`) and an edit instruction (`instruction`).
Advice only: they never change the exit code."""
import contextlib
import io
import re

from story_shorts.project import ProjectError
from story_shorts.prompt_check_types import Check, Finding, edit_label

# Control strings that name a position in a model's own API. Written into a prompt they are plain words or noise,
# for any model. Case-sensitive. (@Image and @Video are a name form some models read: see omni_checks.)
CONTROL = re.compile(r"<FIRST_FRAME>|<LAST_FRAME>|<IMAGE_REF_|<VIDEO_REF_|\[# Sources")

# The lens in a negative. A video model draws what is named, so "nobody looks at the camera" puts the camera in the
# characters' eyes. A negator, then within a few words of the same clause either a word of looking and the lens, or
# "into/at/toward the lens" right away. "The camera does not move" and "no camera move" name no look.
_NOT = r"(?:no[ -]one|nobody|none|neither|never|not|without|cannot|avoid(?:s|ing)?|no|\w+n['\u2019]t)"
_LOOK = (r"(?:look(?:s|ing)?|glanc(?:es?|ing)|gaz(?:es?|ing)|star(?:es?|ing)|fac(?:es?|ing)|turn(?:s|ing)?|"
         r"meet(?:s|ing)?|peek(?:s|ing)?|address(?:es|ing)?|acknowledg(?:es?|ing)|eye contact)")
_LENS = r"(?:camera|lens|viewer|audience)"
_WORD = r"(?:\s+[\w'\u2019-]+)"
# before the word of looking, a word that starts another clause ends the negative ("no shake while she turns to ...")
_SAME = rf"(?:(?!\s+(?:while|as|when|but|until)\b){_WORD})"
NEGATED_LENS = re.compile(
    rf"\b{_NOT}(?![\w'\u2019-]){_SAME}{{0,4}}?\s+{_LOOK}\b{_WORD}{{0,4}}?\s+{_LENS}\b"
    rf"|\b{_NOT}(?:\s+(?:directly|ever|even))?\s+(?:into|at|towards?)\s+(?:the\s+)?{_LENS}\b"
    rf"|\beyes\s+(?:stay\s+|kept\s+)?off\s+(?:the\s+)?{_LENS}\b", re.I)
_QUOTED = re.compile(r'"[^"]*"|\u201c[^\u201d]*\u201d')  # speech and on-screen words are not a description
UNSCANNED = {"voice", "sound", "text"}

CHECKS = [
    Check("W1", "video", "any",
          "omni-prompting.md (control strings are deprecated); a model that does not read them takes them as words",
          "documented", {"location": "A <IMAGE_REF_0> room.", "route": "frames"}),
    Check("W3", "video", "any",
          "camera skill: always fill SOUND, a model invents sound when it is empty (ambience, one timed effect, music or 'No music.')",
          "documented", {"sound": "", "route": "frames"}),
    Check("W4", "video", "any",
          "issue 111: lens looks persisted through negative wording; a positive eyeline says what the camera sees",
          "measured", {"action": "She does not look at the camera.", "route": "frames"}),
    Check("W5", "video", "any", "issue 111: every shot with characters says where each one looks", "advice",
          {"action": "Mira walks.", "route": "frames"}, True),
]


def control_tags(text: str) -> list[str]:
    """The control strings in `text`, each once, in the order they first appear."""
    return list(dict.fromkeys(CONTROL.findall(text)))


def _tag_message(where: str, tags: list[str]) -> Finding:
    return Finding(f"{where} has a control tag ({', '.join(tags)}) that a video model reads as plain words or ignores; "
                   'say it in plain words ("the red figure is Mira")', "W1")


def _lens_message(where: str, text: str) -> "Finding | None":
    m = NEGATED_LENS.search(_QUOTED.sub(" ", text))
    if not m:
        return None
    return Finding(f'{where} names the lens in a negative ("{" ".join(m.group(0).split())}"): a video model draws what '
                   'is named; write where each one looks instead ("Mira in side profile, eyes on the lamp") in the '
                   'shot\'s "eyeline"', "W4")


class Rules:
    """The model-free wording checks for one `prompts` run (see prompt_checks)."""

    def __init__(self, root, spec: dict):
        self.root, self.spec = root, spec

    def shot(self, raw: dict, shot: dict, texts: dict, route: str) -> list[Finding]:
        """W1 on every text field, W3 on SOUND, then W4 and W5; `texts` are the expanded text fields with spaces
        squeezed."""
        out = [_tag_message(key, tags) for key, text in texts.items() if (tags := control_tags(text))]
        if texts.get("sound") == "":
            out.append(Finding("SOUND is empty; the model invents sound when it is (ambience, one timed effect, "
                               'music or "No music.")', "W3"))
        if shot.get("to_camera") is True:
            return out
        out += [m for key, text in texts.items() if key not in UNSCANNED and (m := _lens_message(key, text))]
        if "eyeline" not in shot and (names := self._characters(raw["id"])):
            listed = ", ".join(names)
            fix = ('say in positive words where each one looks ("eyes on the door, side profile facing left") in '
                   "shots.json")
            out.append(Finding(f'no "eyeline", and the shot has {listed}: {fix}', "W5",
                               shared=f'no "eyeline" (each shot\'s characters are in brackets): {fix}', own=listed))
        return out

    def _characters(self, sid: str) -> list:
        """The folder names of the shot's characters, as check-clip finds them; [] when they cannot be told."""
        from story_shorts import clay  # lazily: clay's imports reach the prompt checks

        try:
            with contextlib.redirect_stdout(io.StringIO()):  # it prints its own notes
                return clay._shot_character_names(self.root, sid)
        except (ProjectError, OSError, ValueError):
            return []

    def group(self, gid: str, prompt: str) -> list[Finding]:
        """W1 and W4 on a group's built prompt, which already holds the group's reference map and setup."""
        out = [_tag_message("the group prompt", tags)] if (tags := control_tags(prompt)) else []
        lens = _lens_message("the group prompt", prompt)
        return out + ([lens] if lens else [])

    def instruction(self, sid: str, name: str, text: str) -> list[Finding]:
        """W1 and W4 on an edit instruction (`story-shorts edit`, named or typed)."""
        out = [_tag_message(edit_label(name), tags)] if (tags := control_tags(text)) else []
        lens = _lens_message(edit_label(name), text)
        return out + ([lens] if lens else [])
