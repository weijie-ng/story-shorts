"""`story-shorts music`: one instrumental background track for the film, from Google's Lyria (paid).

Only the mood and the length go to Google, inside the fixed words of PROMPT: nothing else of the film. The mood is
--mood, else the brief's "Music / sound mood" line; the length is --seconds, else the latest cut's. "Instrumental"
and the length are asked in words, not set, so the track is listened to before it goes under the film.

The money is logged before anything is written. A track is saved as 07_edit/music/music_vN.wav (or .mp3) with its
notes in music_vN.md; a reply with no audio that can be read is kept whole as music_vN.reply.json. Numbers count up,
so no version is overwritten, and nothing is retried."""
import math
import re
from datetime import datetime, timezone
from pathlib import Path

from story_shorts import film_facts, folders, known_flaws, media, spend
from story_shorts.project import ProjectError, find_root, load_config

MUSIC_DIR = f"{folders.EDIT}/music"
MIN_S, MAX_S = 45, 300  # Google's page: Lyria 4 makes about 45 seconds to 5 minutes
# Provisional wording: the one live call was worded differently
PROMPT = ("Instrumental background music for a short film, about {seconds} seconds long. Mood and sound: {mood}. "
          "Keep it quiet, even and sparse under a speaking voice, with a soft ending. Instrumental only, no vocals.")
_NUMBERED = re.compile(r"music_v(\d+)\.")


def next_number(folder: Path) -> int:
    """One above the highest version of any file there."""
    found = [int(m.group(1)) for p in Path(folder).glob("music_v*") if (m := _NUMBERED.match(p.name))]
    return max(found, default=0) + 1


def _length(root: Path, seconds: "int | None") -> tuple:
    """(the film's length in seconds, where it came from): --seconds, else the latest cut."""
    if seconds is not None:
        if seconds < 1:
            raise ProjectError("--seconds must be above zero")
        return seconds, "--seconds"
    cut = known_flaws.latest_cut(root)
    if cut is None:
        raise ProjectError(f"no rough cut in {folders.EDIT}/ to take the length from: pass --seconds N")
    return math.ceil(round(media.clip_duration(cut), 1)), cut.name


def _save(folder: Path, reply, notes: str) -> Path:
    """Write the reply under the next free number: the audio with its notes, or the whole body when it holds none.
    Each file is created exclusively, so two runs never share a number."""
    ext = ".reply.json" if not reply.audio else ".wav" if reply.audio.startswith(b"RIFF") else ".mp3"
    n = next_number(folder)
    while True:
        path = folder / f"music_v{n}{ext}"
        try:
            with path.open("xb") as f:
                f.write(reply.audio or reply.raw)
            break
        except FileExistsError:
            n += 1
    if reply.audio:
        with path.with_suffix(".md").open("x", encoding="utf-8", newline="\n") as f:
            f.write(f"# {path.name}\n\n{notes}")
    return path


def run_music(root, *, mood=None, seconds=None, dry_run=False, backend=None) -> "Path | None":
    """Make (or price, with `dry_run`) one track; returns the saved file, None for a dry run."""
    root = Path(root)
    cfg = load_config(root)
    mood = " ".join((film_facts.music_mood(root) if mood is None else mood).split()).rstrip(". ")
    if not mood:
        raise ProjectError(f'no mood to ask for: fill the "**Music / sound mood:**" line of {film_facts.BRIEF}, or '
                           'pass --mood "..."')
    film_s, source = _length(root, seconds)
    asked = min(max(film_s, MIN_S), MAX_S)
    prompt = PROMPT.format(seconds=asked, mood=mood)
    model, price = cfg.models["music"], cfg.prices["music_call"]
    folder = root / MUSIC_DIR

    print(f"model {model}, asking for {asked} s (film: {film_s} s, from {source})")
    if film_s < MIN_S:
        print(f"Lyria makes about {MIN_S} s at least; export cuts the track to the film")
    elif film_s > MAX_S:
        print(f"Lyria makes {MAX_S} s at most; export repeats a track far shorter than the film")
    print(f"prompt: {prompt}")
    print("the prompt's wording and how closely the length is kept are provisional")
    if dry_run:
        print(f"would save {MUSIC_DIR}/music_v{next_number(folder)}.wav")
        print(spend.format_estimate([("music, 1 track", price)], root, cfg))
        return None

    if backend is None:
        from story_shorts.backends import music_backend_for

        backend = music_backend_for(cfg, root)
    folder.mkdir(parents=True, exist_ok=True)  # before the money: a folder that cannot be made stops the run unpaid
    with spend.reserve(root, cfg, price, "music"):
        reply = backend.compose(prompt)
        job = f"interaction {reply.interaction_id}" if reply.interaction_id else "no interaction id"
        spend.record(root, "music", "music", price,  # money first: an accepted request counts as billed
                     f"{model}, {job}" if reply.audio else f"billed, no audio saved: {model}, {job}")

    said = "\n\n".join(reply.texts)
    notes = (f"- **Model:** {model}\n- **Made:** {datetime.now(timezone.utc):%Y-%m-%d} (UTC), {job}\n"
             f"- **Logged cost:** US${price:.2f}\n- **Asked length:** {asked} s\n"
             f"- AI-generated, with Google's SynthID watermark\n\n## Prompt\n\n{prompt}\n"
             + (f"\n## The model's text\n\n{said}\n" if said else ""))
    try:
        path = _save(folder, reply, notes)
    except OSError as e:
        raise ProjectError(f"the call is paid and logged, but its reply could not be saved in {MUSIC_DIR}/: {e}") from None
    if not reply.audio:
        status = f" (status {reply.status!r})" if reply.status else ""
        raise ProjectError(f"no audio could be read from the reply{status}. The call is logged as billed "
                           f"(US${price:.2f}) and the whole reply is kept at {MUSIC_DIR}/{path.name}. Check your "
                           "Google billing; nothing is retried.")
    try:
        got = f"{media.clip_duration(path):.1f} s"
    except ProjectError:
        got = "length not read"
    print(f"{MUSIC_DIR}/{path.name}: {got} (asked {asked} s), US${price:.2f}")
    if reply.status not in ("", "completed"):
        print(f"the reply's status is {reply.status!r}: the track may be incomplete")
    print("listen to it before you use it, for singing or speech: instrumental and length are requests, not settings")
    return path


def register(sub) -> None:
    p = sub.add_parser("music", help=f"Ask Google's Lyria for an instrumental bed into {MUSIC_DIR}/ (paid).")
    p.add_argument("--mood", help="mood and sound of the music (default: the brief's Music / sound mood line)")
    p.add_argument("--seconds", type=int, help="the film's length (default: the latest cut's)")
    p.add_argument("--dry-run", action="store_true", help="print the price and the whole prompt; no API call, no key")


def run(args) -> int:
    run_music(find_root(), mood=args.mood, seconds=args.seconds, dry_run=args.dry_run)
    return 0
