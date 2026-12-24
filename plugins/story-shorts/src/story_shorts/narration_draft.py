"""`story-shorts narrate --draft`: complete alternative versions of the whole narration, to choose from before
anything is recorded.

One paid text call to the review model. It is given the register (--style, else the brief's), the brief, the script
and every line with its word limit (its slot at the pace of speech, see narration_place) and what happens in its shot.
The reply is saved as qc/narration/draft_vN.json with the same versions, each read in order, in draft_vN.md. Each
returned line is checked against its limit. narration.json is never changed: the user picks, and the director writes."""
import json
import re
from itertools import count
from pathlib import Path

from story_shorts import film_facts, folders, narration_place, spend
from story_shorts.narrate import NARRATION_FILE, VO_DIR, WPS, _load_narration, _read_takes
from story_shorts.project import ProjectError, load_config, load_key
from story_shorts.review import GeminiReviewer, ReviewFailed

DEFAULT_SETS = 3
TEMPERATURE = 0.9  # the versions should differ
DRAFT_DIR = "qc/narration"
CONTEXT = (film_facts.BRIEF, f"{folders.STORY}/script.md")

SCHEMA = {
    "type": "object", "required": ["sets"],
    "properties": {"sets": {"type": "array", "items": {
        "type": "object", "required": ["name", "why", "lines"],
        "properties": {
            "name": {"type": "string"}, "why": {"type": "string"},
            "lines": {"type": "array", "items": {
                "type": "object", "required": ["id", "text"],
                "properties": {"id": {"type": "string"}, "text": {"type": "string"}}}}}}}}}

TASK = """Write the narration of a short film again. Register: {style}.
Give {sets} complete and clearly different versions of the whole narration, each with a short name and one sentence on
what sets it apart.
- Every version has every line id listed below, once each, in that order. It is heard from start to end as one script:
  read it through and change any line that sounds odd after the one before it.
- Keep each line within its word limit; the narrator says about {wps:g} words a second. Shorter is fine.
- Change the wording, not the events: each line keeps what it tells the story at that point.
- Write what a person would naturally say aloud. Never twist the word order to make a rhyme or a rhythm work.
- A line that must say a given word keeps it: that word is timed to an action on screen."""


def _plan(root: Path) -> "tuple[list, dict]":
    """(the lines in film order, {line id: Slot}) with every line taken as open to a rewrite."""
    from story_shorts import look_light  # lazily: it pulls in the image libraries

    lines = _load_narration(root)["lines"]
    if not lines:
        raise ProjectError(f"{NARRATION_FILE} has no lines: write them first")
    ids = {x["id"] for x in lines}
    found, errors = narration_place.slots(root, lines, _read_takes(root / VO_DIR), rewrite=ids)
    if errors:
        raise ProjectError("; ".join(errors.values()))
    slot = {s.id: s for s in found}
    order = look_light.order(look_light.read_spec(root))
    if all(x.get("shot") in order for x in lines):
        lines = sorted(lines, key=lambda x: (order.index(x["shot"]), slot[x["id"]].start_s))
    return lines, slot


def _anchor_word(line: dict) -> "str | None":
    return (narration_place.anchor_of(line) or {}).get("word")


def _prompt(root: Path, lines: list, slot: dict, style: str, sets: int) -> str:
    from story_shorts import shot_fields

    out = [TASK.format(style=style, sets=sets, wps=WPS)]
    for name in CONTEXT:
        if (root / name).is_file():
            out.append(f"--- {name} ---\n{(root / name).read_text(encoding='utf-8').strip()}")
    rows = ["--- The lines ---"]
    for x in lines:
        s = slot[x["id"]]
        limit = "no word limit known: keep about its length" if s.max_words is None else f"at most {s.max_words} words"
        rows.append(f"{x['id']} | shot {x.get('shot', '?')} | starts {s.start_s:.1f} s into the shot | {limit}")
        action = shot_fields.shot_entry(root, x.get("shot")).get("action")
        if isinstance(action, str) and action.strip():
            rows.append("  on screen: " + re.sub(r"\{(\w+)\}", r"\1", " ".join(action.split())))
        rows.append(f"  now: {json.dumps(x['text'], ensure_ascii=False)}")
        if x.get("delivery"):
            rows.append(f"  delivery: {x['delivery']}")
        if _anchor_word(x):
            rows.append(f'  must say the word "{_anchor_word(x)}"')
    return "\n\n".join([*out, "\n".join(rows)])


def check_set(root: Path, lines: list, slot: dict, texts: dict) -> list[str]:
    """What is wrong with one version, `texts` being {line id: words}: lines missing or unknown, over their limit,
    without the word their anchor lands on, or no longer fitting once the anchored lines have moved."""
    out = []
    missing = [x["id"] for x in lines if not texts.get(x["id"])]
    if missing:
        out.append(f"not complete: no line for {', '.join(missing)}")
    unknown = [i for i in texts if i not in slot]
    if unknown:
        out.append(f"unknown line id(s) {', '.join(unknown)}")
    rewritten, over = [], set()
    for x in lines:
        text, i = texts.get(x["id"]), x["id"]
        if not text:
            continue
        limit = slot[i].max_words
        if limit is not None and len(text.split()) > limit:
            out.append(f"{i}: {len(text.split())} words, limit {limit}")
            over.add(i)
        new = {**x, "text": text}
        try:
            narration_place.offset_s(root, new)
        except ProjectError:
            out.append(f'{i}: does not say "{_anchor_word(x)}", the word its anchor lands on')
            continue
        rewritten.append(new)
    found, _ = narration_place.slots(root, rewritten, {}, rewrite=set(slot))
    return out + [s.overrun() for s in found if s.id not in over and s.overrun()]


def _versions(reply: dict) -> list:
    """(name, why, {line id: words}) for each version in the reply; anything not of that shape is left out."""
    out = []
    for v in reply.get("sets") if isinstance(reply.get("sets"), list) else []:
        if isinstance(v, dict) and isinstance(v.get("lines"), list):
            texts = {str(x.get("id")): " ".join(str(x.get("text") or "").split())
                     for x in v["lines"] if isinstance(x, dict)}
            out.append((str(v.get("name") or "unnamed"), str(v.get("why") or ""), texts))
    return out


def _save(root: Path, record: dict) -> Path:
    """Write the paid reply to the next free qc/narration/draft_vN.json. N is free only when neither that file nor
    draft_vN.md, which the user may have marked up, is there."""
    folder = root / DRAFT_DIR
    folder.mkdir(parents=True, exist_ok=True)
    for n in count(1):
        path = folder / f"draft_v{n}.json"
        if path.with_suffix(".md").exists():
            continue
        try:
            with open(path, "x", encoding="utf-8", newline="\n") as f:
                json.dump(record, f, indent=2, ensure_ascii=False)
            return path
        except FileExistsError:
            continue


def run_draft(root, *, style: "str | None" = None, sets: int = DEFAULT_SETS, dry_run: bool = False,
              reviewer=None) -> "Path | None":
    """Ask for `sets` versions of the narration; returns the saved draft_vN.md (None on a dry run)."""
    root = Path(root)
    cfg = load_config(root)
    if sets < 1:
        raise ProjectError("--sets must be 1 or more")
    style = (style or "").strip() or film_facts.narration_register(root)
    if not style:
        raise ProjectError(f'no register to write in: give --style NAME, or fill the "Narration register" line of '
                           f"{film_facts.BRIEF}")
    lines, slot = _plan(root)
    prompt = _prompt(root, lines, slot, style, sets)
    price = cfg.prices["review_call"]
    model = cfg.models["review"]
    if dry_run:
        print(f"model {model}, register {style}, {sets} complete version(s) of {len(lines)} line(s)")
        for x in lines:
            limit = slot[x["id"]].max_words
            room = "no limit known (shot not planned, not recorded)" if limit is None else f"at most {limit} words"
            print(f"{x['id']} [{x.get('shot', '')}] {room}: {x['text']}")
        sent = [name for name in CONTEXT if (root / name).is_file()]
        print("sends, as one text call: " + ", ".join([*sent, "the lines", "each shot's action"]))
        print(spend.format_estimate([(f"narrate --draft: 1 call to {model}", price)], root, cfg))
        print("dry run: nothing sent")
        return None
    if reviewer is None:
        reviewer = GeminiReviewer(load_key(root), model, TEMPERATURE)  # a missing key stops before any work
    with spend.reserve(root, cfg, price, "narration draft"):
        try:
            reply = reviewer.review([], prompt, SCHEMA)
        except Exception as e:  # network, quota, or a reply that is not JSON
            if isinstance(e, ReviewFailed) and e.billed:
                spend.record(root, "narrate", "draft", price, "draft call, unusable reply")
            raise ProjectError(f"the draft call failed: {str(e)[:200] or type(e).__name__}") from None
        spend.record(root, "narrate", "draft", price, "draft call")  # money first: before the reply is saved
    saved = _save(root, {"style": style, "model": model, "sets_asked": sets,
                         "limits": {x["id"]: slot[x["id"]].max_words for x in lines},
                         "tokens": getattr(reviewer, "last_usage", None), "prompt": prompt, "reply": reply})
    shown = saved.relative_to(root).as_posix()
    versions = _versions(reply)
    if not versions:
        raise ProjectError(f"the reply holds no version of the narration; it is saved in {shown}")
    text = [f"# Narration draft, register: {style}", ""]
    for n, (name, why, texts) in enumerate(versions, 1):
        text += [f"## {n}. {name}", "", why, ""]
        for x in lines:
            words = texts.get(x["id"], "")
            limit = slot[x["id"]].max_words
            text.append(f"- {x['id']} [{x.get('shot', '')}] ({len(words.split())}/{'?' if limit is None else limit} "
                        f"words) {words or '(missing)'}")
        text += [f"- **check**: {p}" for p in check_set(root, lines, slot, texts)] + [""]
    if len(versions) < sets:
        text += [f"Only {len(versions)} of the {sets} versions asked for came back.", ""]
    md = saved.with_suffix(".md")
    md.write_text("\n".join(text), encoding="utf-8", newline="\n")
    print("\n".join(text))
    print(f"saved {md.relative_to(root).as_posix()} and {shown}")
    print(f"{NARRATION_FILE} is unchanged: put the lines the user picks in it, then run `story-shorts narrate "
          "--dry-run`")
    return md
