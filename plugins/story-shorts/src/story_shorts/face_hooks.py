"""Where the face checks join other commands: `check-frame`, `check-clip`, the warnings before a paid shot and on a
frame's approval, and `doctor`.

They run only for a film that is photoreal or mixed or has real people (`applies`); for any other film these commands
behave as before. All of it is advice: a face check that cannot run is said in a line and never stops a command."""
import tempfile
from pathlib import Path

from story_shorts import characters, face_refs, faces, film_facts, gaze, shot_fields
from story_shorts.approvals import _sha256
from story_shorts.project import ProjectError


def applies(root) -> bool:
    return film_facts.needs_route_reason(root)


def expected(root, sid: "str | None" = None, text: str = "") -> list:
    """The real people a shot or a picture should show: those its "characters" list or its words name."""
    real = film_facts.real_people(root)
    listed = shot_fields.shot_entry(root, sid).get("characters") if sid else None
    if isinstance(listed, list):
        return [n for n in listed if n in real]
    return [d.name for d in characters.character_dirs(root) if d.name in real and characters.is_named(root, d, text)]


def to_camera(root, sids) -> "bool | set":
    """The deliberate looks into the lens of the shots `sids`: True, or the character ids."""
    out = set()
    for sid in sids:
        look = shot_fields.to_camera_ids(shot_fields.shot_entry(root, sid))
        if look is True:
            return True
        out |= look or set()
    return out or False


def _prompt(root, sid: str) -> str:
    from story_shorts.shotfile import parse_shot

    try:
        return parse_shot(root, sid).prompt
    except ProjectError:
        return ""


def _frame_text(root: Path, frame: str) -> str:
    """The expanded prompt of the frame job `frame`, "" when there is none."""
    from story_shorts import approvals, jobs

    job = next((j for j in approvals._frame_jobs(root) if str(j["id"]) == frame), None)
    if job is None:
        return ""
    prompt = str(job.get("prompt", ""))
    try:
        data = approvals._read_json(root / approvals.FRAMES) or {}
        return jobs.expand(prompt, jobs.resolve_spec(root, data, read_style=False)["variables"])
    except ProjectError:
        return prompt


def _person_note(name: str, got: dict) -> str:
    score = "" if got["score"] is None else f" {got['score']:.2f} ({got['px']} px)"
    return f"faces: {name}: {got['verdict']}{score}"


def frame_hook(root, frame: str, path) -> tuple:
    """(flags, notes, data) for `check-frame`: likeness of the real people the frame should show, and looks into the
    lens (not in a person's own reference, where looking at the camera is the point)."""
    root = Path(root)
    if not applies(root):
        return [], [], None
    from story_shorts.check_frame import frame_slot
    from story_shorts.review import imread

    try:
        path = Path(path).resolve()
        rel = path.relative_to(root.resolve()).as_posix() if path.is_relative_to(root.resolve()) else ""
        person = face_refs.person_of(root, rel)
        sid = None
        if person:
            expect = [person]
        else:
            slot = frame_slot(root, frame)
            sid = slot[0] if slot else None
            expect = expected(root, sid, _frame_text(root, frame))
        judge = faces.Judge(root, expect)
        img = imread(path)
        if person:
            photos = face_refs.provenance(root, rel, person)["photos"]
            missing = judge.missing(person)
            got = {"people": {} if missing else
                   {person: judge.reference(img, person, {_sha256(root / p) for p in photos})}, "faces": []}
        else:
            got = judge.picture(img, expect)
        flags = faces.picture_flags(got, to_camera(root, [sid] if sid else []), gaze_on=not person)
        notes = [f"faces: {n}" for n in judge.notes(expect)] + [_person_note(n, p) for n, p in got["people"].items()]
        notes += [f"faces: {judge.reader.note}", f"faces: {faces.LIMITS}"]
        return flags, notes, got
    except Exception as e:  # advice only: check-frame's own measures stand
        return [], [f"faces: not checked: {e}"], None


def clip_hook(root, sid: str, clip) -> tuple:
    """(flags, notes, data) for `check-clip`: likeness per real person with the times of each verdict, and the
    stretches in which a face looks into the lens. Only a film with real people pays the time of reading every sample
    of a take; `check-faces <clip>` does it for any other."""
    root = Path(root)
    if not film_facts.real_people(root):
        return [], [], None
    try:
        expect = expected(root, sid, _prompt(root, sid))
        judge = faces.Judge(root, expect)
        got = faces.judge_clip(judge, clip, expect)
        flags = faces.clip_flags(got, to_camera(root, [sid]))
        notes = [f"faces: {n}" for n in judge.notes(expect)]
        notes += [f"faces: {faces.person_line(n, p)}" for n, p in got["people"].items()]
        notes += [f"faces: {judge.reader.note}", f"faces: {faces.LIMITS}"]
        return flags, notes, got
    except Exception as e:  # advice only: the take's other checks stand
        return [], [f"faces: not checked: {e}"], None


def shot_warnings(root, sids, frames=(), refs=(), chain=None, said=()) -> None:
    """Print what the pictures of a paid shot say before it is paid for: a face under a person's line, a look into the
    lens in a frame, and a person whose face no picture sent shows large enough. `frames` are the start and end frames,
    `refs` the reference images, `chain` (previous shot, clip, take) a chained start frame, `said` the people the
    command has already warned that no picture of theirs is sent."""
    root = Path(root)
    label = "+".join(sids)
    try:
        if not applies(root):
            return
        expect = list(dict.fromkeys(n for sid in sids for n in expected(root, sid, _prompt(root, sid))))
        judge = faces.Judge(root, expect)
        for name in expect:
            if why := judge.missing(name):
                print(f"note: {label}: {why}")
        with tempfile.TemporaryDirectory() as tmp:
            pictures = [(Path(p), Path(p).name) for p in frames]
            if chain:
                from story_shorts.check_clip import chain_picture  # lazy: it imports this module

                prev, clip, take = chain
                pictures.insert(0, (chain_picture(root, prev, clip, take, Path(tmp) / "chain.png"),
                                    f"the last frame of {clip.name}"))
            _warn_pictures(root, label, judge, expect, pictures, [Path(p) for p in refs], to_camera(root, sids), said)
    except Exception as e:  # a warning that cannot be worked out never stops a shot
        print(f"note: {label}: faces not checked before this shot: {e}")


def _warn_pictures(root: Path, label: str, judge, expect, pictures, refs, deliberate, said) -> None:
    from story_shorts.review import imread

    shown = set()  # the people whose face some picture sent shows large enough to be carried over
    for path, name in pictures:
        got = judge.picture(imread(path), expect)
        shown |= {n for n, p in got["people"].items()
                  if p["score"] is not None and judge.theirs(p["score"], n) and p["px"] >= faces.MIN_PX}
        for f in faces.picture_flags(got, deliberate):
            print(f"warn  {label}: {name}: {f.text}")
    for path in refs:
        rel = path.resolve().relative_to(root.resolve()).as_posix()
        own = next((n for n in expect if any(p.resolve() == path.resolve() for p in faces.photos(root, n))), None)
        if own and not judge.missing(own):  # their photo itself is the identity reference: only its size matters
            if judge.reference(imread(path), own)["faces"]:
                shown.add(own)
            continue
        person = face_refs.person_of(root, rel)
        if person is None or judge.missing(person):
            continue
        photos = face_refs.provenance(root, rel, person)["photos"]
        got = judge.reference(imread(path), person, {_sha256(root / p) for p in photos})
        if got["faces"]:
            shown.add(person)
        if got["verdict"] in faces.BELOW:
            print(f"warn  {label}: {rel} scores {got['score']:.2f} against {person}'s photos, under their line")
    for n in expect:
        if n not in shown and n not in said and not judge.missing(n):
            print(f"warn  {label}: nothing sent shows {n}'s face at {faces.MIN_PX} px or more: attach a face reference "
                  "first, or frame them tighter")


def approval_warnings(root, frame: str) -> None:
    """Print the face findings of a frame as it is approved: the approval stays the user's."""
    from story_shorts import approvals

    root = Path(root)
    job = next((j for j in approvals._frame_jobs(root) if j["id"] == frame), None)
    if job is None:
        return
    flags, notes, data = frame_hook(root, frame, root / job["out"])
    for f in flags:
        print(f"warn  {frame}: {f.text}")
    if notes and data is None:
        print(f"note: {frame}: {notes[0]}")


def doctor_checks(root) -> list:
    """(name, ok, fix) lines for `doctor`; [] for a film that runs no face check. They are notes: the face checks are
    advice, so nothing here fails doctor."""
    if not applies(root):
        return []
    problems = faces.model_problems()
    models = ("face models for check-faces (YuNet, MIT; SFace, Apache-2.0; insightface packs are not used: "
              "non-commercial)")
    if problems:
        models += f": NOT ready, so no face is checked; run `story-shorts check-faces --setup` ({'; '.join(problems)})"
    notes = [models, gaze.available()[1]]
    ids = [d.name for d in characters.character_dirs(root)]
    for n in sorted(film_facts.real_people(root)):
        if n not in ids:
            notes.append(f'{n}: under "Real people" in {film_facts.BRIEF}, but there is no {characters.CHARACTERS}/{n}/ '
                         f"(the folders: {', '.join(ids) or 'none'}), so no picture is read as theirs")
        elif not faces.photos(root, n):
            notes.append(f"{n}: a real person with no photos in {characters.CHARACTERS}/{n}/{faces.SOURCE_DIR}/, so "
                         "likeness is not measured")
    return [(note, True, "") for note in notes]
