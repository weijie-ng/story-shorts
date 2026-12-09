"""Advisory checks that `story-shorts prompts` prints for a Frames shot on a film whose video model has its own
checks (`own_checks` on its record; today HappyWan on OpenRouter). Advice only: they never change the exit code.
Omni's checks (omni_checks) do not apply to these shots; Blender shots, which run on Omni, keep them. The limits
and the family name come from the film's record."""
import re
from pathlib import Path

from story_shorts import video_models
from story_shorts.variables import expand

# "Image 1", "@Image1", "image 1": every form worked in its own sources and none was tried against the others.
NAME = re.compile(r"(?i)@?\bimage\s?(\d+)\b")
SPACES = re.compile(r"\s+")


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


def warnings(root: Path, spec: dict, caps=None) -> list[str]:
    """The `warn  <SID>: <message>` lines for every Frames-route shot in file order, its checks in number order.
    `spec` is as prompts._load returns it; `caps` is the film's video record (HappyWan's when not given). A field that is not text is skipped, never an error."""
    from story_shorts.prompts import DEFAULT_ROUTE, FIELDS  # lazily: prompts imports this module

    caps = caps or video_models.HAPPYWAN
    defaults, variables = spec.get("defaults", {}), spec["variables"]
    out = []
    for raw in spec["shots"]:
        shot = {**defaults, **raw}
        if shot.get("route", DEFAULT_ROUTE) != "frames":
            continue
        lines = [f"{label}: {SPACES.sub(' ', expand(shot[key], variables)).strip()}"
                 for key, label in FIELDS if isinstance(shot.get(key), str)]
        prompt = "\n".join(lines)
        messages = []
        if caps.max_prompt_chars and len(prompt) > caps.max_prompt_chars:  # H1
            messages.append(f"prompt is {len(prompt)} characters; other {caps.family} providers document "
                            f"{caps.max_prompt_chars} and OpenRouter none, so this is advice only")
        m = re.fullmatch(r"(\d+)s", shot.get("dur", "")) if isinstance(shot.get("dur"), str) else None
        if m and not caps.min_s <= int(m.group(1)) <= caps.max_s:  # H2
            messages.append(f"dur {shot['dur']} is outside {caps.family}'s {caps.min_s}-{caps.max_s} s")
        attach = shot.get("attach")
        if not shot.get("frames") and not shot.get("chain") and isinstance(attach, list):  # a reference shot
            messages += _reference_lines(len(attach), prompt)
        out += [f"warn  {raw['id']}: {message}" for message in messages]
    return out
