"""`story-shorts narrate`: the narration to one mono 48 kHz WAV per line, from Gemini TTS.

Input 01_story/narration.json: {"voice": "", "lines": [{"id": "N01", "shot": "S01", "offset_s": 0.3, "text": "..."}]}
Output 07_edit/vo/<id>.wav and 07_edit/vo/takes.json ({id: voice, model, text_sha1, dur_s, cost_usd}).
The style prompt is the quoted (>) paragraph under '## Locked voice' in 02_references/voice/narrator.md.
A line may give an "anchor" instead of "offset_s" (see narration_place); a line that will not fit its slot is
reported before it is recorded, in the dry run too. `--draft` writes no audio: it asks the review model for
alternative wordings (see narration_draft).
A line whose WAV exists with the same text is skipped, so approved lines never change unless --force or the
text changed. A line recorded again (--force, or its words changed) first moves its WAV to vo/_old/<id>-<stamp>.wav
and notes it under `old` in its takes.json entry. Auditions go to vo/audition/<voice>_<id>.wav (a repeated one moves the earlier to audition/_old/) and never touch
takes.json.
`--restore <id>` puts one of those earlier takes back, free."""
import hashlib
import json
import os
import re
import sys
import time
import wave
from pathlib import Path

from story_shorts import folders, prompt_checks, records, spend, versions
from story_shorts.project import ProjectError, find_root, load_config

VOICES = ("Zephyr Puck Charon Kore Fenrir Leda Orus Aoede Callirrhoe Autonoe Enceladus Iapetus Umbriel Algieba "
          "Despina Erinome Algenib Rasalgethi Laomedeia Achernar Alnilam Schedar Gacrux Pulcherrima Achird "
          "Zubenelgenubi Vindemiatrix Sadachbia Sadaltager Sulafat").split()
DEFAULT_VOICE = "Sulafat"  # described as "warm"
NARRATION_FILE = f"{folders.STORY}/narration.json"
STYLE_FILE = f"{folders.VOICE}/narrator.md"
STYLE_HEADING = "Locked voice"
VO_DIR = f"{folders.EDIT}/vo"
WPS = 2.0  # storybook pace, for estimates


def read_style(root: Path) -> str:
    """The quoted (>) text under '## Locked voice'."""
    path = Path(root) / STYLE_FILE
    if not path.is_file():
        raise ProjectError(f"{STYLE_FILE} not found: write the narrator's voice quote under '## {STYLE_HEADING}' first")
    quoted, inside = [], False
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("#"):
            if inside:
                break
            inside = line.lstrip("#").strip().lower() == STYLE_HEADING.lower()
        elif inside and line.startswith(">"):
            quoted.append(line[1:].strip())
    text = " ".join(quoted).strip()
    if not text or re.search(r"<[^>]+>", text):
        raise ProjectError(f"no filled-in quote under '## {STYLE_HEADING}' in {STYLE_FILE}")
    return text


def line_hash(x: dict) -> str:
    """Hash of the text, plus the delivery when the line has one."""
    d = (x.get("delivery") or "").strip()
    return hashlib.sha1((x["text"] + ("\n[delivery] " + d if d else "")).encode("utf-8")).hexdigest()


def line_style(style: str, x: dict) -> str:
    """The locked voice, plus the line's delivery as a lowercase phrase with no final full stop (prompt only)."""
    d = (x.get("delivery") or "").strip().rstrip(". ")
    d = d[:1].lower() + d[1:]
    return f"{style.strip().rstrip('. ')}; {d}" if d else style


def wav_seconds(path: Path) -> float:
    with wave.open(str(path)) as w:
        return w.getnframes() / w.getframerate()


def duration_warning(dur: float, text: str, delivery: str = "") -> "str | None":
    """Warn when the length does not fit the words (+/-30 %, +/-20 % with a delivery), or fits the delivery's words better."""
    delivery = (delivery or "").strip()
    tol = 0.20 if delivery else 0.30
    exp = len(text.split()) / WPS
    msg = None
    if exp and not (exp * (1 - tol) <= dur <= exp * (1 + tol)):
        msg = (f"{dur:.1f}s for {len(text.split())} words (expected ~{exp:.1f}s +/-{round(tol * 100)}%): "
               "listen for clipping or a skipped phrase")
    if delivery:
        dexp = len(delivery.split()) / WPS
        if abs(dur - dexp) < abs(dur - exp):
            msg = (msg + "; " if msg else "") + (f"closer to the delivery's length (~{dexp:.1f}s) than the text's "
                                                  f"(~{exp:.1f}s): the delivery may have been read aloud")
    return msg


def _load_narration(root: Path) -> dict:
    path = Path(root) / NARRATION_FILE
    if not path.is_file():
        raise ProjectError(f"{NARRATION_FILE} not found: write the narration lines first")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        for x in data["lines"]:
            x["id"], x["text"]
    except (ValueError, KeyError, TypeError):
        raise ProjectError(f'{NARRATION_FILE}: expected {{"voice": "", "lines": [{{"id": ..., "text": ...}}]}}') from None
    return data


def run_narrate(root, *, only=None, force=False, dry_run=False, audition=None, voices=None, tts=None,
               restore=None, take=None) -> list[str]:
    """Record (or dry-run, or audition) the narration; returns the ids recorded (or that would be)."""
    root = Path(root)
    cfg = load_config(root)
    data = _load_narration(root)
    if take and not restore:
        raise ProjectError("--take needs --restore")
    if restore:
        if force or only or audition or dry_run:
            raise ProjectError("--restore cannot go with --force, --only, --audition or --dry-run")
        restore_take(root, restore, take)
        return [restore]
    lines = data["lines"]
    voice = data.get("voice") or DEFAULT_VOICE
    ids = {x["id"] for x in lines}
    pick = set(audition) if audition else set(only) if only else None
    for i in sorted(pick or ()):
        if i not in ids:
            raise ProjectError(f"unknown line id {i} (not in {NARRATION_FILE})")
    todo = [x for x in lines if pick is None or x["id"] in pick]
    if audition and not voices:
        raise ProjectError("--audition needs --voices")
    for v in (voices if audition else [voice]):
        if v not in VOICES:
            raise ProjectError(f"unknown voice {v}. Choose from: {', '.join(VOICES)}")

    vo = root / VO_DIR
    takes_path = vo / "takes.json"
    takes = _read_takes(vo)
    price = cfg.prices["tts_per_s"]

    def have(x):
        return (vo / f"{x['id']}.wav").exists() and takes.get(x["id"], {}).get("text_sha1") == line_hash(x)

    def advise(style_text):  # advice before any call: the lines about to be recorded and the locked voice
        fresh = todo if audition else [x for x in todo if force or not have(x)]  # a line kept as it is costs nothing
        for line in prompt_checks.tts_warnings(root, fresh, style_text, cfg.models["tts"]):
            print(line)
        from story_shorts import narration_place  # it imports this module

        for line in narration_place.report(root, lines, takes, only={x["id"] for x in fresh}):
            print(line)

    if dry_run:
        est, ids_out = [], []
        print(f"model {cfg.models['tts']}, voice {voice}")
        try:
            advise(read_style(root))
        except ProjectError:  # the dry run needs no voice file: the lines are still read
            advise("")
        for x in todo:
            w = len(x["text"].split())
            s = w / WPS
            state = "have" if have(x) and not force else "todo"
            print(f"{x['id']} [{x.get('shot', '')}] {w:3d} words ~{s:4.1f}s {state}  {x['text']}")
            if audition:
                est.append((f"{x['id']} x {len(voices)} voices", s * price * len(voices)))
                ids_out.append(x["id"])
            elif state == "todo":
                est.append((x["id"], s * price))
                ids_out.append(x["id"])
        print(spend.format_estimate(est, root, cfg))
        return ids_out

    style = read_style(root)
    advise(style)
    if tts is None:
        from story_shorts.backends import tts_backend_for

        tts = tts_backend_for(cfg, root)

    if audition:
        out_dir = vo / "audition"
        out_dir.mkdir(parents=True, exist_ok=True)
        done = []
        for v in voices:
            for x in todo:
                dst = out_dir / f"{v}_{x['id']}.wav"
                part = dst.with_name(dst.stem + ".part.wav")
                with spend.reserve(root, cfg, _line_estimate(x, price), f"{x['id']} {v}"):
                    usd = tts.speak(x["text"], v, line_style(style, x), part)
                    spend.record(root, "narrate", x["id"], usd, f"audition {v}")
                if versions.place(part, dst):  # an earlier audition of the same voice and line is kept
                    print(f"{v}_{x['id']}: previous audition kept at {VO_DIR}/audition/_old/")
                print(f"{v}_{x['id']}: {wav_seconds(dst):.2f}s")
                done.append(x["id"])
        return done

    vo.mkdir(parents=True, exist_ok=True)
    recorded, total = [], 0.0
    for x in todo:
        i, wav = x["id"], vo / f"{x['id']}.wav"
        old = takes.get(i)
        if have(x) and not force:
            note = f" (existing take used voice {old['voice']})" if old.get("voice") != voice else ""
            print(f"{i}: skipped, up to date{note}")
            continue
        if wav.exists() and not old and not force:
            raise ProjectError(
                f"{i}: {VO_DIR}/{i}.wav exists with no takes.json entry. If `story-shorts narrate` made it and a "
                f"takes.json save failed, it is paid for: add the entry that the failed run printed to "
                f"{VO_DIR}/takes.json by hand. If it was made elsewhere, --force records the line again, which pays "
                "again")
        part = wav.with_name(wav.name + ".part.wav")
        with spend.reserve(root, cfg, _line_estimate(x, price), i):  # held until the spend line is written
            try:
                usd = tts.speak(x["text"], voice, line_style(style, x), part)
            except Exception as e:  # the backend's ProjectError too: name the line
                raise ProjectError(f"{i}: {e}") from None
            spend.record(root, "narrate", i, usd, voice)  # money first: the call is billed whatever happens next
            placed = False  # once the recording is at `wav`, the .part.wav is gone
            try:
                dur = wav_seconds(part)
                if dur <= 0:
                    part.unlink(missing_ok=True)
                    raise ProjectError(f"{i}: the audio is empty")
                aside = _swap_in(i, part, wav)
                placed = True
                warn = duration_warning(dur, x["text"], x.get("delivery"))
                if warn:
                    print(f"WARNING {i}: {warn}", file=sys.stderr)
                new = {"voice": voice, "model": cfg.models["tts"], "text_sha1": line_hash(x),
                       "dur_s": round(dur, 2), "cost_usd": usd}
                history = (old or {}).get("old", [])
                if aside:
                    kept = {k: v for k, v in (old or {}).items() if k != "old"}
                    new["old"] = history + [{"file": f"_old/{aside.name}", **kept}]
                elif history:
                    new["old"] = history
                takes[i] = new
                _save_takes(takes_path, takes, i)
            except ProjectError:
                raise
            except OSError as e:
                if placed:
                    raise ProjectError(_takes_unsaved(i, e, takes[i])) from None
                raise ProjectError(f"{i}: could not save the take ({e}); the recording is left at {part}") from None
        total += usd
        recorded.append(i)
        print(f"{i}: {dur:.2f}s, ~US${usd:.4f} ({voice})")
        if aside:
            print(f"{i}: previous take kept at {VO_DIR}/_old/{aside.name}")
    print(f"total ~US${total:.4f}")
    return recorded


def _read_takes(vo: Path) -> dict:
    path = vo / "takes.json"
    try:
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    except ValueError:
        raise ProjectError(f"{VO_DIR}/takes.json is not valid JSON; fix or remove it") from None


def _stamp_of(i: str, entry: dict) -> str:
    """The stamp in an earlier take's file name: _old/N02-<stamp>[-n].wav."""
    return Path(entry["file"]).stem[len(i) + 1:]


def restore_take(root, i: str, which: "str | None" = None) -> Path:
    """Put an earlier take of line `i` back (the newest, or the one whose _old file name has stamp `which`). Free:
    no API call. The take it replaces goes to _old/, so restoring twice swaps back and nothing is lost."""
    root = Path(root)
    data = _load_narration(root)
    line = next((x for x in data["lines"] if x["id"] == i), None)
    if line is None:
        raise ProjectError(f"unknown line id {i} (not in {NARRATION_FILE})")
    vo = root / VO_DIR
    wav = vo / f"{i}.wav"
    takes = _read_takes(vo)
    current = takes.get(i, {})
    history = current.get("old", [])
    if not history:
        raise ProjectError(f"{i}: no earlier take to put back (takes.json lists none for it)")
    if which is None:
        chosen = history[-1]
    else:
        chosen = next((h for h in history if _stamp_of(i, h) == which), None)
        if chosen is None:
            raise ProjectError(f"{i}: no earlier take named {which}. Earlier takes: "
                               + ", ".join(_stamp_of(i, h) for h in history))
    src = vo / chosen["file"]
    if not src.is_file():
        raise ProjectError(f"{i}: the earlier take's file {VO_DIR}/{chosen['file']} is missing")
    try:
        aside = _swap_in(i, src, wav, restoring=True)
    except OSError as e:
        raise ProjectError(f"{i}: could not put the earlier take back ({e}); nothing was changed") from None
    entry = {k: v for k, v in chosen.items() if k != "file"}
    rest = [h for h in history if h is not chosen]
    if aside:
        rest.append({"file": f"_old/{aside.name}", **{k: v for k, v in current.items() if k != "old"}})
    if rest:
        entry["old"] = rest
    takes[i] = entry
    try:
        _save_takes(vo / "takes.json", takes, i)
    except OSError as e:
        raise ProjectError(f"{i}: the earlier take is back at {VO_DIR}/{i}.wav but {VO_DIR}/takes.json was not "
                           f"updated ({e}). Replace the entry for the line with: {json.dumps({i: entry})}") from None
    note = f"; the take it replaced is at {VO_DIR}/_old/{aside.name}" if aside else ""
    made = "text_sha1" in entry  # an entry with only "file": --force moved a WAV that narrate did not make
    what = f" ({entry.get('voice', '?')}, {entry.get('dur_s', 0):.2f}s)" if made else ""
    print(f"{i}: put back the take from {_stamp_of(i, chosen)}{what}{note}")
    if not made:
        print(f"{i}: narrate did not make this take, so takes.json records no words or length for it and "
              "story-shorts timing refuses the line until it is recorded again. Run story-shorts narrate --dry-run "
              "first: a plain run records the line again and costs money.")
    elif entry["text_sha1"] != line_hash(line):
        print(f"{i}: these words differ from the line in narration.json. Run story-shorts narrate --dry-run first: "
              "a plain run records the line again and costs money. story-shorts timing refuses the line "
              "until the words match: put the old words back in narration.json (free) or record it again.")
    return wav


def _swap_in(i: str, part: Path, wav: Path, restoring: bool = False) -> "Path | None":
    """Put the new recording at `wav` (see versions.place). Returns where the old take went, or None when there
    was none."""
    try:
        return versions.place(part, wav)
    except versions.NotReturned as e:
        aside = e.aside
        if restoring:
            raise ProjectError(f"{i}: could not put the earlier take back ({e}), nor return the current take to "
                               f"its place. The current take is at {VO_DIR}/_old/{aside.name}: move it back to "
                               f"{VO_DIR}/{i}.wav by hand (takes.json still describes it), then run "
                               f"story-shorts narrate --restore {i} again. The earlier take is still at "
                               f"{VO_DIR}/_old/{part.name}") from None
        raise ProjectError(f"{i}: could not save the new take ({e}). The previous take is at "
                           f"{VO_DIR}/_old/{aside.name}; the new recording is at {part}") from None


def _save_takes(path: Path, takes: dict, i: str) -> None:
    """Save takes.json with the entry for line `i` merged into the file as it is on disk just now (see records)."""
    takes.update(records.update_json(path, lambda cur: cur.__setitem__(i, takes[i]), default=dict(takes), kind=dict))


def _takes_unsaved(i: str, err: OSError, entry: dict) -> str:
    """The failure when the recording is in place but takes.json could not be written. Not `--force`: that would
    record, and pay for, the line again. Nor a plain run: until the entry is in takes.json a run of the line (a
    changed line has an old entry, so the stop for a recording without one does not hold it) records it again."""
    return (f"{i}: the recording is paid for and saved at {VO_DIR}/{i}.wav, but {VO_DIR}/takes.json was not updated "
            f"({err}). Add this entry to {VO_DIR}/takes.json by hand, or replace the entry the line already has: "
            f"{json.dumps({i: entry})}. Do not use --force: it records, and pays for, the line again. Do not run the line "
            f"again, with or without --force, until the entry is in {VO_DIR}/takes.json: a run before that records it, "
            "and pays for it, again")


def _line_estimate(x: dict, price: float) -> float:
    """What the dry run estimates for one line: its words at WPS, at the TTS price per second."""
    return len(x["text"].split()) / WPS * price


def split_ids(s: "str | None") -> "list[str] | None":
    return [p.strip() for p in s.split(",") if p.strip()] if s else None


def register(sub) -> None:
    p = sub.add_parser("narrate", help=f"Record the narration lines with Gemini TTS into {folders.EDIT}/vo/.")
    p.add_argument("--only", help="comma-separated line ids")
    p.add_argument("--force", action="store_true", help="re-record lines that already have a WAV (the old take moves to vo/_old/)")
    p.add_argument("--dry-run", action="store_true", help="list lines, words and the estimated cost; no API call")
    p.add_argument("--audition", help='line ids to try in several voices, e.g. "N01,N05"')
    p.add_argument("--restore", metavar="ID", help="put an earlier take of this line back, free; the take it "
                   "replaces goes to vo/_old/")
    p.add_argument("--take", help="with --restore: which earlier take, by the stamp in its _old file name "
                   "(default: the newest)")
    p.add_argument("--voices", help='voices for --audition, e.g. "Sulafat,Achird,Kore"')
    p.add_argument("--draft", action="store_true", help="ask the review model for complete alternative versions of "
                   "the whole narration (paid); narration.json is never changed")
    p.add_argument("--style", help="with --draft: the narration register to write in, e.g. rhyme (default: the "
                   "brief's Narration register line)")
    p.add_argument("--sets", type=int, help="with --draft: how many complete versions (default 3)")


def run(args) -> int:
    if args.draft:
        clash = [f"--{name}" for name in ("only", "force", "audition", "voices", "restore", "take")
                 if getattr(args, name)]
        if clash:
            raise ProjectError(f"--draft cannot go with {', '.join(clash)}")
        from story_shorts import narration_draft

        narration_draft.run_draft(find_root(), style=args.style, dry_run=args.dry_run,
                                  sets=narration_draft.DEFAULT_SETS if args.sets is None else args.sets)
        return 0
    if args.style is not None or args.sets is not None:
        raise ProjectError("--style and --sets need --draft")
    run_narrate(find_root(), only=split_ids(args.only), force=args.force, dry_run=args.dry_run,
                audition=split_ids(args.audition), voices=split_ids(args.voices), restore=args.restore, take=args.take)
    return 0
