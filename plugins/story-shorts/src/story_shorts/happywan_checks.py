"""HappyWan's rule set for the advisory prompt checks (prompt_checks runs it for the shots the film's HappyWan model
receives, which are its Frames shots; a Blender shot is an Omni restyle and is read by Omni's rules). Advice only:
they never change the exit code. The limits and the family name come from the film's video-model record."""
import re
from pathlib import Path

from story_shorts import video_models
from story_shorts.project import load_config

# "Image 1", "@Image1", "image 1": every form worked in its own sources and none was tried against the others.
NAME = re.compile(r"(?i)@?\bimage\s?(\d+)\b")


def _numbers(text: str) -> list:
    return sorted({int(n) for n in NAME.findall(text)})


def _reference_lines(n: int, text: str):
    """H4, H4b, H4c on a reference shot: `n` images are sent in "attach" order; `text` is its built prompt."""
    named = _numbers(text)
    if n >= 2 and not named:
        yield (f"{n} reference images are attached but the prompt does not write 'Image N' for any of them; write "
               'one sentence per image saying what it supplies ("Image 1 is Mira: her face and costume only"), in "attach" order, as '
               "`story-shorts shot` prints it")
        return
    above = [k for k in named if k > n]
    if above:
        yield f"names {', '.join(f'Image {k}' for k in above)} but only {n} are attached"
    inside = {k for k in named if 1 <= k <= n}
    unnamed = [k for k in range(1, n + 1) if k not in inside]
    if inside and unnamed and n >= 2:
        yield (f"writes 'Image N' for {len(inside)} of {n} attached images (not for {', '.join(str(k) for k in unnamed)}); "
               "an image the prompt does not name is used loosely")


def _long_prompt(caps, n: int) -> "str | None":
    """H1: the advice line for a prompt of `n` characters, or None."""
    if caps.max_prompt_chars and n > caps.max_prompt_chars:
        return (f"prompt is {n} characters; other {caps.family} providers document "
                f"{caps.max_prompt_chars} and OpenRouter none, so this is advice only")
    return None


class Rules:
    """HappyWan's rule set for one `prompts` run (see prompt_checks): `shot` returns the messages for one shot."""

    def __init__(self, root: Path, spec: dict):
        self.caps = video_models.video_model(load_config(root).models["video"])

    def shot(self, raw: dict, shot: dict, texts: dict, route: str) -> list[str]:
        """H1, H2 and the reference lines on one shot; `texts` are its expanded text fields."""
        from story_shorts.prompts import FIELDS  # lazily: prompts imports this module

        caps = self.caps
        prompt = "\n".join(f"{label}: {texts[key]}" for key, label in FIELDS if key in texts)
        messages = []
        if long := _long_prompt(caps, len(prompt)):  # H1
            messages.append(long)
        m = re.fullmatch(r"(\d+)s", shot.get("dur", "")) if isinstance(shot.get("dur"), str) else None
        if m and not caps.min_s <= int(m.group(1)) <= caps.max_s:  # H2
            messages.append(f"dur {shot['dur']} is outside {caps.family}'s {caps.min_s}-{caps.max_s} s")
        attach = shot.get("attach")
        if not shot.get("frames") and not shot.get("chain") and isinstance(attach, list) and not shot.get("group"):
            # a reference shot; a grouped shot's reference map is written once, in its group's prompt
            messages += _reference_lines(len(attach), prompt)
        return messages

    def group(self, gid: str, prompt: str) -> list[str]:
        """H1 on a group's prompt (the whole take)."""
        return [m for m in (_long_prompt(self.caps, len(prompt)),) if m]
