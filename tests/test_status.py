import pytest

from story_shorts.cli import main
from story_shorts.project import ProjectError
from story_shorts import __version__
from story_shorts.status import STAGES, current, next_action, parse_production, table_matches

HEADER = (
    "# Production: T\n\nStarted with story-shorts 0.1.0.\n\n"
    "| # | Stage | Location | Status | Date | Notes |\n|---|---|---|---|---|---|\n"
)


def _text(*rows):
    return HEADER + "\n".join(rows) + "\n\n## Decisions\n"


def test_template_has_14_stages(film):
    prod = parse_production((film / "production.md").read_text(encoding="utf-8"))
    assert [r.stage for r in prod.rows] == list(range(14))
    assert [(r.stage, r.name) for r in prod.rows] == STAGES
    assert all(r.status == "todo" for r in prod.rows)


def test_current_skips_approved():
    prod = parse_production(_text(
        "| 0 | Setup | | approved | | |",
        "| 1 | Brief | | doing | | |",
        "| 2 | Look and voice lock | | todo | | |",
    ))
    assert current(prod).stage == 1
    assert next_action(prod) == "Stage 1 Brief: doing"


def test_all_approved():
    prod = parse_production(_text("| 0 | Setup | | approved | | |"))
    assert current(prod) is None
    assert next_action(prod) == "All stages approved."


def test_location_rows():
    prod = parse_production(_text("| 9 | Blocking and clay | meadow | doing | | |"))
    assert next_action(prod) == "Stage 9 Blocking and clay (meadow): doing"


@pytest.mark.parametrize("text", [
    "no table here",
    _text("| 0 | Setup | | todo | |"),
    _text("| x | Setup | | todo | | |"),
])
def test_malformed_table_raises(text):
    with pytest.raises(ProjectError, match="could not read the stage table"):
        parse_production(text)


def test_unknown_status_raises():
    with pytest.raises(ProjectError, match="done.*todo, doing, approved"):
        parse_production(_text("| 0 | Setup | | done | | |"))


def test_status_prints(film, monkeypatch, capsys):
    monkeypatch.chdir(film)
    assert main(["status"]) == 0
    out = capsys.readouterr().out
    assert "Film: Test Film" in out
    assert "Stage 0 Setup: todo" in out
    assert "Approved: 0 of 14 stages" in out
    assert "installed is" not in out


def test_status_outside_project(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert main(["status"]) == 2
    err = capsys.readouterr().err
    assert err.startswith("error: no story-shorts.toml found") and "Traceback" not in err


OLDER = ("production.md has the stage table of an older story-shorts. Ask the director to move it to the "
         'new stages (see "Older films" in the director skill).')


def _old_table(film):
    old = ["Setup", "Brief", "Look and voice lock", "Script", "Shot list", "References",
           "Locations and floor plans", "Storyboard panels", "Start and end frames", "Prompts", "Takes",
           "Rough cut", "Assemble and export"]
    rows = [f"| {i} | {n} | | todo | | |" for i, n in enumerate(old)]
    (film / "production.md").write_text(_text(*rows), encoding="utf-8")


def test_old_table_detected(film, monkeypatch, capsys):
    _old_table(film)
    prod = parse_production((film / "production.md").read_text(encoding="utf-8"))
    assert not table_matches(prod)
    monkeypatch.chdir(film)
    assert main(["status"]) == 0
    assert OLDER in capsys.readouterr().out


def test_new_table_matches(film, monkeypatch, capsys):
    prod = parse_production((film / "production.md").read_text(encoding="utf-8"))
    assert table_matches(prod)
    monkeypatch.chdir(film)
    main(["status"])
    assert "older story-shorts" not in capsys.readouterr().out


def test_table_matches_allows_location_rows():
    rows = [f"| {n} | {name} | | todo | | |" for n, name in STAGES[:9]]
    rows += [f"| 9 | Blocking and clay | {loc} | todo | | |" for loc in ("attic", "exterior")]
    rows += [f"| {n} | {name} | | todo | | |" for n, name in STAGES[10:]]
    assert table_matches(parse_production(_text(*rows)))
    assert not table_matches(parse_production(_text(*rows[:5])))  # a stage is missing


def test_doctor_checks_stage_table(film, monkeypatch):
    from story_shorts.doctor import run_checks
    name = f"stage table matches story-shorts {__version__}"
    check = next(c for c in run_checks(film) if c.name == name)
    assert check.ok
    _old_table(film)
    check = next(c for c in run_checks(film) if c.name == name)
    assert not check.ok and 'Older films' in check.fix


def test_status_version_warning(film, monkeypatch, capsys):
    import re
    p = film / "production.md"
    p.write_text(re.sub(r"Started with story-shorts \S+\.", "Started with story-shorts 0.0.1.",
                        p.read_text(encoding="utf-8")), encoding="utf-8")
    monkeypatch.chdir(film)
    assert main(["status"]) == 0
    assert "This film started with story-shorts 0.0.1; installed is" in capsys.readouterr().out


def test_format_status_without_frame_lines_is_unchanged(film):
    from story_shorts.status import format_status

    prod = parse_production((film / "production.md").read_text(encoding="utf-8"))
    assert not any("frames" in line for line in format_status("T", prod))
    assert not any("frames" in line for line in format_status("T", prod, ["S04"]))


def test_format_status_lists_unapproved_and_changed_frames(film):
    from story_shorts.status import format_status

    prod = parse_production((film / "production.md").read_text(encoding="utf-8"))
    lines = format_status("T", prod, [], ["S02_start"], ["S03_start"])
    assert any(l.startswith("Unapproved frames: S02_start") and "story-shorts approve" in l for l in lines)
    assert any(l.startswith("Changed frames: S03_start") and "changed after" in l for l in lines)
    only_changed = format_status("T", prod, [], [], ["S03_start"])
    assert not any(l.startswith("Unapproved frames") for l in only_changed)


def test_status_reports_frames_through_the_cli(film, monkeypatch, capsys):
    import json

    from PIL import Image

    from story_shorts.approvals import FRAMES

    Image.new("RGB", (9, 16)).save(film / "04_frames" / "a.png")
    (film / FRAMES).write_text(json.dumps({"jobs": [{"id": "a", "out": "04_frames/a.png", "prompt": "p"}]}),
                               encoding="utf-8")
    monkeypatch.chdir(film)
    assert main(["status"]) == 0
    assert "Unapproved frames: a" in capsys.readouterr().out
    assert main(["approve", "a"]) == 0
    capsys.readouterr()
    assert main(["status"]) == 0
    out = capsys.readouterr().out
    assert "Unapproved frames" not in out and "Changed frames" not in out


def test_format_status_lists_what_needs_review():
    from story_shorts.status import format_status

    prod = parse_production(_text("| 0 | Setup | | approved | | |"))
    lines = format_status("T", prod, [], [], [], ["S04 clay: Moving in a/character.md changed since the approval"])
    assert any(l.startswith("Needs review") for l in lines)
    assert "  S04 clay: Moving in a/character.md changed since the approval" in lines
    assert not any("Needs review" in line for line in format_status("T", prod))


def test_status_names_clay_and_frames_that_need_review(film, monkeypatch, capsys):
    import hashlib
    import json

    from cast import edit_rule, write_cast
    from story_shorts import clay
    from story_shorts.approvals import FRAMES, approve

    write_cast(film, {"S04": ["mira"], "S05": ["pip"]})
    for sid in ("S04", "S05"):
        p = clay.clay_paths(film, sid)
        p.dir.mkdir(parents=True)
        p.mp4.write_bytes(b"clay")
        p.json.write_text(json.dumps({"shot": sid, "sha256": hashlib.sha256(b"clay").hexdigest()}), encoding="utf-8")
        approve(film, f"{sid}:clay")
    (film / "04_frames" / "S04_start.png").write_bytes(b"png")
    (film / FRAMES).write_text(json.dumps({"jobs": [
        {"id": "S04_start", "out": "04_frames/S04_start.png", "prompt": "mira at the door"}]}), encoding="utf-8")
    approve(film, "S04_start")
    monkeypatch.chdir(film)
    assert main(["status"]) == 0
    assert "Needs review" not in capsys.readouterr().out  # nothing changed
    edit_rule(film, "mira", "at most 45 degrees", "at most 30 degrees")
    assert main(["status"]) == 0
    out = capsys.readouterr().out
    md = "02_references/characters/mira/character.md"
    assert f"S04 clay: Moving in {md} changed since the approval" in out
    assert f"S04_start frame: Moving in {md} changed since the approval" in out
    assert "S05" not in out and "Stale clay" not in out
    # each line says what clears it: the rule lines name the route, with the id `approve` takes for that item
    lines = [l.strip() for l in out.splitlines() if l.strip().startswith("S04")]
    assert len(lines) == 2
    assert lines[0].endswith("; have the reviewer check it against the change, then, after the user's yes, approve it again "
                             "(story-shorts approve S04:clay)")
    assert lines[1].endswith("; have the reviewer check it against the change, then, after the user's yes, approve it again "
                             "(story-shorts approve S04_start)")
    clay.clay_paths(film, "S04").blend.write_bytes(b"blocking moved")
    assert clay.clay_state(film, "S04") == "review"
    assert main(["status"]) == 0
    out = capsys.readouterr().out
    assert "S04.blend changed since the approval; render the clay again with `story-shorts clay S04`" in out
    assert all("story-shorts" in l for l in out.splitlines() if l.strip().startswith("S04"))


def test_status_shows_the_latest_cuts_known_flaws(film, monkeypatch, capsys):
    import json

    monkeypatch.chdir(film)
    assert main(["status"]) == 0
    assert "Latest cut" not in capsys.readouterr().out
    (film / "07_edit").mkdir(exist_ok=True)
    (film / "07_edit" / "roughcut_v1.mp4").write_bytes(b"x")
    (film / "07_edit" / "roughcut_v2.mp4").write_bytes(b"x")
    assert main(["status"]) == 0  # a cut without an edit list prints nothing extra
    assert "Latest cut" not in capsys.readouterr().out
    (film / "07_edit" / "roughcut_v2.edl.json").write_text(
        json.dumps({"shots": [{"id": "S04", "start": 12.4, "clip": "06_generations/S04_T02_720p.mp4"}]}), encoding="utf-8")
    (film / "qc").mkdir(exist_ok=True)
    (film / "qc" / "flaws.json").write_text(json.dumps(
        [{"n": 1, "shot": "S04", "take": "T02", "text": "the lid floats", "kind": "must-fix"}]), encoding="utf-8")
    assert main(["status"]) == 0
    out = capsys.readouterr().out
    assert "Latest cut: roughcut_v2.mp4" in out and "S04 T02 must-fix #1 at 12.40s: the lid floats [open]" in out
    (film / "qc" / "flaws.json").write_text("{bad", encoding="utf-8")
    (film / "07_edit" / "roughcut_v2.edl.json").write_text("{bad", encoding="utf-8")
    assert main(["status"]) == 0
    assert "Latest cut" not in capsys.readouterr().out


# --- the wrong-shape rate of a film's Omni edits (#40) -----------------------------------------------

def _log(root, *entries):
    import json

    path = root / ".story-shorts" / "spend.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps({"ts": "t", "usd": 0.1, **e}) + "\n" for e in entries), encoding="utf-8")


M = "gemini-omni-1.2-flash"
RETRY = ("The request cannot set the shape, so a miss is by chance: budget one retry for each call of this kind "
         "and rerun with --retry-shape 1.")


def _row(item, wrong, sentence=None, task="restyle", model=M, length=False, **kw):
    """A new-format row (`wrong` is True, False or None for an unreadable video)."""
    off = ["unreadable"] if wrong is None else (["shape"] if wrong else []) + (["length"] if length else [])
    row = {"command": "edit" if task == "edit" else "shot", "item": item, "detail": "d", "task": task, "model": model,
           "asked": {"aspect": "9:16", "fps": 24, "audio": True}, "got": {}, "off": off, "frame_sentence": bool(sentence)}
    return {**row, **kw}


def test_status_shows_nothing_when_the_log_has_no_checked_results(film):
    from story_shorts.status import spec_lines

    assert spec_lines(film) == []
    _log(film, {"command": "narrate", "item": "L01", "detail": "tts"})
    assert spec_lines(film) == []


def test_status_counts_old_log_rows(film):
    from story_shorts.status import spec_lines

    wrong = "api, clay restyle 5s, edit task, uploaded clip; video was 640x360, not 9:16: wrong shape, no take logged"
    _log(film,
         {"command": "shot", "item": "S04_T01_360p", "detail": "api, clay restyle 5s, edit task, uploaded clip"},
         {"command": "shot", "item": "S04_T02_360p", "detail": wrong},
         {"command": "shot", "item": "S04_T03_360p", "detail": "billed, no video; interaction abc, edit task"},
         {"command": "edit", "item": "S04_T04_360p", "detail": "api, edit of T01, edit task, uploaded clip"},
         {"command": "doctor", "item": "probe_360p", "detail": "api, probe; video was 640x360, not 9:16: wrong shape"},
         {"command": "shot", "item": "S05_T01_360p", "detail": "api, frames take; wrong shape"},
         {"command": "narrate", "item": "L01", "detail": "tts"})
    assert spec_lines(film) == [
        "Off spec, restyle on unknown model at 360p: 1 of 2 calls (50%; shape 1). " + RETRY,
        "  Frame rate and sound were recorded on 0 of 2 calls; earlier calls did not record them.",
        "Off spec, edit on unknown model at 360p: none in 1 call.",
        "  Frame rate and sound were recorded on 0 of 1 call; earlier calls did not record them."]


def test_status_splits_the_rate_by_the_portrait_sentence(film):
    from story_shorts.status import spec_lines

    _log(film, _row("S01_T01_360p", True), _row("S01_T02_360p", True), _row("S01_T03_360p", True),
         _row("S01_T04_360p", False), _row("S01_T05_360p", False),
         _row("S02_T01_360p", False, True), _row("S02_T02_360p", False, True))
    assert spec_lines(film) == [
        f"Off spec, restyle on {M} at 360p: 3 of 7 calls (43%; shape 3). " + RETRY,
        "  With the portrait sentence: 0 of 2 wrong shape. Without it: 3 of 5."]


def test_status_reports_each_resolution_apart(film):
    from story_shorts.status import spec_lines

    _log(film, _row("S01_T01_720p", False), _row("S01_T02_720p", False),
         _row("S01_T03_360p", True), _row("S01_T04_360p", False))
    lines = spec_lines(film)
    assert lines[0].startswith(f"Off spec, restyle on {M} at 360p: 1 of 2 calls (50%; shape 1)")
    assert lines[1] == f"Off spec, restyle on {M} at 720p: none in 2 calls."


def test_status_rates_each_task_and_model_apart(film):
    from story_shorts.status import spec_lines

    _log(film, _row("S01_T01_360p", True), _row("S01_T02_360p", False, task="edit"),
         _row("S01_T03_360p", True, task="frames", model="happywan"),
         _row("hero", True, task="image", model="nano-banana-3", res="2K"),
         _row("S01_T04_360p", False, task="frames", model="other"))
    lines = spec_lines(film)
    assert [ln.split(":")[0] for ln in lines] == [
        f"Off spec, restyle on {M} at 360p", f"Off spec, edit on {M} at 360p",
        "Off spec, frames on happywan at 360p", "Off spec, frames on other at 360p",
        "Off spec, image on nano-banana-3 at 2K"]
    assert "do not retry; run story-shorts doctor --live --route frames" in lines[2]
    assert "do not retry; run story-shorts doctor --live --route image" in lines[4]
    assert "none in 1 call" in lines[3]


def test_status_counts_a_wrong_length_apart_and_says_it_is_recorded_only(film):
    from story_shorts.status import spec_lines

    _log(film, _row("S01_T01_360p", False, task="frames", length=True), _row("S01_T02_360p", False, task="frames"))
    assert spec_lines(film) == [f"Off spec, frames on {M} at 360p: 1 of 2 calls (50%; length 1). "
                                "A length miss is recorded only: check-clip rates it, and it is never refused or retried."]


def test_status_leaves_unreadable_rows_out_of_the_rate(film):
    from story_shorts.status import spec_lines

    _log(film, _row("S01_T01_360p", None), _row("S01_T02_360p", True), _row("S01_T03_360p", False))
    lines = spec_lines(film)
    assert lines[0].startswith(f"Off spec, restyle on {M} at 360p: 1 of 2 calls (50%")
    assert any("1 result could not be read" in l for l in lines)


def test_status_prints_the_spec_lines_through_the_cli(film, monkeypatch, capsys):
    _log(film, _row("S01_T01_360p", True))
    monkeypatch.chdir(film)
    assert main(["status"]) == 0
    assert f"Off spec, restyle on {M} at 360p: 1 of 1 call (100%; shape 1)" in capsys.readouterr().out


def test_format_status_without_spec_lines_is_unchanged(film):
    from story_shorts.status import format_status

    prod = parse_production((film / "production.md").read_text(encoding="utf-8"))
    assert format_status("T", prod) == format_status("T", prod, spec_lines=())
    assert "Off spec, x" in format_status("T", prod, spec_lines=["Off spec, x"])


def test_status_splits_only_clay_restyles_by_the_portrait_sentence(film):
    from story_shorts.status import spec_lines

    _log(film, *[_row(f"S0{i}_T01_360p", False, True) for i in range(1, 7)],
         *[_row(f"S0{i}_T02_360p", w, task="edit") for i, w in enumerate([True, True, False, False], 1)])
    lines = spec_lines(film)
    assert lines[0] == f"Off spec, restyle on {M} at 360p: none in 6 calls."
    assert lines[1] == "  With the portrait sentence: 0 of 6 wrong shape. Without it: none sent."
    assert lines[2].startswith(f"Off spec, edit on {M} at 360p: 2 of 4 calls (50%; shape 2)")
    assert len(lines) == 3


def test_status_reads_an_old_unreadable_row_as_unreadable(film):
    from story_shorts.status import spec_lines

    unreadable = ("api, clay restyle 5s, edit task, uploaded clip; video was unreadable, not 9:16: wrong shape, "
                  "no take logged")
    _log(film, {"command": "shot", "item": "S04_T01_360p", "detail": unreadable},
         {"command": "shot", "item": "S04_T02_360p", "detail": "api, clay restyle 5s, edit task, uploaded clip"})
    assert spec_lines(film) == ["Off spec, restyle on unknown model at 360p: none in 1 call.",
                                 "  Frame rate and sound were recorded on 0 of 1 call; earlier calls did not record them.",
                                 "  1 result could not be read and is left out of the rate."]


def test_status_says_the_unreadable_count_once_when_nothing_was_read(film):
    from story_shorts.status import spec_lines

    _log(film, _row("S01_T01_720p", None))
    assert spec_lines(film) == [f"Off spec, restyle on {M} at 720p: no readable result in 1 call."]


def test_status_leaves_out_a_row_that_nothing_checked(film):
    from story_shorts.status import spec_lines

    row = _row("S01_T01_720p", False)
    del row["off"]  # a film's own script logged the call: its result was never judged, so it is not "unreadable"
    _log(film, row)
    assert spec_lines(film) == []

def test_status_image_native_sizes_are_not_off_spec(film):
    from story_shorts import conformance
    from story_shorts.status import spec_lines

    rows = [{"command": "image", "item": f"hero{i}", "detail": "d",
             **conformance.check_image(w, h, "9:16").fields("image", "nano-banana-3", "2K")}
            for i, (w, h) in enumerate([(572, 1024), (768, 1376), (768, 1344), (1536, 2752)])]
    _log(film, *rows)
    assert spec_lines(film) == ["Off spec, image on nano-banana-3 at 2K: none in 4 calls."]


def test_status_rates_frame_rate_and_sound_from_the_calls_that_recorded_them(film):
    from story_shorts.status import spec_lines

    old = _row("S01_T01_360p", False, task="frames", asked={"aspect": "9:16"})
    slow = _row("S01_T02_360p", False, task="frames", off=["fps", "audio"])
    fine = _row("S01_T03_360p", False, task="frames")
    _log(film, old, slow, fine)
    lines = spec_lines(film)
    assert lines[0].startswith(f"Off spec, frames on {M} at 360p: 1 of 3 calls (33%; frame rate 1, sound 1).")
    assert "A frame rate miss is recorded only" in lines[0] and "A sound miss is recorded only" in lines[0]
    assert lines[1] == "  Frame rate and sound were recorded on 2 of 3 calls; earlier calls did not record them."


def test_status_says_nothing_of_old_rows_when_every_call_recorded_every_property(film):
    from story_shorts.status import spec_lines

    _log(film, _row("S01_T01_360p", False, task="frames"), _row("S01_T02_360p", False, task="frames"))
    assert spec_lines(film) == [f"Off spec, frames on {M} at 360p: none in 2 calls."]


def _image_row(item, off, **got):
    return {"command": "refs", "item": item, "detail": "m", "task": "image", "model": "gemini-nano-banana-3",
            "res": "2K", "asked": {"aspect": "9:16", "size": "2K", "expected_px": ["1536x2752"]},
            "got": {"size": "1530x2720", **got}, "off": off}


def test_status_counts_an_image_size_miss_and_says_not_to_retry(film):
    from story_shorts.status import spec_lines

    _log(film, _image_row("a", ["size"]), _image_row("b", []))
    (line,) = spec_lines(film)
    assert line.startswith("Off spec, image on gemini-nano-banana-3 at 2K: 1 of 2 calls (50%; pixel size 1).")
    assert "do not retry" in line and "doctor --live --route image" in line


def test_status_says_sizes_with_no_list_or_an_unverified_list_were_not_judged(film):
    from story_shorts.status import spec_lines

    _log(film, _image_row("a", [], size_known=False), _image_row("b", [], size_unverified=True))
    lines = spec_lines(film)
    assert lines[0].endswith("none in 2 calls.")
    assert any(l.startswith("  1 result had no pixel size to be judged") for l in lines)
    assert any("unverified size list" in l for l in lines)


def test_status_sends_an_unverified_size_note_to_the_probe_of_its_own_route(film):
    from story_shorts.status import spec_lines

    _log(film, _row("S01", False, task="frames", got={"size_unverified": True}),
         _row("S01", False, task="restyle", got={"size_unverified": True}))
    lines = spec_lines(film)
    for route in ("frames", "restyle"):
        assert any("unverified size list" in l and f"doctor --live --route {route} to measure" in l for l in lines)
    assert not any("--route image" in l for l in lines)


def test_status_reads_image_lines_written_before_the_size_check(film):
    from story_shorts.status import spec_lines

    _log(film, {"command": "refs", "item": "a", "detail": "m", "task": "image", "model": "m", "res": "2K",
                "asked": {"aspect": "9:16"}, "got": {"size": "90x160"}, "off": []})
    assert spec_lines(film) == ["Off spec, image on m at 2K: none in 1 call."]


def test_status_prints_no_paid_video_lines_for_a_film_that_paid_for_none(film, monkeypatch, capsys):
    monkeypatch.chdir(film)
    assert main(["status"]) == 0
    out = capsys.readouterr().out
    assert "Paid videos" not in out and "Earlier versions" not in out


@pytest.mark.parametrize("models,line", [
    ('image = "plain-name"', "[models] image = 'plain-name': no record: read as a model with no size or reference table"),
    ('video = "gemini-omni-9"', "[models] video = 'gemini-omni-9': no record: read as Omni"),
    ('video = "acme/none"', "[models] video = 'acme/none': 'acme/none' is not a model story-shorts can run; use one of"),
])
def test_status_says_when_a_models_name_has_no_record(film, monkeypatch, capsys, models, line):
    (film / "story-shorts.toml").write_text(f'title = "T"\n[models]\n{models}\n', encoding="utf-8")
    monkeypatch.chdir(film)
    assert main(["status"]) == 0
    assert line in capsys.readouterr().out


def test_status_is_quiet_about_models_that_have_records(film, monkeypatch, capsys):
    monkeypatch.chdir(film)
    assert main(["status"]) == 0
    assert "no record" not in capsys.readouterr().out
