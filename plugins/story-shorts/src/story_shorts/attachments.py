"""What a shot or an image job names, against what it is sent: its characters, props and location.

A name in the words with no picture beside it is drawn from the words alone, so the prop changes size, design and
lettering from shot to shot. `table` gives one row per name; `prompts`, `frames --dry-run` and `shot --dry-run` print
it (`lines`), every run warns for what is missing (`warnings`), and a paid call that names a prop which has a locked
description and a hero image, and is sent without any image of it, is refused (`refusal`; --allow-missing-refs goes
on; a name matched only in its plural warns). A picture made from another counts what that one was made with: a start frame carries the prop it was built with.

A location's reference is never sent with a clay or a start frame (a set reference makes the take drift), so it is
only reported there. A location reference that was made with people in it is warned about (`people_warnings`), read
from the words of the job that made it: no detector."""
import contextlib
import io
import json
import re
from pathlib import Path
from typing import NamedTuple

from story_shorts import folders, look_light, video_inputs, video_models
from story_shorts.characters import _words, named_characters
from story_shorts.project import ProjectError, load_config
from story_shorts.prompt_check_types import Line
from story_shorts.props import (HERO, described_in, is_named, name_pattern, named_props, prop_locked, prop_names,
                                shot_action)
from story_shorts.variables import expand, read_md_section

_KINDS = {"character": folders.CHARACTERS, "prop": folders.PROPS, "location": folders.LOCATIONS}
_NOT_PICTURES = ("floor-plan",)  # a location's plan has no people to copy
_POSSESSIVE = re.compile(r"\b[\w-]+['\u2019]s\b")  # "a child's height": a size, not a person in the picture
_NO_PEOPLE = re.compile(r"\b(?:no|without|empty of|free of|zero)\s+(?:\w+\s+)?(?:people|persons?|characters?|figures?|"
                        r"one|humans?|crowds?|m[ae]n|wom[ae]n|child(?:ren)?)\b|\bnobody\b", re.I)
_PEOPLE = re.compile(r"\b(?:people|persons?|man|men|woman|women|child|children|boys?|girls?|figures?|crowds?|someone|"
                     r"somebody|humans?|family)\b", re.I)


class Row(NamedTuple):
    kind: str      # "character", "prop" or "location"
    name: str      # its folder under 02_references/
    images: list   # the reference names sent ("characters/mira/pose-sheet")
    state: str     # "sent", "carried" (by a picture it is made from), "missing", "frames only" or "set"
    refuses: bool  # a locked prop with a hero image, named as written, left out of a call that could carry it


def _ref(name) -> str:
    """A reference as shots.json names it: its path under 02_references/, without .png."""
    return str(name).replace("\\", "/").removeprefix("./").removeprefix(f"{folders.REFERENCES}/").removesuffix(".png")


def _under(refs, kind: str, name: str) -> list:
    base = f"{_KINDS[kind].removeprefix(folders.REFERENCES + '/')}/{name}/"
    return [r for r in refs if r.startswith(base)]


def _jobs(root: Path, file: str) -> list:
    """The jobs of a jobs file as written; [] when it is missing or unreadable."""
    try:
        jobs = json.loads((root / file).read_text(encoding="utf-8")).get("jobs", [])
        return [j for j in jobs if isinstance(j, dict) and isinstance(j.get("out"), str)]
    except (OSError, ValueError, AttributeError, TypeError):
        return []


def _carried(root: Path, paths, jobs: list) -> list:
    """The reference names that went into the pictures at `paths` (and into the pictures those were made from)."""
    from story_shorts.jobs import _sources  # lazily: jobs imports this module

    by_out = {j["out"].replace("\\", "/"): j for j in jobs}
    todo, seen, refs = list(paths), set(), []
    while todo:
        path = todo.pop().replace("\\", "/")
        if path in seen or path not in by_out:
            continue
        seen.add(path)
        for source in _sources(by_out[path]):
            refs.append(_ref(source))
            todo.append(source)
    return refs


def _removed(folder: Path, text: str) -> bool:
    """True when `text` only takes the named thing out of the picture ("the cup is gone")."""
    from story_shorts.jobs import _only_removed, _removes  # lazily: jobs imports this module

    if folder.parent.name != Path(folders.PROPS).name:
        return _only_removed(folder, text)
    pattern = "|".join(name_pattern(n) for n in prop_names(folder))  # its names are in prop.md, not character.md
    clauses = [c for c in re.split(r"[.;,!?\n]+", text) if re.search(rf"\b(?:{pattern})\b", c, re.I)]
    return bool(clauses) and all(_removes(c, pattern) for c in clauses)


def _place_named(root: Path, folder: Path, text: str) -> bool:
    """True when `text` names the location: by folder name, by the name in its location.md heading, or by its locked
    description pasted in (a `{VARIABLE}`)."""
    md = folder / "location.md"
    try:
        heading = re.search(r"^#\s*Location:\s*([^\n(<]+)", md.read_text(encoding="utf-8"), re.M)
    except (OSError, UnicodeDecodeError):
        heading = None
    names = [folder.name] + ([heading.group(1).strip()] if heading else [])
    if any(re.search(rf"\b{_words(n)}\b", text, re.I) for n in names if n):
        return True
    try:
        locked = read_md_section(root, f"@{md.relative_to(root).as_posix()}#Locked description")
    except (ProjectError, OSError, UnicodeDecodeError):
        return False
    return " ".join(locked.split())[:40] in " ".join(text.split()) if locked.strip() else False


def _rows(root: Path, text: str, characters: list, props: list, location: "Path | None", sent: list, carried: list,
          takes_refs: bool, set_ref: bool) -> list:
    rows = []
    for kind, dirs in (("character", characters), ("prop", props), ("location", [location] if location else [])):
        for folder in dirs:
            images = _under(sent, kind, folder.name)
            if images:
                state = "sent"
            elif _under(carried, kind, folder.name):
                state = "carried"
            elif kind == "location" and set_ref:
                state = "set"
            else:
                state = "missing" if takes_refs else "frames only"
            refuses = (kind == "prop" and state == "missing" and bool(prop_locked(root, folder))
                       and (folder / HERO).is_file()
                       and (is_named(folder, text, plural=False) or described_in(root, folder, text)))
            rows.append(Row(kind, folder.name, images, state, refuses))
    return rows


def _caps(root: Path, route: str):
    """(the model record of `route`, the backend), or (None, "") when the film's config cannot be read."""
    try:
        cfg = load_config(root)
        return video_models.video_model_for(cfg, route), cfg.backend
    except ProjectError:
        return None, ""


def _planned(root: Path, spec: dict, shot: dict) -> tuple:
    """(the reference names a call for this shot will send, the frames it sends, whether it can send references), as
    `story-shorts shot` chooses them from the shot's row."""
    route = shot.get("route", "blender")
    attach = [n for n in shot.get("attach") or [] if isinstance(n, str)]
    frames = [f"{folders.FRAMES}/{n}.png" for n in shot.get("frames") or [] if n != "-"]
    chain = bool(shot.get("chain"))
    if shot.get("group") and route == "frames":  # a group's call sends its own list, or its first member's frames
        from story_shorts import grouping  # lazily: only a grouped shot needs it

        members = grouping.members_of(spec, shot["group"])
        if members:
            attach = grouping.group_attach(spec, shot["group"])
            chain = bool(members[0].get("chain"))
            frames = [f"{folders.FRAMES}/{n}.png" for n in members[0].get("frames") or [] if n != "-"]
    caps, backend = _caps(root, route)
    starts = route == "frames" and bool(frames or chain)
    if starts and (backend == "gflow" or (caps and not caps.frames_with_refs)):
        return [], frames, False
    names, _sets, _review = video_inputs.split(attach, keep_sets=route == "frames" and not starts)
    if caps:
        if starts or route != "frames":  # characters first, then cut at the model's cap (shot._frame_refs)
            left = caps.max_images - (len(frames) + chain if starts else 0)
            names = video_inputs.characters_first(names)[:max(0, left)]
    return [_ref(n) for n in names], frames if starts else [], True


def shot_table(root, spec: dict, sid: str, *, sent=None, takes_refs: "bool | None" = None, prompt: str = "",
               action: "str | None" = None) -> list:
    """The rows of shot `sid`. `spec` is shots.json as read. `sent` are the image paths a call really sends (frames and
    references); without it they are worked out from the shot's row. `takes_refs` False says the call cannot send
    references at all (frames only). The names are read from `action` when given, else from the shot's action in
    shots.json, else from `prompt`."""
    from story_shorts import clay  # lazily: clay's imports reach this module

    root = Path(root)
    shot = look_light.merged(spec, sid)
    planned, frames, can = _planned(root, spec, shot)
    if sent is None:
        sent_names = planned
    else:
        rels = []
        for p in sent:
            p = Path(p)
            rels.append(p.relative_to(root).as_posix() if p.is_absolute() and p.is_relative_to(root) else p.as_posix())
        frames = [r for r in rels if r.startswith(f"{folders.FRAMES}/")]
        sent_names = [_ref(r) for r in rels if not r.startswith(f"{folders.FRAMES}/")]
    can = can if takes_refs is None else takes_refs
    action = action or shot_action(root, sid) or prompt
    try:
        with contextlib.redirect_stdout(io.StringIO()):  # it prints its own notes
            cast = clay._shot_character_names(root, sid)
    except (ProjectError, OSError, ValueError):
        cast = []
    characters = [d for n in cast if (d := root / folders.CHARACTERS / n).is_dir() and not _removed(d, action)]
    props = [d for d in named_props(root, action) if not _removed(d, action)]
    location = look_light.location_dir(root, shot.get("scene"))
    carried = _carried(root, frames, _jobs(root, f"{folders.FRAMES}/frames.json"))
    set_ref = shot.get("route", "blender") != "frames" or bool(frames)
    return _rows(root, action, characters, props, location, sent_names, carried, can, set_ref)


def job_table(root, job: dict, prompt: str, *, jobs: "list | None" = None, scene=None) -> list:
    """The rows of an image job whose expanded prompt is `prompt`. `jobs` are the file's jobs (for what a referenced
    frame was made with); `scene` is the location of the shot the job is built for, else one the prompt names. An edit
    job's subjects come with the image it edits."""
    from story_shorts.jobs import _sources, is_edit_job  # lazily: jobs imports this module

    root = Path(root)
    out = str(job.get("out", "")).replace("\\", "/")
    sources = [s.replace("\\", "/") for s in _sources(job)]
    sent = [_ref(s) for s in sources]

    def wanted(found: list) -> list:  # not the job that makes this thing's own reference, nor what it takes out
        return [d for d in found
                if not out.startswith(d.relative_to(root).as_posix() + "/") and not _removed(d, prompt)]

    location = look_light.location_dir(root, scene)
    if location is None:
        base = root / folders.LOCATIONS
        named = [d for d in (sorted(base.iterdir()) if base.is_dir() else [])
                 if d.is_dir() and not d.name.startswith("_") and _place_named(root, d, prompt)]
        location = named[0] if len(named) == 1 else None
    if location is not None and out.startswith(location.relative_to(root).as_posix() + "/"):
        location = None
    rows = _rows(root, prompt, wanted(named_characters(root, prompt)), wanted(named_props(root, prompt)), location,
                 sent, _carried(root, sources, jobs or []), True, False)
    if is_edit_job(job, prompt):
        rows = [r._replace(state="carried", refuses=False) if r.state == "missing" else r for r in rows]
    return rows


def table(root, job_or_shot, **kw) -> list:
    """The rows of a shot (its id) or of an image job (its dict, with "prompt"): see shot_table and job_table."""
    if isinstance(job_or_shot, str):
        spec = kw.pop("spec", None) or look_light.read_spec(root)
        return shot_table(root, spec, job_or_shot, **kw)
    return job_table(root, job_or_shot, kw.pop("prompt", job_or_shot.get("prompt", "")), **kw)


_STATE = {"carried": "in the picture it is made from", "missing": "MISSING", "frames only": "not sent: frames only",
          "set": "not sent (the clay or start frame fixes the set)"}


def lines(label: str, rows: list) -> list:
    """The printed table of one shot or job; [] when it names nothing."""
    if not rows:
        return []
    width = max(len(r.name) for r in rows)
    return [f"refs  {label}"] + [f"      {r.kind:<9}  {r.name:<{width}}  {', '.join(r.images) or _STATE[r.state]}"
                                 for r in rows]


def warnings(root, label: str, rows: list) -> list:
    """One `warn  <label>: ...` line per name with no picture of it."""
    out = []
    for r in rows:
        if r.state not in ("missing", "frames only"):
            continue
        if r.state == "frames only":
            fix = "this call sends frames only, so check that the start frame shows it"
        elif r.kind == "prop" and not (Path(root) / folders.PROPS / r.name / HERO).is_file():
            fix = f"it has no {HERO} yet: make it with `story-shorts refs` and attach it"
        else:
            fix = 'attach one (the "attach" list of the shot, or the job\'s "refs")'
        said = f"named but none of its images is sent; {fix}"
        out.append(Line("warn", label, f"{r.kind} {r.name} is {said}", shared=said, own=f"{r.kind} {r.name}"))
    return out


def refusal(label: str, rows: list, job: bool = False) -> "str | None":
    """Why a paid call for `label` is refused, or None. `job` says it is an image job, whose "refs" are paths in the
    film, where a shot's "attach" takes the name under 02_references/."""
    names = [r.name for r in rows if r.refuses]
    if not names:
        return None
    paths = [f"{folders.PROPS}/{n}/{HERO}" for n in names]
    wanted = ", ".join(f'"{p if job else _ref(p)}"' for p in paths)
    fix = (f"Add {wanted} to the job's \"refs\"" if job else
           f"Attach {wanted} (\"attach\" in {folders.PROMPTS}/shots.json, then `story-shorts prompts`; when it is "
           "listed already, the model's image cap left it out, so attach fewer images)")
    each, it = ("which has", "it") if len(names) == 1 else ("each of which has", "them")
    return (f"{label} names {', '.join(names)}, {each} a locked description and a hero image, but no image of {it} "
            f"is sent, so the model would draw {it} from words. {fix}, or pass --allow-missing-refs")


def _frame_job_rows(root: Path, job: dict, prompt: str, jobs: list) -> list:
    """job_table of one of frames.json's `jobs`, at the location of the shot it is built for."""
    spec = look_light.read_spec(root)
    sid = look_light.frame_job_shots(root, spec, jobs).get(job["id"], (None, None))[0]
    return job_table(root, job, prompt, jobs=jobs, scene=look_light.merged(spec, sid).get("scene") if sid else None)


def job_refusal(root, job: dict, prompt: str, jobs: list) -> "str | None":
    """Why `frames` will not make this job, or None. Prints nothing."""
    return refusal(job["id"], _frame_job_rows(Path(root), job, prompt, jobs), job=True)


def check_job(root, job: dict, prompt: str, jobs: list, dry_run: bool, allow: bool) -> "str | None":
    """What `frames` does with one image job before it is made: print its table (dry run) and its warnings, and return
    why it is refused, or None."""
    root = Path(root)
    jid = job["id"]
    rows = _frame_job_rows(root, job, prompt, jobs)
    why = refusal(jid, rows, job=True)
    out = lines(jid, rows) if dry_run else []
    quiet = [r for r in rows if not (r.refuses and not allow) and r.kind != "character"]  # FAIL lines say those
    out += warnings(root, jid, quiet) + people_warnings(root, jid, job.get("refs") or [])
    for line in out:
        print(line)
    return None if allow else why


def _job_words(root: Path, path: str) -> str:
    """The words of the job (refs.json's or frames.json's) that makes the image at `path`, variables filled in."""
    from story_shorts.jobs import load_spec  # lazily: jobs imports this module

    for file in (f"{folders.REFERENCES}/refs.json", f"{folders.FRAMES}/frames.json"):
        for job in _jobs(root, file):
            if job["out"].replace("\\", "/") != path:
                continue
            prompt = str(job.get("prompt", ""))
            try:
                prompt = expand(prompt, load_spec(root, Path(file))["variables"])
            except ProjectError:
                pass
            return " ".join([prompt, *(str(job[k]) for k in ("note", "notes") if job.get(k))])
    return ""


def people_warnings(root, label: str, refs) -> list:
    """A warning for each location reference in `refs` that was made with people in it."""
    root = Path(root)
    out = []
    for ref in dict.fromkeys(_ref(r) for r in refs):
        if not ref.startswith(f"{folders.LOCATIONS_DIR}/") or Path(ref).name.startswith(_NOT_PICTURES):
            continue
        words = _job_words(root, f"{folders.REFERENCES}/{ref}.png")
        if _NO_PEOPLE.search(words):  # the job asks for an empty place; what else it names is scale or layout
            continue
        words = _POSSESSIVE.sub(" ", words)
        found = [d.name for d in named_characters(root, words) if not _removed(d, words)]
        found += [m.group(0).lower() for m in _PEOPLE.finditer(words)]
        if found:
            out.append(f"warn  {label}: the location reference {ref} was made with people in it "
                       f"({', '.join(dict.fromkeys(found))}), and a model draws them again; attach a view with nobody "
                       "in it")
    return out


def report(root, spec: dict) -> list:
    """What `prompts` prints: each generated shot's table, then its warnings. `spec` is shots.json as read."""
    from story_shorts import shot_fields

    root = Path(root)
    out = []
    for raw in spec["shots"]:
        if shot_fields.is_edit_only(raw):
            continue
        sid = raw["id"]
        rows = shot_table(root, spec, sid)
        sent = _planned(root, spec, look_light.merged(spec, sid))[0]
        out += lines(sid, rows) + warnings(root, sid, rows) + people_warnings(root, sid, sent)
    return out
