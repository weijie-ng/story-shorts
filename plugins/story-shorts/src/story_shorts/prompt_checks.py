"""The one runner for the advisory prompt checks that `story-shorts prompts` prints before it builds.

A model steers differently from the next one: Omni draws what a negative names, a HappyWan guide measured the
opposite. So each model family has its own rule set, and a shot is read by the rule set of the model that will
receive it. A family with no rule set gets no model checks; Omni's rules are never applied to another model.
The common rule set (COMMON) holds the checks that do not depend on the model (look and light): every shot is read
by it, whatever its family.

A rule set is a class built once per run as `Rules(root, spec)`, with `shot(raw, shot, texts, route)` returning the
messages for one shot (`raw` as written, `shot` with the defaults, `texts` its expanded text fields). Add a model by
writing its rule set and one line in RULE_SETS. Advice only: they never change the exit code."""
import re
from pathlib import Path

from story_shorts import happywan_checks, look_light, omni_checks, video_models
from story_shorts.project import ProjectError, load_config
from story_shorts.variables import expand

RULE_SETS = {"Omni": omni_checks.Rules, "HappyWan": happywan_checks.Rules}  # the family name (the word in messages) -> its rule set
COMMON = look_light.Rules  # the rule set every shot is read by, after its model's


def family(root: Path, route: str) -> str:
    """The family of the model that receives a shot on `route`, from the film's video-model record. A Blender shot is
    always an Omni restyle. A film with no readable story-shorts.toml is read as Omni."""
    try:
        return video_models.video_model_for(load_config(root), route).family
    except ProjectError:
        return "Omni"


def warnings(root: Path, spec: dict) -> list[str]:
    """The `warn  <SID>: <message>` lines for every shot in file order, each shot read by its model's rule set.
    `spec` is as prompts._load returns it. A field that is not text is skipped, never an error."""
    from story_shorts.prompts import DEFAULT_ROUTE, FIELDS  # lazily: prompts imports this module

    defaults, variables = spec.get("defaults", {}), spec["variables"]
    rules, out, common = {}, [], COMMON(root, spec)
    for raw in spec["shots"]:
        shot = {**defaults, **raw}
        route = shot.get("route", DEFAULT_ROUTE)
        name = family(root, route)
        if name in RULE_SETS and name not in rules:
            rules[name] = RULE_SETS[name](root, spec)
        texts = {key: re.sub(r"\s+", " ", expand(shot[key], variables)).strip()
                 for key, _label in FIELDS if isinstance(shot.get(key), str)}
        messages = rules[name].shot(raw, shot, texts, route) if name in RULE_SETS else []
        out += [f"warn  {raw['id']}: {message}" for message in messages + common.shot(raw, shot, texts, route)]
    return out


def group_warnings(root: Path, spec: dict, prompts_by_gid: dict) -> list[str]:
    """The `warn  <GID>: <message>` lines for each group prompt, read by the rule set of the model that receives it.
    A rule set with no `group` method is skipped."""
    if not prompts_by_gid:
        return []
    name = family(root, "frames")
    if name not in RULE_SETS:
        return []
    rules = RULE_SETS[name](root, spec)
    if not hasattr(rules, "group"):
        return []
    return [f"warn  {gid}: {message}" for gid, prompt in prompts_by_gid.items() for message in rules.group(gid, prompt)]
