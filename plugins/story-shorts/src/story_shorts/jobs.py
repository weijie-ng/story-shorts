"""Job engine behind `refs` and `frames`: a jobs file is a list of image jobs run in order.

Job types: image generation (prompt, optional refs), and the local jobs compose, lineup,
floorplan and crop, which never call a model and are rebuilt on every run. A picture of theirs that holds a fix
`fix-frame apply` put there is kept instead, until `--force` rebuilds it and moves it to _old/. Every path in a jobs
file is relative to the project root.
"""
import hashlib
import io
import json
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from story_shorts import attachments, conformance, face_refs, media, model_table, prompt_checks, spend, versions
from story_shorts.characters import clauses_naming, named_characters
from story_shorts.fix_frame import applied_fix, note_picture
from story_shorts.backends import ImageBackend, image_backend_for
from story_shorts.narrate import split_ids  # the one comma-list parser: narrate --only uses it too
from story_shorts.project import ProjectError, load_config
from story_shorts.variables import expand, read_md_section, refs_of, resolve_variables

LOCAL_KEYS = ("compose", "lineup", "floorplan", "crop")
ATTEMPTS = 3
# An edit whose result differs from its input by less than this (largest mean grey difference of any cell of an
# 8 by 8 grid, on 0 to 255) changed nothing. First setting: the issue measured a whole-image mean difference of
# about 4 for an unchanged result and about 45 for a real change; adjust it when real edits are caught. The
# measure is the largest cell of a grid, not the whole-image mean the issue quotes, so its numbers differ.
UNCHANGED_BELOW = 8.0
UNCHANGED_SIZE = 64
UNCHANGED_GRID = 8


@dataclass
class JobResult:
    id: str
    out: str
    status: str  # built | saved | kept | skip | fail | planned | wait
    note: str = ""
    usd: float = 0.0


def load_spec(root: Path, path: Path) -> dict:
    """Read a jobs file. "variables_from" merges that file's variables and style_suffix
    underneath this file's own; variables and style_suffix come back resolved."""
    root = Path(root)
    path = Path(path)
    path = path if path.is_absolute() else root / path
    try:
        spec = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ProjectError(f"jobs file not found: {path}") from None
    except json.JSONDecodeError as e:
        raise ProjectError(f"{path.name} is not valid JSON: {e}") from None
    check_jobs(spec, path.name)
    return resolve_spec(root, spec)


def check_jobs(spec, name: str) -> None:
    """A jobs file is an object whose "jobs" (if given) is a list of objects, each with a string "id" and "out"."""
    if not isinstance(spec, dict):
        raise ProjectError(f'{name}: expected a JSON object with a "jobs" list')
    jobs = spec.get("jobs", [])
    if not isinstance(jobs, list):
        raise ProjectError(f'{name}: "jobs" must be a list of job objects')
    for n, job in enumerate(jobs, 1):
        if not isinstance(job, dict):
            raise ProjectError(f'{name}: job {n} must be an object with an "id" and an "out"')
        for key in ("id", "out"):
            if not isinstance(job.get(key), str) or not job[key].strip():
                which = job["id"] if key == "out" else n
                raise ProjectError(f'{name}: job {which} needs a string "{key}"')


def resolve_spec(root: Path, spec: dict, read_style: bool = True) -> dict:
    """The part of load_spec after reading the file: merge "variables_from" and resolve.
    read_style=False leaves style_suffix unread (prompts never uses it)."""
    root = Path(root)
    variables, style = {}, ""
    base_ref = spec.get("variables_from")
    if base_ref:
        try:
            base = json.loads((root / base_ref).read_text(encoding="utf-8"))
        except FileNotFoundError:
            raise ProjectError(f"variables_from file not found: {base_ref}") from None
        except json.JSONDecodeError as e:
            raise ProjectError(f"variables_from file {base_ref} is not valid JSON: {e}") from None
        if not isinstance(base, dict):
            raise ProjectError(f"variables_from file {base_ref}: expected a JSON object")
        variables.update(base.get("variables", {}))
        style = base.get("style_suffix", "")
    variables.update(spec.get("variables", {}))
    style = spec.get("style_suffix", style)
    if style.startswith("@"):
        style = read_md_section(root, style) if read_style else ""
    spec["variable_refs"] = refs_of(variables)  # where each resolved text came from (prompts' wording checks name it)
    own = spec.get("variables", {})
    spec["variable_files"] = {k: None if k in own else base_ref for k in variables}  # None: this file's own
    spec["variables"] = resolve_variables(root, variables)
    spec["style_suffix"] = style
    return spec


_INPUT_SHAPES = {"lineup": '{"items": [{"image": "<path>", "height_cm": 30}]}', "floorplan": '"<path>"',
                 "crop": '{"image": "<path>", "box": [left, top, right, bottom]}', "compose": '["<path>", ...]',
                 "refs": '["<path>", ...]'}


def _sources(job: dict) -> list[str]:
    """The images a job is made from, as it names them; a ProjectError naming the job when they are not paths."""
    key = next((k for k in ("lineup", "floorplan", "crop", "compose") if k in job), "refs")
    try:
        if key == "lineup":
            found = [i["image"] for i in job[key]["items"]]
        elif key == "floorplan":
            found = [job[key]]
        elif key == "crop":
            found = [job[key]["image"]]
        else:
            found = job.get(key, [])
    except (KeyError, TypeError):
        found = None
    if not (isinstance(found, list) and all(isinstance(p, str) for p in found)):
        raise ProjectError(f'job {job.get("id") or job.get("out")}: "{key}" must be like {_INPUT_SHAPES[key]}, with '
                           "each path as text")
    return found


def is_edit_job(job: dict, prompt: str) -> bool:
    """An edit job changes the first attached image. `"edit": true` says so and `"edit": false` says not; without
    the key a job with refs is an edit when its prompt opens with the word "edit" (the camera skill teaches
    "Edit of the first attached image: change only ...")."""
    if "edit" in job:
        return bool(job["edit"])
    return bool(job.get("refs")) and re.match(r"\s*edit\b", prompt, re.I) is not None


def final_prompt(job: dict, variables: dict, style: str) -> tuple[str, bool]:
    """(the prompt the model is sent, whether the job runs as an edit) for an image job with a prompt: the expanded
    prompt, then the locked style where the engine appends it (not on an edit unless `"use_style": true`)."""
    prompt = expand(job["prompt"], variables)
    edit = is_edit_job(job, prompt)
    if style and job.get("use_style", not edit):
        prompt += " " + style
    return prompt, edit


def _removes(clause: str, pattern: str) -> bool:
    """True when the clause takes the named character out of the picture and shows it nowhere: every mention of
    the name is right after a removing word ("remove Pip", "without the Pip", "no Pip") or right before "is hidden"
    or "is gone". A possessive ("remove Pip's hat") is a mention that shows the character, so is any other mention:
    when in doubt the clause shows the character."""
    name = rf"(?P<n>(?:{pattern})\b(?!['’]s))"
    before = rf"\b(?:remove|removing|delete|erase|without|no)\s+(?:(?:the|a|an|any)\s+)?{name}"
    after = rf"{name}\s+(?:is|are|stays|remains|will be)?\s*(?:hidden|gone|removed|absent|out of frame|not visible)\b"
    covered = {m.span("n") for rx in (before, after) for m in re.finditer(rx, clause, re.I)}
    mentions = [m.span() for m in re.finditer(rf"\b(?:{pattern})\b", clause, re.I)]
    return bool(covered) and all(m in covered for m in mentions)


def _only_removed(folder: Path, prompt: str) -> bool:
    clauses = clauses_naming(folder, prompt)
    return clauses is not None and all(_removes(c, p) for c, p in clauses)


def missing_character_refs(root: Path, job: dict, prompt: str) -> list:
    """The characters (folder names) that `prompt` names and that have reference images, none of which is in the
    job's refs. A job that makes a character's own reference (its output is in that folder) is not checked, and
    nor is a character the prompt only removes or hides."""
    refs = {r.replace("\\", "/") for r in job.get("refs", [])}
    out = str(job["out"]).replace("\\", "/")
    missing = []
    for d in named_characters(root, prompt):
        rel = d.relative_to(root).as_posix() + "/"
        if not out.startswith(rel) and not any(r.startswith(rel) for r in refs) and not _only_removed(d, prompt):
            missing.append(d.name)
    return missing


def _largest_cell_difference(before, after) -> float:
    """The largest mean grey difference (0 to 255) over the cells of an 8 by 8 grid, both images at 64 by 64.
    The largest cell, not the whole-image mean: a real edit of a small area barely moves the mean."""
    import numpy as np

    def grey(img):
        return np.asarray(img.convert("L").resize((UNCHANGED_SIZE, UNCHANGED_SIZE)), dtype=float)

    diff = np.abs(grey(before) - grey(after))
    n = UNCHANGED_SIZE // UNCHANGED_GRID
    return float(diff.reshape(UNCHANGED_GRID, n, UNCHANGED_GRID, n).mean(axis=(1, 3)).max())


def _edit_difference(source: Path, result):
    """How far an edit's result is from the image it edited, or None when the source cannot be read as an image."""
    try:
        with media.open_upright(source) as before:
            return _largest_cell_difference(before, result)
    except Exception:
        return None


def _save_replacing(img, out: Path, save):
    """Save `img` as `out`. An image already there (a `--force` run) is first moved to _old/ in the same folder,
    so a replaced version has one home. Called only once the new image is generated and decoded, so a failed call
    replaces nothing. When the save fails the old image goes back. Returns an error text or None, as `save` does."""
    moved = None
    if out.exists():
        moved = versions.old_name(out)
        moved.parent.mkdir(parents=True, exist_ok=True)
        out.replace(moved)
    try:
        err = save(img, out)
    except BaseException:
        _put_back(moved, out)
        raise
    if err:
        _put_back(moved, out)
    return err


def _save_aside(img, out: Path, save) -> "Path | None":
    """Keep a result refused as unchanged at _old/<name>.unchanged<suffix> beside `out`, so the user can look at
    what was paid for; an earlier one there gets a stamped name first. Returns the path, or None when it could
    not be written."""
    aside = out.parent / "_old" / f"{out.stem}.unchanged{out.suffix}"
    try:
        aside.parent.mkdir(parents=True, exist_ok=True)
        if aside.exists():
            aside.replace(versions.stamped(aside))
        return None if save(img, aside) else aside
    except Exception:
        return None


def _put_back(moved, out: Path) -> None:
    if moved is not None and not out.exists():
        moved.replace(out)


def _build_local(root: Path, job: dict):
    from PIL import Image

    from story_shorts import lineup as lu

    if "floorplan" in job:
        from story_shorts import floor_plan

        def resolve(ref):
            try:
                return read_md_section(root, ref)
            except ProjectError as e:
                raise OSError(str(e)) from None

        svg, sheet, drift = floor_plan.build(root / job["floorplan"], resolve=resolve)
        (root / job["out"]).parent.mkdir(parents=True, exist_ok=True)
        (root / job["out"]).with_suffix(".svg").write_text(svg, encoding="utf-8")
        for k in drift:
            msg = k if k.startswith("could not") else f"'{k}' is on the plan but missing from the written layout"
            print(f"warn   {job['id']}: {msg}")
        plan = json.loads((root / job["floorplan"]).read_text(encoding="utf-8"))
        for msg in floor_plan.door_notes(plan) + floor_plan.threshold_notes(plan):
            print(f"note   {job['id']}: {msg}")
        return sheet
    if "lineup" in job:
        return lu.lineup(root, job, Image)
    if "crop" in job:  # {"image": path, "box": [left, top, right, bottom] in pixels}
        return media.open_upright(root / job["crop"]["image"]).convert("RGB").crop(tuple(job["crop"]["box"]))
    return lu.compose(root, job, Image)


def _made_from(root: Path, job: dict) -> dict:
    """What a local job's picture is built from: a hash of the job's own settings and one of each source file."""
    def digest(data: bytes) -> str:
        return hashlib.sha256(data).hexdigest()

    settings = {k: v for k, v in job.items() if k not in ("id", "out")}
    return {"job": digest(json.dumps(settings, sort_keys=True).encode("utf-8")),
            "sources": {p: digest((root / p).read_bytes()) if (root / p).is_file() else None for p in _sources(job)}}


def _behind(root: Path, job: dict, was: dict) -> str:
    """What to say about a kept picture built from `was`: "" while the job would still build from the same."""
    if not was:
        return "there is no record of what it was built from, so it may be behind its job and sources"
    now = _made_from(root, job)
    changed = ["the job's settings"] if was.get("job") != now["job"] else []
    changed += [p for p, h in now["sources"].items() if was.get("sources", {}).get(p, h) != h]
    return f"it is behind: {', '.join(changed)} changed since it was built" if changed else ""


def _refusal(root: Path, job: dict, variables: dict, character_refs: bool, model: str = "", size: str = "") -> str | None:
    """Why a job is refused before any call (no prompt, more references than the model takes, a character named
    without a reference), else None. Only the job itself is judged: its inputs are not looked at."""
    if any(k in job for k in LOCAL_KEYS):
        return None
    if "prompt" not in job:
        return "no prompt"
    if why := face_refs.hero_refusal(root, job):
        return why
    prompt = expand(job["prompt"], variables)
    name = job.get("model", model)
    record = model_table.image_model(name)
    if record.max_refs and len(job.get("refs", [])) > record.max_refs:
        return f"{len(job['refs'])} references, but {name} takes at most {record.max_refs}; send fewer"
    if record.aspects and "aspect" in job and job["aspect"] not in record.aspects:
        return f"aspect {job['aspect']!r}, but {name} takes {', '.join(record.aspects)}"
    size = job.get("size", size)
    if record.sizes and size and size not in record.sizes:
        return f"size {size!r}, but {name} takes {', '.join(record.sizes)} (with a capital K)"
    if character_refs and not is_edit_job(job, prompt) and not job.get("no_character_refs"):
        lacking = missing_character_refs(root, job, prompt)
        if lacking:
            return (f"the prompt names {', '.join(lacking)} but no reference of theirs is attached; attach the "
                    'character sheet and the closest pose in "refs" (without it the model follows the words '
                    'alone and exaggerates them). If the job edits the attached frame, set "edit": true. '
                    '"no_character_refs": true is only for a silhouette or a figure too small to read')
    return None


def _late_producers(root: Path, job: dict, jobs: list[dict], at: int) -> dict:
    """The inputs of `jobs[at]` that do not exist and are made by a job listed after it: {path: producer id}. A run
    goes in order, so such a job cannot succeed: the producer has not run when it needs the input."""
    later = {}
    for j in jobs[at + 1:]:
        later.setdefault(root / j["out"], j["id"])
    earlier = {root / j["out"] for j in jobs[:at + 1]}
    return {p: later[root / p] for p in _sources(job)
            if not (root / p).exists() and root / p in later and root / p not in earlier}


def _late_note(job: dict, late: dict) -> str:
    return "; ".join(f"needs {p}, which job {by} makes later in this file: move {job['id']} after {by}"
                     for p, by in late.items())


def _dry_run_outlook(root: Path, jobs: list[dict], variables: dict, force: bool, character_refs: bool,
                     model: str = "", size: str = "", also=None) -> tuple:
    """(viable, failing) for a dry run, in the order of the jobs, as a real run goes. `viable` are the outputs a
    real run would make: the job is not refused and each of its inputs exists or is made by a job listed earlier
    that is itself viable. `failing` maps the output of every other job that would make none to why, so a
    dependant can say it waits for a job that fails."""
    def skipped(job):  # the image is already there and is not rebuilt
        if force or not (root / job["out"]).exists():
            return False
        return not any(k in job for k in LOCAL_KEYS) or applied_fix(root, root / job["out"]) is not None

    viable: set[Path] = set()
    failing = {}
    for at, job in enumerate(jobs):
        out = root / job["out"]
        if skipped(job):
            continue
        why = _refusal(root, job, variables, character_refs, model, size) or (also and also(job))
        late = _late_producers(root, job, jobs, at)
        if why:
            failing[out] = why
        elif late:
            failing[out] = _late_note(job, late)
        elif all((root / p).exists() or root / p in viable for p in _sources(job)):
            viable.add(out)
        else:
            failing[out] = "its own inputs are missing"
    return viable, failing


def run_job_list(root, spec: dict, jobs: list[dict], *, force=False, model=None, dry_run=False,
                 backend: ImageBackend | None = None, command="refs", on_saved=None,
                 character_refs=False, allow_missing_refs=False) -> list[JobResult]:
    """Run jobs in order. spec is a loaded spec (see load_spec). The backend is created lazily,
    at the first job that needs generation, so local-only runs work without an API key.
    on_saved(job), if given, runs right after each generated image is saved and its spend recorded.
    character_refs=True refuses (fails, with no call) an image job whose prompt names a character that has a
    references folder when none of that character's images is in the job's refs; `"no_character_refs": true`
    on a job opts out (for example a silhouette, or a character too small to read).
    For the `frames` command a job that names a locked prop with a hero image and attaches no image of it fails too,
    unless allow_missing_refs; a dry run prints each job's named-against-attached table."""
    from PIL import Image

    from story_shorts.lineup import save_atomic

    root = Path(root)
    cfg = load_config(root)
    default_model = model or spec.get("model") or cfg.models["image"]
    size = spec.get("image_size", cfg.image_size)
    variables = spec.get("variables", {})
    style = spec.get("style_suffix", "")
    backends: dict[str, ImageBackend] = {}  # by the backend id of the record
    results: list[JobResult] = []
    estimate: list[tuple[str, float]] = []

    for job in jobs:  # a job whose inputs are not paths stops the run here, before it is read any further
        _sources(job)

    def finish(job, status, note="", usd=0.0, line=None):
        results.append(JobResult(job["id"], job["out"], status, note, usd))
        if line:
            print(line)

    for line in prompt_checks.image_warnings(root, spec, jobs, default_model, force, command):  # advice first, before any refusal or call
        print(line)

    if not dry_run and backend is None:  # preflight: a missing key stops the run before any work or spend
        for job in jobs:
            if any(k in job for k in LOCAL_KEYS) or "prompt" not in job:
                continue
            if (root / job["out"]).exists() and not force:
                continue
            kind = model_table.image_model(job.get("model", default_model)).backend
            if kind not in backends:
                backends[kind] = image_backend_for(job.get("model", default_model), root)

    def unsent(job):  # a locked prop left out: the dependants of such a job wait too
        if command != "frames" or allow_missing_refs or "prompt" not in job or any(k in job for k in LOCAL_KEYS):
            return None
        return attachments.job_refusal(root, job, expand(job["prompt"], variables), spec.get("jobs") or jobs)

    viable, failing = _dry_run_outlook(root, jobs, variables, force, character_refs, default_model, size,
                                       unsent) if dry_run else (set(), {})
    made_by = {root / j["out"]: j["id"] for j in jobs}

    for at, job in enumerate(jobs):
        out = root / job["out"]
        local = any(k in job for k in LOCAL_KEYS)
        inputs = [root / p for p in _sources(job)]
        fixed = applied_fix(root, out) if local else None
        if fixed is not None and not force:  # before its sources are looked at: the picture stays whatever they are
            behind = _behind(root, job, fixed)
            note = (f"holds a fix applied with fix-frame, so it was not rebuilt{'; ' + behind if behind else ''}. To "
                    f"rebuild it without the fix, run again with --only {job['id']} --force (the fixed picture moves "
                    "to _old/)")
            finish(job, "kept", note, line=f"keep   {job['out']}: {note}")
            continue
        missing = [p for p in _sources(job) if not (root / p).exists() and root / p not in viable]
        late = _late_producers(root, job, jobs, at)
        if late:  # made by a job listed after this one: the dry run and the real run both fail it
            note = _late_note(job, late)
            rest = [p for p in missing if p not in late]
            if rest:
                note += f"; missing {', '.join(rest)}"
            finish(job, "fail", note, line=f"FAIL   {job['id']}: {note}")
            continue
        if missing and all(root / p in failing for p in missing):  # a dry run: made by a job that fails
            note = "; ".join(f"waits for {made_by[root / p]} ({p}), which fails: {failing[root / p]}" for p in missing)
            finish(job, "wait", note, line=f"wait   {job['id']}: {note}")
            continue
        if missing:
            note = f"missing {', '.join(missing)}"
            finish(job, "fail", note, line=f"FAIL   {job['id']}: {note}")
            continue
        job_model = job.get("model", default_model)

        if not local and out.exists() and not force:
            finish(job, "skip", "exists", line=f"skip   {job['out']} (exists)")
            continue
        if not local and "prompt" not in job:
            finish(job, "fail", "no prompt", line=f"FAIL   {job['id']}: no prompt")
            continue
        prompt = expand(job["prompt"], variables) if not local else ""
        edit = not local and is_edit_job(job, prompt)
        refusal = _refusal(root, job, variables, character_refs, job_model, size)
        # before a FAIL too: the dry run shows every job's table, except of a hero portrait that is never made (what it
        # attaches is no matter)
        if command == "frames" and not local and not face_refs.hero_refusal(root, job):
            why = attachments.check_job(root, job, prompt, spec.get("jobs") or jobs, dry_run, allow_missing_refs)
            refusal = refusal or why
        if refusal:
            finish(job, "fail", refusal, line=f"FAIL   {job['id']}: {refusal}")
            continue
        if character_refs and not local and job.get("no_character_refs"):  # the switch is never silent
            print(f"note: {job['id']}: the character reference check is switched off for this job "
                  "(no_character_refs)")
        if dry_run:
            over = "" if fixed is None else "; the fixed picture there moves to _old/"
            finish(job, "planned", line=f"plan   {job['out']} ({'local' + over if local else job_model})")
            if not local:
                estimate.append((job["id"], spend.estimate_image(cfg, job_model, job.get("size", size))))
            continue

        if local:
            try:  # a fixed picture that --force replaces goes to _old/; one that only holds an earlier build does not
                save = save_atomic if fixed is None else lambda img, to: _save_replacing(img, to, save_atomic)
                made_from = _made_from(root, job)
                err = save(_build_local(root, job), out)
                if not err:
                    note_picture(root, out, out.read_bytes(), {"made_from": made_from})
            except Exception as e:
                err = f"{type(e).__name__}: {str(e)[:300]}"
            if err:
                finish(job, "fail", err, line=f"FAIL   {job['id']}: {err}")
            else:
                note = "" if fixed is None else "the fixed picture moved to _old/"
                finish(job, "built", note, line=f"built  {job['out']}{f' ({note})' if note else ''}")
            continue

        prompt, _ = final_prompt(job, variables, style)  # an edit keeps the look of the image it edits
        if backend is not None:
            active = backend
        else:
            active = backends[model_table.image_model(job_model).backend]  # built by the preflight
        # one reservation per job: it covers the retries, and stays until the spend line is written
        with spend.reserve(root, cfg, spend.estimate_image(cfg, job_model, job.get("size", size)), job["id"]):
            data, usd, note = None, 0.0, ""
            aspect = job.get("aspect", cfg.aspect)  # a job without one has the film's shape
            for attempt in range(1, ATTEMPTS + 1):
                try:
                    data, usd = active.generate(job_model, inputs, prompt, aspect, job.get("size", size))
                    break
                except Exception as e:  # network / quota / safety errors
                    note = f"{type(e).__name__}: {str(e)[:300]}"
                print(f"retry  {job['id']} attempt {attempt}: {note}")
                if attempt < ATTEMPTS:  # no wait after the last attempt
                    time.sleep(5 * attempt)
            if data is None:
                finish(job, "fail", note, line=f"FAIL   {job['id']}: {note}")
                continue
            delta, extra = None, None
            try:
                img = Image.open(io.BytesIO(data))
                dims = f"{img.width}x{img.height}"
                result = conformance.check_image(img.width, img.height, aspect, model_table.image_model(job_model),
                                                 str(job.get("size", size)))
                extra = result.fields("image", job_model, str(job.get("size", size)))
                if edit and inputs and not job.get("allow_unchanged"):
                    delta = _edit_difference(inputs[0], img)
                if delta is not None and delta < UNCHANGED_BELOW:
                    err = None
                else:
                    err = _save_replacing(img, out, save_atomic)
            except Exception as e:
                dims, err = "", f"{type(e).__name__}: {str(e)[:300]}"
            if delta is not None and delta < UNCHANGED_BELOW:  # billed, and equal to an image the user already has
                spend.record(root, command, job["id"], usd, detail=f"{job_model}; billed, unchanged edit not saved",
                             extra=extra)
                aside = _save_aside(img, out, save_atomic)
                note = (f"the edit came back unchanged (largest difference {delta:.1f}, below {UNCHANGED_BELOW:g}) and "
                        'was not saved; say in the prompt what must change, or set "allow_unchanged": true on the job')
                if aside:
                    note += (f". The paid result is kept at {aside.relative_to(root).as_posix()}: if the edit is in "
                             "fact right, copy it over the output instead of paying again")
                finish(job, "fail", note, usd=usd, line=f"FAIL   {job['id']}: {note}")
                continue
            if err:  # the call was made and billed: the spend log says so even though no image was saved
                spend.record(root, command, job["id"], usd, detail=f"{job_model}; billed, image not saved: {err[:200]}")
                finish(job, "fail", err, usd=usd, line=f"FAIL   {job['id']}: {err}")
                continue
            spend.record(root, command, job["id"], usd, detail=job_model, extra=extra)
        price = f", US${usd:.3f}" if usd else ""
        if "size" in (extra or {}).get("off", ()):  # the backend's size for this label is not the one the record lists
            dims += " (expected " + " or ".join(extra["asked"]["expected_px"]) + ")"
        finish(job, "saved", usd=usd, line=f"saved  {job['out']} ({job_model}, {dims}{price})")
        if on_saved is not None:
            on_saved(job)

    if dry_run:
        print(spend.format_estimate(estimate, root, cfg))
    return results


def select_jobs(jobs: list[dict], only: str | None) -> list[dict]:
    """The jobs `--only` names, in the file's order: a comma-separated list, each entry matched as an exact id and,
    only when no job has that id, as text an id contains (`--only S05` runs every S05 job). An entry that matches
    nothing is an error naming it and the known ids, so a typo never ends in a run of nothing."""
    if only is None:
        return jobs
    entries = split_ids(only) or []
    known = [j["id"] for j in jobs]
    if not entries:
        raise ProjectError(f"--only names no job id; known ids: {', '.join(known) or 'none'}")
    chosen, unmatched = set(), []
    for entry in entries:
        hits = [i for i in known if i == entry] or [i for i in known if entry in i]
        chosen.update(hits)
        if not hits:
            unmatched.append(entry)
    if unmatched:
        raise ProjectError(f"--only {', '.join(unmatched)} matches no job; known ids: {', '.join(known) or 'none'}")
    return [j for j in jobs if j["id"] in chosen]


def run_jobs(root, jobs_path: Path, *, only=None, force=False, model=None, dry_run=False,
             backend: ImageBackend | None = None, command="refs", character_refs=False,
             allow_missing_refs=False) -> list[JobResult]:
    spec = load_spec(root, jobs_path)
    jobs = select_jobs(spec.get("jobs", []), only)
    return run_job_list(root, spec, jobs, force=force, model=model, dry_run=dry_run, backend=backend,
                        command=command, character_refs=character_refs, allow_missing_refs=allow_missing_refs)


def add_job_flags(parser) -> None:
    parser.add_argument("--only", help="one job id or a comma-separated list; an entry is an exact id, or when no "
                                       "job has that id, text its job ids contain; an entry that matches nothing is an error")
    parser.add_argument("--force", action="store_true", help="overwrite existing images, also one that holds a fix "
                                                             "applied with fix-frame (the replaced one goes to _old/)")
    parser.add_argument("--model", help="override the jobs file's model (a 'vendor/name' id runs on OpenRouter)")
    parser.add_argument("--dry-run", action="store_true", help="print the planned jobs and an estimate; spend nothing")


def run_command(args, jobs_file: str, command: str) -> int:
    """Shared body of `refs` and `frames`: exit 1 if any job failed."""
    from story_shorts.project import find_root

    root = find_root()
    results = run_jobs(root, Path(jobs_file), only=args.only, force=args.force, model=args.model,
                       dry_run=args.dry_run, command=command, character_refs=command == "frames",
                       allow_missing_refs=getattr(args, "allow_missing_refs", False))
    failed = [r for r in results if r.status == "fail"]
    if failed:
        print(f"{len(failed)} job(s) failed: {', '.join(r.id for r in failed)}", file=sys.stderr)
        return 1
    return 0
