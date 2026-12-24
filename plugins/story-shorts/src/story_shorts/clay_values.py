"""Clay values: the flat grey each object gets in a shot's clay pass.

`03_blender/clay-values.json` maps object-name patterns to a role and a grey:

    {"background": 0.85, "lighting": "studio", "rules": [{"match": "hero*", "role": "hero", "grey": 0.12}]}

A rule carries either a `grey` or a `colour` (a name from PALETTE, such as "red"); a colour rule stands for its
palette brightness wherever a grey is read. It may also carry `character` or `prop`, a folder name that ties the
element to a character or prop folder. Patterns are fnmatch patterns, matched case-insensitively; the first matching rule wins. A grey is an element's
base colour as pixel brightness, from 0 (black) to 1 (white): the composition skill's 0-100 scale divided by 100.
`lighting` is optional:
- "studio" (the default) lights the clay so form reads: each element is shaded around its base grey, lighter
  where the key light hits it and darker in cavities and shadows, so its pixels are not exactly its grey.
- "flat" renders unlit, so the grey set here is the grey in the pixels (handy for checking values).
A rule may also carry `"measure": false`: the clay checks (`check-clay`) leave that object out of the set measurement.

No bpy here: the CLI and the tests import this module outside Blender, and the Blender scripts import it inside.
"""
import fnmatch
import json
import re
from pathlib import Path
from typing import NamedTuple

from story_shorts import folders
from story_shorts.project import ProjectError

VALUES = f"{folders.BLENDER}/clay-values.json"
MIN_ROLE_GAP = 0.05  # roles closer than this cannot be told apart in the clay
LIGHTINGS = ("studio", "flat")

# Colour name to encoded sRGB (0-1). Constraints: no channel above 0.9 (lit highlights clip), saturation of at
# least 0.5, lumas from 0.15 to 0.85 and at least 0.05 apart. Calibrated on a studio-lit render (lit/base luma
# ratio per colour, in the order below): Workbench 0.85 0.77 0.76 0.78 0.81 0.76, EeVee 1.01 0.94 0.93 0.94 0.97 0.93.
# Red, green, orange and yellow sit below the 0.9 cap because Workbench's highlights clipped them; orange and green
# moved apart so orange reads orange, not gold. Red's green and blue are 0.24, so it keeps the brightness of 0.41
# that the layout skill's example needs (0.15 from its 0.25 walls). A navy and a pink are optional; neither was
# tried, so whether they fit these constraints is not known.
PALETTE: dict[str, tuple[float, float, float]] = {
    "blue": (0.10, 0.20, 0.80),
    "purple": (0.45, 0.15, 0.65),
    "red": (0.80, 0.24, 0.24),
    "green": (0.20, 0.65, 0.20),
    "orange": (0.80, 0.47, 0.05),
    "yellow": (0.80, 0.82, 0.30),
}


def luma(rgb: tuple[float, float, float]) -> float:
    """BT.601 brightness of an encoded sRGB colour, the weights every clay check uses."""
    r, g, b = rgb
    return 0.299 * r + 0.587 * g + 0.114 * b


def _rule_grey(rule: dict) -> float:
    """A rule's grey: its own `grey`, or the palette brightness of its `colour`."""
    if "colour" not in rule:
        return float(rule["grey"])
    return luma(_palette_rgb(rule["colour"]))


def _palette_rgb(colour) -> tuple[float, float, float]:
    if not isinstance(colour, str) or colour not in PALETTE:
        raise ProjectError(f"unknown colour {colour!r}; use one of: {', '.join(PALETTE)}")
    return PALETTE[colour]


def is_colour_film(spec: dict) -> bool:
    """True when any rule carries a `colour` key (also `null`, which check_spec reports as an unknown colour)."""
    rules = spec.get("rules")
    return isinstance(rules, list) and any(isinstance(r, dict) and "colour" in r for r in rules)


def load(path) -> dict:
    """The values file as a dict; ProjectError when it is missing or not JSON."""
    path = Path(path)
    try:
        spec = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ProjectError(
            f"{path.name} not found ({path}); write it with a grey or colour per role, for example "
            '{"background": 0.85, "rules": [{"match": "hero*", "role": "hero", "grey": 0.12}]}'
        ) from None
    except json.JSONDecodeError as e:
        raise ProjectError(f"{path.name} is not valid JSON: {e}") from None
    if not isinstance(spec, dict):
        raise ProjectError(f"{path.name} must be a JSON object with background and rules")
    return spec


def _rule(name: str, spec: dict) -> dict | None:
    low = name.lower()
    for rule in spec.get("rules", []):
        if fnmatch.fnmatchcase(low, str(rule.get("match", "")).lower()):
            return rule
    return None


def match(name: str, spec: dict) -> float | None:
    """The grey of the first rule whose pattern matches `name` (case-insensitive), or None."""
    rule = _rule(name, spec)
    return None if rule is None else _rule_grey(rule)


def role_of(name: str, spec: dict) -> "tuple[str, float] | None":
    """`(role, grey)` of the first rule whose pattern matches `name` (case-insensitive), or None."""
    rule = _rule(name, spec)
    if rule is None:
        return None
    return str(rule.get("role", "")), _rule_grey(rule)


def prop_of(name: str, spec: dict) -> "str | None":
    """The prop folder the first rule matching `name` ties it to, or None."""
    rule = _rule(name, spec)
    return None if rule is None else rule.get("prop")


class Look(NamedTuple):
    """What a clay rule paints: its role, brightness, colour name (None for a grey rule) and encoded sRGB."""
    role: str
    grey: float
    colour: str | None
    srgb: tuple[float, float, float]


def look_of(name: str, spec: dict) -> Look | None:
    """The Look of the first rule whose pattern matches `name` (case-insensitive), or None."""
    rule = _rule(name, spec)
    if rule is None:
        return None
    role = str(rule.get("role", ""))
    if "colour" in rule:
        rgb = _palette_rgb(rule["colour"])
        return Look(role, luma(rgb), rule["colour"], rgb)
    grey = float(rule["grey"])
    return Look(role, grey, None, (grey, grey, grey))


def rule_measured(name: str, spec: dict) -> bool:
    """False when the rule that matches `name` has `"measure": false` (the clay checks leave the object out of
    the set measurement); True otherwise, also when no rule matches."""
    rule = _rule(name, spec)
    return rule is None or rule.get("measure", True) is not False


def unmapped(names: list[str], spec: dict) -> list[str]:
    """The names no rule matches, in the order given."""
    return [n for n in names if match(n, spec) is None]


def lighting(spec: dict) -> str:
    """The clay lighting: "studio" (lit, the default) or "flat" (unlit)."""
    return spec.get("lighting", "studio")


def linear(grey: float) -> float:
    """The scene-linear value that shows as `grey` under the Standard view transform (the sRGB curve)."""
    return grey / 12.92 if grey <= 0.04045 else ((grey + 0.055) / 1.055) ** 2.4


def linear_rgb(srgb: tuple[float, float, float]) -> tuple[float, float, float]:
    """The scene-linear triple that shows as `srgb` under the Standard view transform."""
    r, g, b = srgb
    return linear(r), linear(g), linear(b)


def _is_grey(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _fmt(grey: float) -> str:
    return f"{grey:g}"


def _look_text(colour: str | None, grey: float) -> str:
    return colour if colour is not None else f"grey {_fmt(grey)}"


def check_spec(spec: dict) -> list[str]:
    """Problems with a values file, worded after the composition skill's clay-values reference; [] when fine.

    Checks: a background grey; lighting "studio" or "flat" when given; each rule has match, role and either a grey
    or a colour (never both); a colour is a PALETTE name; one colour means one role; one look per role; `character`
    and `prop` are plain folder names; every grey within 0-1; no two roles (the background counts as one) closer than
    MIN_ROLE_GAP in brightness, a colour standing for its palette brightness.
    Which elements touch is the layout's call (the skill's neighbour rule); this check cannot see it. It never
    touches the film folder.
    """
    problems: list[str] = []
    if spec.get("lighting", "studio") not in LIGHTINGS:
        problems.append(f'lighting: {spec["lighting"]!r} is not valid; use "studio" (lit, the default) '
                        'or "flat" (unlit, exact greys)')
    looks: dict[str, tuple[str | None, float]] = {}  # role -> (colour or None, brightness)
    background = spec.get("background")
    if background is None:
        problems.append("background: missing; set the grey of the ground behind every element (0 black, 1 white)")
    elif not _is_grey(background):
        problems.append(f"background: {background!r} is not a number; use a grey from 0 (black) to 1 (white)")
    elif not 0 <= background <= 1:
        problems.append(f"background: grey {_fmt(background)} is outside 0-1 (0 black, 1 white)")
    else:
        looks["background"] = (None, float(background))
    rules = spec.get("rules")
    if not isinstance(rules, list):
        return problems + ['rules: missing; list rules as {"match": "<name pattern>", "role": "<role>", "grey": 0.12}']
    colours: dict[str, str] = {}  # colour -> the role that owns it
    for i, rule in enumerate(rules, 1):
        has_colour = isinstance(rule, dict) and "colour" in rule
        if not (isinstance(rule, dict) and isinstance(rule.get("match"), str) and isinstance(rule.get("role"), str)
                and (has_colour or _is_grey(rule.get("grey")))):
            problems.append(f"rule {i}: needs match (a name pattern), role and "
                            + ("a colour name" if has_colour else "grey (0-1)"))
            continue
        role = rule["role"]
        if has_colour and "grey" in rule:
            problems.append(f"rule {i} ({role}): has both grey and colour; a colour fixes its own brightness, "
                            "so give a rule one or the other")
            continue
        if has_colour and not (isinstance(rule["colour"], str) and rule["colour"] in PALETTE):
            problems.append(f"rule {i} ({role}): unknown colour {rule['colour']!r}; use one of: {', '.join(PALETTE)}")
            continue
        for key in ("character", "prop"):
            if key in rule and not (isinstance(rule[key], str) and re.fullmatch(r"[A-Za-z0-9_-]+", rule[key])):
                problems.append(f"rule {i} ({role}): {key} {rule[key]!r} is not a plain folder name "
                                "(letters, digits, _ and -)")
        colour = rule["colour"] if has_colour else None
        grey = _rule_grey(rule)
        if not 0 <= grey <= 1:
            problems.append(f"rule {i} ({role}): grey {_fmt(grey)} is outside 0-1 (0 black, 1 white)")
            continue
        if colour is not None and colours.get(colour, role) != role:
            problems.append(f"colour {colour} is on roles {colours[colour]} and {role}; one colour must mean one "
                            f'role, so "the {colour} figure" means one thing')
            continue
        if role in looks and looks[role] != (colour, grey):
            (c0, g0) = looks[role]
            if c0 is None and colour is None:
                problems.append(f"role {role} has two greys ({_fmt(g0)} and {_fmt(grey)}); give each role one grey")
            else:
                problems.append(f"role {role} has two colours ({_look_text(c0, g0)} and {_look_text(colour, grey)}); "
                                "give each role one colour")
            continue
        looks.setdefault(role, (colour, grey))
        if colour is not None:
            colours[colour] = role
    roles = sorted(((r, g) for r, (_, g) in looks.items()), key=lambda kv: kv[1])
    for (a, ga), (b, gb) in zip(roles, roles[1:]):
        gap = round(gb - ga, 6)
        if gap < MIN_ROLE_GAP:
            problems.append(
                f"roles {a} ({_fmt(ga)}) and {b} ({_fmt(gb)}) are {_fmt(gap)} apart; roles must differ by at least "
                f"{_fmt(MIN_ROLE_GAP)} ({MIN_ROLE_GAP * 100:g} on the composition skill's 0-100 scale), or the clay "
                "cannot tell them apart. Move one, or make them one role"
            )
    return problems
