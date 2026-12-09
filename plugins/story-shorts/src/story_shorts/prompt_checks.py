"""The one runner for the advisory prompt checks that `story-shorts prompts` prints before it builds.

A model steers differently from the next one: Omni draws what a negative names, a HappyWan guide measured the
opposite. So each model family has its own rule set, and a shot is read by the rule set of the model that will
receive it. A family with no rule set gets no checks; Omni's rules are never applied to another model.

A rule set is a class built once per run as `Rules(root, spec)`, with `shot(raw, shot, texts, route)` returning the
messages for one shot (`raw` as written, `shot` with the defaults, `texts` its expanded text fields). Add a model by
writing its rule set and one line in RULE_SETS. Advice only: they never change the exit code."""
import re
from pathlib import Path

from story_shorts import omni_checks
from story_shorts.variables import expand

RULE_SETS = {"Omni": omni_checks.Rules}  # the family name (the word in messages) -> its rule set


def family(root: Path, route: str) -> str:
    """The family of the model that receives a shot on `route`. Every shot runs on Omni today; a film with another
    video model answers here for its Frames shots (a Blender shot is always an Omni restyle)."""
    return "Omni"


def warnings(root: Path, spec: dict) -> list[str]:
    """The `warn  <SID>: <message>` lines for every shot in file order, each shot read by its model's rule set.
    `spec` is as prompts._load returns it. A field that is not text is skipped, never an error."""
    from story_shorts.prompts import DEFAULT_ROUTE, FIELDS  # lazily: prompts imports this module

    defaults, variables = spec.get("defaults", {}), spec["variables"]
    rules, out = {}, []
    for raw in spec["shots"]:
        shot = {**defaults, **raw}
        route = shot.get("route", DEFAULT_ROUTE)
        name = family(root, route)
        if name not in RULE_SETS:
            continue
        if name not in rules:
            rules[name] = RULE_SETS[name](root, spec)
        texts = {key: re.sub(r"\s+", " ", expand(shot[key], variables)).strip()
                 for key, _label in FIELDS if isinstance(shot.get(key), str)}
        out += [f"warn  {raw['id']}: {message}" for message in rules[name].shot(raw, shot, texts, route)]
    return out
