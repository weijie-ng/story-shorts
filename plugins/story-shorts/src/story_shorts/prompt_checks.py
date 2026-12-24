"""The one runner for the advisory prompt checks that `story-shorts prompts` prints before it builds.

A model steers differently from the next one: Omni draws what a negative names, a HappyWan guide measured the
opposite. So each model family has its own rule set, and a shot is read by the rule set of the model that will
receive it. A family with no rule set gets no model checks; Omni's rules are never applied to another model.
The common rule set (COMMON) holds the checks that do not depend on the model: control tags and an empty SOUND
(wording_checks), an attach that lists an image made for review only (video_inputs), then look and light (look_light). Every shot, every group prompt and every edit instruction is
read by it, whatever its family, after the family's own messages.

Image prompts and narration have their own runners (`image_warnings`, `tts_warnings`) and rule-set tables
(IMAGE_RULE_SETS, TTS_RULE_SETS), keyed by the family of the model that receives them; `image_family` and
`tts_family` are the only places a model name becomes a family.

Every check is declared once, in the CHECKS of its module, with its scope ("any" or one family) and its source;
DECLARED gathers them. A message is a `Finding` that carries its check's id. A new check joins its module's CHECKS,
and the tests fail when a message has no declared check or a declared check has no source or no sample that trips it.

A rule set is a class built once per run as `Rules(root, spec)`, with `shot(raw, shot, texts, route)` returning the
messages for one shot (`raw` as written, `shot` with the defaults, `texts` its expanded text fields), and optionally
`group(gid, prompt)` for a group's prompt and `instruction(sid, name, text)` for an edit instruction. Add a model by
writing its rule set and one line in RULE_SETS.

A line starts "warn" (advice: it changes no exit code) or, for a check declared `blocks`, on a shot or a group,
"block": `prompts` then exits 1 and a paid `shot` refuses, both unless --allow-prompt-warnings."""
import re
from pathlib import Path

from story_shorts import (happywan_checks, image_checks, look_light, model_table, omni_checks, shot_fields, tts_checks,
                          video_inputs, video_models, wording_checks)
from story_shorts.project import ProjectError, load_config
from story_shorts.prompt_check_types import Check, Finding, Line
from story_shorts.variables import expand

RULE_SETS = {"Omni": omni_checks.Rules, "HappyWan": happywan_checks.Rules}  # the family name (the word in messages) -> its rule set
# image prompts (refs.json and frames.json jobs) and narration lines, keyed by the backend id of the model's record
IMAGE_RULE_SETS = {"gemini-images": image_checks.Rules, "openrouter-images": image_checks.Rules}
TTS_RULE_SETS = {model_table.TTS_BACKEND: tts_checks.Rules}
DECLARED = {c.id: c for module in (wording_checks, video_inputs, omni_checks, happywan_checks, look_light, image_checks,
                                   tts_checks)
            for c in module.CHECKS}
STRICT = False  # the tests set it: a message that is not a Finding of a declared check is then an error


class CommonRules:
    """The checks that fit every model, run in this order: the wording checks, the review-only attach check, then look and light. Each part has
    `shot`; `group` and `instruction` run on the parts that have them."""

    def __init__(self, root: Path, spec: dict):
        self.parts = [wording_checks.Rules(root, spec), video_inputs.Rules(root, spec), look_light.Rules(root, spec)]

    def shot(self, raw: dict, shot: dict, texts: dict, route: str) -> list:
        return [m for part in self.parts for m in part.shot(raw, shot, texts, route)]

    def group(self, gid: str, prompt: str) -> list:
        return [m for part in self.parts if hasattr(part, "group") for m in part.group(gid, prompt)]

    def instruction(self, sid: str, name: str, text: str) -> list:
        return [m for part in self.parts if hasattr(part, "instruction") for m in part.instruction(sid, name, text)]


COMMON = CommonRules  # the rule set every shot is read by, after its model's


def _declared(messages: list) -> list:
    """`messages` unchanged. Under STRICT, one that is not a Finding of a declared check raises."""
    if STRICT:
        for m in messages:
            if not (isinstance(m, Finding) and m.check in DECLARED):
                raise ValueError(f"prompt check message with no declared check: {m!r}")
    return messages


def _line(item: str, message) -> str:
    """One shot's or group's message as it is printed: "block" for a check that blocks, else "warn"."""
    blocks = isinstance(message, Finding) and message.check in DECLARED and DECLARED[message.check].blocks
    return Line("block" if blocks else "warn", item, message)


def blocking(root: Path, spec: dict, sids, prompts_by_gid: "dict | None" = None) -> list[str]:
    """The "block" lines of the shots `sids` (and of the group prompts given): what a paid call for them must not be
    sent with. `spec` is as prompts._load returns it."""
    named = set(sids)
    some = {**spec, "shots": [s for s in spec["shots"] if s["id"] in named]}
    lines = warnings(root, some) + group_warnings(root, spec, prompts_by_gid or {})
    return [line for line in lines if line.startswith("block ")]


def family(root: Path, route: str) -> str:
    """The family of the model that receives a shot on `route`, from the film's video-model record. A Blender shot is
    read by the restyle model's family. A film with no readable story-shorts.toml is read as Omni."""
    try:
        return video_models.video_model_for(load_config(root), route).family
    except ProjectError:
        return "Omni"


def edit_family(root: Path) -> str:
    """The family of the model that receives an edit instruction: the film's restyle model (see
    video_models.restyle_record), Omni when the film's config cannot be read."""
    try:
        return video_models.restyle_record(load_config(root)).family
    except ProjectError:
        return "Omni"


def edit_rules(root: Path, spec: dict):
    """The rule set of the model an edit instruction goes to; None for a family with no rule set."""
    name = edit_family(root)
    return RULE_SETS[name](root, spec) if name in RULE_SETS else None


def warnings(root: Path, spec: dict) -> list[str]:
    """The `warn  <SID>: <message>` (or `block <SID>: ...`) lines for every shot in file order, each shot read by its
    model's rule set.
    `spec` is as prompts._load returns it. A field that is not text is skipped, never an error."""
    from story_shorts.prompts import DEFAULT_ROUTE, PROMPT_FIELDS  # lazily: prompts imports this module

    defaults, variables = spec.get("defaults", {}), spec["variables"]
    rules, out, common = {}, [], COMMON(root, spec)
    for raw in spec["shots"]:
        if shot_fields.is_edit_only(raw):  # it has no prompt to read
            continue
        shot = {**defaults, **raw}
        route = shot.get("route", DEFAULT_ROUTE)
        name = family(root, route)
        if name in RULE_SETS and name not in rules:
            rules[name] = RULE_SETS[name](root, spec)
        texts = {key: re.sub(r"\s+", " ", expand(shot[key], variables)).strip()
                 for key, _label in PROMPT_FIELDS if isinstance(shot.get(key), str)}
        messages = rules[name].shot(raw, shot, texts, route) if name in RULE_SETS else []
        out += [_line(raw["id"], message) for message in _declared(messages + common.shot(raw, shot, texts, route))]
    return out


def group_warnings(root: Path, spec: dict, prompts_by_gid: dict) -> list[str]:
    """The `warn  <GID>: <message>` lines for each group prompt: the rules of the model that receives it (a rule set
    with no `group` method is skipped), then the common rules, which read it whatever its family."""
    if not prompts_by_gid:
        return []
    name = family(root, "frames")
    rules = RULE_SETS[name](root, spec) if name in RULE_SETS else None
    common = COMMON(root, spec)
    out = []
    for gid, prompt in prompts_by_gid.items():
        messages = rules.group(gid, prompt) if rules is not None and hasattr(rules, "group") else []
        out += [_line(gid, m) for m in _declared(list(messages) + common.group(gid, prompt))]
    return out


def instruction_warnings(root: Path, spec: dict) -> list[str]:
    """The `warn  <SID>: <message>` lines for each named edit instruction in a shot's "edits". An edit is a prompt sent
    to the restyle model, so that model's rule set reads it (if it reads instructions) and then the common rules. `story-shorts edit`
    reads the one it sends with `edit_text_warnings`."""
    edits = [(raw["id"], name, text) for raw in spec["shots"] if isinstance(raw.get("edits"), dict)
             for name, text in raw["edits"].items() if isinstance(text, str)]
    if not edits:
        return []
    rules, common = edit_rules(root, spec), COMMON(root, spec)
    out = []
    for sid, name, text in edits:
        out += _instruction_lines(rules, common, sid, name, text)
    return out


def _instruction_lines(rules, common, sid: str, name: str, text: str) -> list[str]:
    messages = rules.instruction(sid, name, text) if rules is not None and hasattr(rules, "instruction") else []
    return [Line("warn", sid, m) for m in _declared(list(messages) + common.instruction(sid, name, text))]


def edit_text_warnings(root: Path, sid: str, text: str, name: str = "") -> list[str]:
    """The `warn  <SID>: <message>` lines for an edit instruction that is about to be sent, whether it was named in
    shots.json or typed on the command line: the same rules `instruction_warnings` applies to the named ones. It reads
    only the text, so it needs no shots.json."""
    spec = {"shots": [], "variables": {}}
    return _instruction_lines(edit_rules(Path(root), spec), COMMON(Path(root), spec), sid, name, text)


def image_family(model: str) -> str:
    """The key of an image model's rule set: the backend id of its record (a model with no record: see
    `model_table.image_model`)."""
    return model_table.image_model(model).backend


def tts_family(model: str) -> str:
    """The key of a TTS model's rule set: its backend id (every TTS model the plugin sends to runs on one backend)."""
    return model_table.tts_backend(model)


def image_warnings(root: Path, spec: dict, jobs: list[dict], default_model: str, force: bool = False,
                   command: str = "refs") -> list[str]:
    """The `warn  <job id>: <message>` lines for image jobs, each read as the model will be sent it (the expanded
    prompt and the locked style where the engine appends it, see jobs.final_prompt) by the rule set of the family of
    the job's model. `spec` is a loaded jobs spec. A local job and a job with no prompt are not read. The wording rules
    skip a job whose image exists (without `force`): no call will be made for it. For `frames` (and `prompts`, which
    reads the frame jobs) every job built for a shot, made or not, is also read by look_light.ImageRules: it must
    paste the shot's mood key and the light state of its role, and a frame made without them says to remake it. The
    job-to-shot mapping reads every job of the spec, so `--only` gives the same answer as a full run. Advice only."""
    from story_shorts import jobs as jobs_mod  # lazily: jobs imports this module

    root = Path(root)
    rules, out = {}, []
    shot_rules = look_light.ImageRules(root, spec.get("jobs") or jobs) if command == "frames" else None
    for job in jobs:
        if any(k in job for k in jobs_mod.LOCAL_KEYS) or not isinstance(job.get("prompt"), str):
            continue
        made = (root / job["out"]).exists() and not force
        model = job.get("model", default_model)
        name = image_family(model)
        if (made or name not in IMAGE_RULE_SETS) and not shot_rules:
            continue
        try:
            prompt, edit = jobs_mod.final_prompt(job, spec.get("variables", {}), spec.get("style_suffix", ""))
        except ProjectError:
            continue  # an unknown variable is the run's own error, not advice
        messages = []
        if not made and name in IMAGE_RULE_SETS:
            if name not in rules:
                rules[name] = IMAGE_RULE_SETS[name](root, spec)
            messages += rules[name].job(job, prompt, edit, model)
        if shot_rules:
            messages += shot_rules.job(job, prompt, edit, made)
        out += [Line("warn", job["id"], m) for m in _declared(messages)]
    return out


def tts_warnings(root: Path, lines: list[dict], style: str, model: str = "") -> list[str]:
    """The `warn  <line id>: <message>` lines for narration lines, and `warn  voice: ...` for the locked voice paragraph
    (`style`, "" when it cannot be read). Advice only: no network call, and no change to what is recorded."""
    name = tts_family(model)
    if name not in TTS_RULE_SETS:
        return []
    rules = TTS_RULE_SETS[name](root, style)
    out = [f"warn  voice: {m}" for m in _declared(rules.voice())]
    for x in lines:
        out += [f"warn  {x['id']}: {m}" for m in _declared(rules.line(x))]
    return out
