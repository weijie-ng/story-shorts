"""The wording checks for image prompts: the jobs of refs.json and frames.json, read as the image model will receive
them (the expanded prompt, with the locked style appended where the engine appends it).

Every rule here comes from a failure the plugin has documented or measured; each says where in its CHECKS entry. A
rule that fits every image model is declared "any" and registered for each family in prompt_checks.IMAGE_RULE_SETS.

No negative-wording rule. Omni draws what a negative names, but nothing in this repo shows an image model doing
that, and the art-designer skill keeps style negatives ("not photorealistic", "No text, no watermark") on purpose.
A rule joins this file when a failure is documented or measured, never by carrying over a finding about a video model.
A size given as a percentage of the frame (camera skill: never from memory) is not a rule either: on 82 jobs of one
9:16 film it flagged 8 of 39 kept jobs, because a film's own safe margin and measured sizes read the same way.

`Rules.job(job, prompt, edit)` returns the messages for one image job. Advice only: they never change the exit code."""
import re

from story_shorts import model_table
from story_shorts.folders import CHARACTERS, FRAMES, PROPS
from story_shorts.prompt_check_types import Check, Finding

CAPS = re.compile(r"\b[A-Z]{3,}\b(?:[ \t]+\b[A-Z]{3,}\b)+")  # two or more ALL-CAPS words of three letters or more in a row
QUOTED = re.compile(r'"[^"\n]*"|“[^”\n]*”')  # text the picture is meant to hold is quoted
VARIABLE = re.compile(r"\{[A-Z0-9_]+\}")  # a variable the job has not expanded
EDIT_WORDS = re.compile(r"keep everything else|change only|only change|everything else (?:the same|unchanged|stays)", re.I)
NOT_SENT = re.compile(
    r"transparent (?:background|png)|alpha channel|layered (?:svg|psd|file|image)|separate layers|layer decomposition|"
    r"\binpaint|mask(?:ed)? edit|\bupscal\w*|(?:google|image) search|search grounding", re.I)
UPSCALE = re.compile(r"upscal", re.I)  # the NOT_SENT words a job's own size field answers
# any grey ground in the prompt's own words: "plain grey background", "pale gray backdrop", "light-grey ground", or
# a background sentence that names grey ("a background of plain grey"). A grey subject elsewhere ("a grey cat") is not one.
GREY_BACKGROUND = re.compile(
    r"\bgr[ae]y\b(?:[- ]\w+){0,2}[- ](?:background|backdrop|ground|studio|seamless)|"
    r"\b(?:background|backdrop|ground)\b[^.;\n]{0,40}\bgr[ae]y\b", re.I)
SHEET_FOLDERS = tuple(f"{p.rsplit('/', 1)[1]}/" for p in (CHARACTERS, PROPS))  # in the references: a sheet or hero image has a plain light-grey ground

CHECKS = [
    Check("I1", "image", "any",
          "art-designer sheet rule 3: never write panel names in CAPITALS in a prompt, or the model prints them",
          "documented", {"id": "J1", "out": f"{FRAMES}/J1.png", "prompt": "A sheet with FRONT VIEW and SIDE VIEW panels."}),
    Check("I2", "image", "any",
          'camera skill: without the "Edit" opening or "edit": true a job is not an edit job (it gets the style and is '
          "not compared with its source)", "documented",
          {"id": "J2", "out": f"{FRAMES}/J2.png", "refs": [f"{FRAMES}/a.png"],
           "prompt": "Keep its exact framing; change only the lamp. Keep everything else the same."}),
    Check("I3", "image", "any",
          'camera skill: an edit changes one thing and ends with "Keep everything else the same."; an edit that never '
          "says what stays comes back unchanged (jobs.UNCHANGED_BELOW catches that only after the call is billed)",
          "documented", {"id": "J3", "out": f"{FRAMES}/J3.png", "refs": [f"{FRAMES}/a.png"],
                         "prompt": "Edit of the first attached image: make it brighter."}),
    Check("I4", "image", "any",
          "art-designer skill, Do not use yet: transparent backgrounds, layers, mask editing, upscaling and "
          "search grounding are not sent by the plugin", "documented",
          {"id": "J4", "out": f"{FRAMES}/J4.png", "prompt": "A lamp on a transparent background."}),
    Check("I5", "image", "any",
          "art-designer sheet rule 1: character and prop images have a plain light-grey background (any plain grey ground the prompt words is read as asking for it)",
          "documented", {"id": "J5", "out": f"{CHARACTERS}/mira/sheet.png", "prompt": "A turnaround of Mira."}),
]


def _plain(prompt: str) -> str:
    return QUOTED.sub(" ", VARIABLE.sub(" ", prompt))


def _sheet_out(job: dict) -> bool:
    out = str(job.get("out", "")).replace("\\", "/")
    return any(f"/{folder}" in out or out.startswith(folder) for folder in SHEET_FOLDERS)


class Rules:
    """The image rules for one run (see prompt_checks.image_warnings)."""

    def __init__(self, root, spec: dict):
        self.root, self.spec = root, spec

    def job(self, job: dict, prompt: str, edit: bool, model: str = "") -> list[Finding]:
        """`prompt` is what the model is sent, `edit` whether the engine runs the job as an edit, `model` the image
        model it goes to (its record says which sizes the job's own `size` field can ask for)."""
        out = []
        if (m := CAPS.search(_plain(prompt))):
            out.append(Finding(f'the prompt writes "{m.group()}" in capitals; the model prints panel names and '
                               "labels it is given in capitals, so write them in lower case or leave them out", "I1"))
        if job.get("refs") and "edit" not in job and not edit and EDIT_WORDS.search(prompt):
            out.append(Finding('the prompt reads as an edit ("keep everything else", "change only") but the engine '
                               'does not run it as one: no "Edit" opening and no "edit": true, so it gets the style '
                               "paragraph and is not compared with its source", "I2"))
        if edit and not EDIT_WORDS.search(prompt):
            out.append(Finding('an edit job that never says what stays or what changes ("change only ...", "Keep '
                               'everything else the same."); an edit with no change comes back unchanged and is billed', "I3"))
        if (m := NOT_SENT.search(prompt)):
            sizes = list(model_table.image_model(model).sizes) if model and UPSCALE.match(m.group()) else []
            how = f"; the output size is the job's size field ({', '.join(sizes)})" if sizes else ""
            out.append(Finding(f'the prompt asks for "{m.group()}", which the plugin does not send to the image model{how}',
                               "I4"))
        if _sheet_out(job) and not edit and not GREY_BACKGROUND.search(prompt):
            out.append(Finding("a character or prop image whose prompt never asks for a plain light-grey background", "I5"))
        return out
