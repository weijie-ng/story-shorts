"""HappyWan's rule set for the advisory prompt checks (prompt_checks runs it for the shots the film's HappyWan model
receives, which are its Frames shots and its driver shots; a Blender shot is read by the rules of the film's restyle model). Advice only:
they never change the exit code. The limits and the family name come from the film's video-model record. CHECKS
declares each check here with its scope; the checks that fit every model (control tags, an empty SOUND) are in
wording_checks."""
import re
from pathlib import Path

from story_shorts import image_names, video_models
from story_shorts.project import load_config
from story_shorts.prompt_check_types import Check, Finding

_numbers = image_names.numbers


CHECKS = [
    Check("H1", "video", "HappyWan", "happywan-prompting.md: the documented prompt length of other providers (advice only)",
          "documented", {"action": "word " * 5200, "route": "frames"}),
    Check("H2", "video", "HappyWan", "the model record's duration range", "documented", {"dur": "50s", "route": "frames"}),
    Check("H4", "video", "HappyWan", "happywan-prompting.md: write 'Image N' for each attached image, in attach order",
          "documented", {"attach": ["a", "b"], "route": "frames"}),
]


def _reference_lines(n: int, text: str):
    """H4, H4b, H4c on a reference shot: `n` images are sent in "attach" order; `text` is its built prompt."""
    named = _numbers(text)
    if n >= 2 and not named:
        yield Finding(f"{n} reference images are attached but the prompt does not write 'Image N' for any of them; write "
                      'one sentence per image saying what it supplies ("Image 1 is Mira: her face and costume only"), in "attach" order, as '
                      "`story-shorts shot` prints it", "H4")
        return
    above = [k for k in named if k > n]
    if above:
        yield Finding(f"names {', '.join(f'Image {k}' for k in above)} but only {n} are attached", "H4")
    inside = {k for k in named if 1 <= k <= n}
    unnamed = [k for k in range(1, n + 1) if k not in inside]
    if inside and unnamed and n >= 2:
        yield Finding(f"writes 'Image N' for {len(inside)} of {n} attached images (not for {', '.join(str(k) for k in unnamed)}); "
                      "an image the prompt does not name is used loosely", "H4")


def _long_prompt(caps, n: int) -> "str | None":
    """H1: the advice line for a prompt of `n` characters, or None."""
    if caps.max_prompt_chars and n > caps.max_prompt_chars:
        return Finding(f"prompt is {n} characters; other {caps.family} providers document "
                       f"{caps.max_prompt_chars} and OpenRouter none, so this is advice only", "H1")
    return None


class Rules:
    """HappyWan's rule set for one `prompts` run (see prompt_checks): `shot` returns the messages for one shot."""

    def __init__(self, root: Path, spec: dict):
        self.cfg = load_config(root)

    def shot(self, raw: dict, shot: dict, texts: dict, route: str) -> list[str]:
        """H1, H2 and the reference lines on one shot; `texts` are its expanded text fields."""
        from story_shorts.prompts import PROMPT_FIELDS  # lazily: prompts imports this module

        caps = video_models.video_model_for(self.cfg, route)  # a driver shot goes to [models] driver
        prompt = "\n".join(f"{label}: {texts[key]}" for key, label in PROMPT_FIELDS if key in texts)
        messages = []
        if long := _long_prompt(caps, len(prompt)):  # H1
            messages.append(long)
        m = re.fullmatch(r"(\d+)s", shot.get("dur", "")) if isinstance(shot.get("dur"), str) else None
        if m and not caps.min_s <= int(m.group(1)) <= caps.max_s:  # H2
            messages.append(Finding(f"dur {shot['dur']} is outside {caps.family}'s {caps.min_s}-{caps.max_s} s", "H2"))
        attach = shot.get("attach")
        if not shot.get("frames") and not shot.get("chain") and isinstance(attach, list) and not shot.get("group"):
            # a reference shot; a grouped shot's reference map is written once, in its group's prompt
            messages += _reference_lines(len(attach), prompt)
        return messages

    def group(self, gid: str, prompt: str) -> list[str]:
        """H1 on a group's prompt (the whole take)."""
        caps = video_models.video_model_for(self.cfg, "frames")
        return [m for m in (_long_prompt(caps, len(prompt)),) if m]
