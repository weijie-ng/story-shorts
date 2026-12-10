"""The wording checks that fit every video model (prompt_checks runs them for every shot, whatever its family):
a control tag that a model reads as plain words, and an empty SOUND. They are declared "any" in CHECKS. A check that
fits only one model lives in that model's module (omni_checks, happywan_checks); the scope table is prompt_checks.DECLARED.

`Rules` reads a shot's text fields (`shot`), a group's built prompt (`group`) and an edit instruction (`instruction`).
Advice only: they never change the exit code."""
import re

from story_shorts.prompt_check_types import Check, Finding, edit_label

# Control strings that name a position in a model's own API. Written into a prompt they are plain words or noise,
# for any model. Case-sensitive. (@Image and @Video are a name form some models read: see omni_checks.)
CONTROL = re.compile(r"<FIRST_FRAME>|<LAST_FRAME>|<IMAGE_REF_|<VIDEO_REF_|\[# Sources")

CHECKS = [
    Check("W1", "video", "any",
          "omni-prompting.md (control strings are deprecated); a model that does not read them takes them as words",
          "documented", {"location": "A <IMAGE_REF_0> room.", "route": "frames"}),
    Check("W3", "video", "any",
          "camera skill: always fill SOUND, a model invents sound when it is empty (ambience, one timed effect, music or 'No music.')",
          "documented", {"sound": "", "route": "frames"}),
]


def control_tags(text: str) -> list[str]:
    """The control strings in `text`, each once, in the order they first appear."""
    return list(dict.fromkeys(CONTROL.findall(text)))


def _tag_message(where: str, tags: list[str]) -> Finding:
    return Finding(f"{where} has a control tag ({', '.join(tags)}) that a video model reads as plain words or ignores; "
                   'say it in plain words ("the red figure is Mira")', "W1")


class Rules:
    """The model-free wording checks for one `prompts` run (see prompt_checks)."""

    def __init__(self, root, spec: dict):
        self.root, self.spec = root, spec

    def shot(self, raw: dict, shot: dict, texts: dict, route: str) -> list[Finding]:
        """W1 on every text field and W3 on SOUND; `texts` are the expanded text fields with spaces squeezed."""
        out = [_tag_message(key, tags) for key, text in texts.items() if (tags := control_tags(text))]
        if texts.get("sound") == "":
            out.append(Finding("SOUND is empty; the model invents sound when it is (ambience, one timed effect, "
                               'music or "No music.")', "W3"))
        return out

    def group(self, gid: str, prompt: str) -> list[Finding]:
        """W1 on a group's built prompt, which already holds the group's reference map and setup."""
        return [_tag_message("the group prompt", tags)] if (tags := control_tags(prompt)) else []

    def instruction(self, sid: str, name: str, text: str) -> list[Finding]:
        """W1 on an edit instruction (`story-shorts edit`, named or typed)."""
        return [_tag_message(edit_label(name), tags)] if (tags := control_tags(text)) else []
