"""The ledger of every paid video a film holds (paid_results), from synthetic film trees: it reads names, tables and
the spend log only, so the video files are a few bytes."""
import json

import pytest

from story_shorts import paid_results as pr
from story_shorts import shot, shotfile
from story_shorts.cli import main

GEN = "06_generations"


def _log(root, *entries):
    path = root / ".story-shorts" / "spend.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps({"ts": "t", "usd": 0.4, "command": "shot", "detail": "d", **e}) + "\n"
                            for e in entries), encoding="utf-8")


def _takes(root, sid, *rows):
    (root / "05_prompts").mkdir(exist_ok=True)
    (root / "05_prompts" / f"{sid}.md").write_text(
        f"# {sid} · 5s · Clay→Video\n\n{shotfile.TAKES_HEADER}" + "".join(f"| {r} |\n" for r in rows), encoding="utf-8")


def _group(root, gid, *rows):
    (root / "05_prompts").mkdir(exist_ok=True)
    (root / "05_prompts" / f"{gid}.md").write_text(f"# {gid} · 10s · x\n\n{shotfile.RUNS_HEADER}"
                                                   + "".join(f"| {r} |\n" for r in rows), encoding="utf-8")


def _mp4(root, *parts):
    p = root.joinpath(GEN, *parts)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"x")


def _by_item(root):
    return {v.item: v for v in pr.ledger(root).videos}


def test_a_take_with_a_row_is_a_take(film):
    _takes(film, "S01", "T01 | 720p | ✓ | api")
    _mp4(film, "S01_T01_720p.mp4")
    _log(film, {"item": "S01_T01_720p"})
    v = _by_item(film)["S01_T01_720p"]
    assert (v.state, v.usd) == ("take", 0.4)


def test_a_raw_file_is_untrimmed_with_a_row_and_refused_without(film):
    _takes(film, "S01", "T01 | 720p | ✓ | clay restyle, trim to 3s")
    _mp4(film, "S01_T01_720p.mp4")
    _mp4(film, "_raw", "S01_T01_720p.mp4")
    _mp4(film, "_raw", "S01_T02_720p.mp4")
    _log(film, {"item": "S01_T01_720p"}, {"item": "S01_T02_720p", "detail": "wrong shape"})
    got = _by_item(film)
    assert got["S01_T02_720p"].state == "refused" and got["S01_T02_720p"].usd == 0.4
    assert got["S01_T02_720p"].path == f"{GEN}/_raw/S01_T02_720p.mp4"
    states = sorted(v.state for v in pr.ledger(film).videos)
    assert states == ["refused", "take", "untrimmed"]
    assert sum(v.usd for v in pr.ledger(film).videos) == pytest.approx(0.8)  # a call is counted once


def test_a_billed_call_with_no_video_gives_its_recover_command_until_it_is_recovered(film):
    _takes(film, "S01")
    _log(film, {"item": "S01_T01_720p", "detail": "billed, no video; interaction v1_abc"})
    v = _by_item(film)["S01_T01_720p"]
    assert v.state == "billed, no video"
    text = "\n".join(pr.lines(film))
    assert "story-shorts shot S01 --recover v1_abc --res 720p" in text
    _takes(film, "S01", "T02 | 720p | ✓ | recovered from v1_abc")
    _mp4(film, "S01_T02_720p.mp4")
    got = pr.ledger(film).videos
    assert [(v.item, v.state) for v in got] == [("S01_T02_720p", "recovered")]


def test_a_billed_call_without_an_id_says_it_cannot_be_recovered(film):
    _log(film, {"item": "S01_T01_720p", "detail": "billed, no video; no interaction id"})
    assert "cannot be recovered" in "\n".join(pr.lines(film))


def test_a_billed_line_is_not_matched_to_a_later_take_of_the_same_name(film):
    _takes(film, "S01", "T01 | 720p | ✓ | api")
    _mp4(film, "S01_T01_720p.mp4")
    _log(film, {"item": "S01_T01_720p", "detail": "billed, no video; interaction i1"},
         {"item": "S01_T01_720p"})
    assert sorted(v.state for v in pr.ledger(film).videos) == ["billed, no video", "take"]


def test_a_group_video_is_split_or_not(film):
    _group(film, "G01", "R01 | 720p | S01 T01, S02 T01 | x")
    _mp4(film, "_groups", "G01_R01_720p.mp4")
    _mp4(film, "_groups", "G01_R02_720p.mp4")
    got = _by_item(film)
    assert got["G01_R01_720p"].state == "group run"
    assert got["G01_R02_720p"].state == "unsplit group run"
    assert "story-shorts shot G01 --recover R02 --res 720p" in "\n".join(pr.lines(film))


def test_a_spend_line_with_no_file_is_missing_and_a_stray_file_is_unlogged(film):
    _log(film, {"item": "S01_T01_720p"})
    _mp4(film, "S09_T01_720p.mp4")
    got = _by_item(film)
    assert got["S01_T01_720p"].state == "missing"
    assert got["S09_T01_720p"].state == "unlogged"


def test_a_spend_line_with_a_file_and_no_row_is_listed(film):
    _mp4(film, "S01_T01_720p.mp4")
    _log(film, {"item": "S01_T01_720p"})
    assert _by_item(film)["S01_T01_720p"].state == "no row"


def test_a_video_in_a_folder_the_table_does_not_know_is_still_listed(film):
    _mp4(film, "_kept_later", "S01_T01_720p.mp4")
    assert _by_item(film)["S01_T01_720p"].state == "other folder"


def test_doctor_and_check_lines_are_not_videos(film):
    _log(film, {"item": "S01_T01_720p", "command": "doctor"}, {"item": "S01_T01_720p", "command": "check-clip"})
    assert pr.ledger(film).videos == []
    assert pr.lines(film) == []


def test_old_folders_are_counted_once_per_file(film):
    for name in ("a-20260101-120000.png", "a-20260102-120000.png", "b-20260101-120000.png"):
        (film / "04_frames" / "_old").mkdir(exist_ok=True)
        (film / "04_frames" / "_old" / name).write_bytes(b"x")
    (film / "07_edit" / "vo" / "_old").mkdir(parents=True)
    (film / "07_edit" / "vo" / "_old" / "N01-20260101-120000.wav").write_bytes(b"x")
    assert pr.ledger(film).old == {"04_frames": (3, 2), "07_edit/vo": (1, 1)}
    line = [x for x in pr.lines(film) if x.startswith("Earlier versions")][0]
    assert "04_frames 3 (of 2 files)" in line and "07_edit/vo 1" in line and "restore" in line


def test_every_state_has_a_row_and_every_state_the_ledger_makes_is_declared(film):
    for state in STATES_USED:
        assert state in pr.STATES
    for key, state in pr.STATES.items():
        assert state.one and state.many
        if state.line:
            v = pr.PaidVideo("S01_T01_720p", key, 0.4, "06_generations/S01_T01_720p.mp4", "iid")
            assert state.line(v)
    assert set(pr.FOLDER_STATE.values()) <= set(pr.STATES)


STATES_USED = ("take", "recovered", "untrimmed", "group run", "unsplit group run", "refused", "billed, no video",
               "no row", "missing", "unlogged", "other folder")


def test_the_raw_folder_is_the_one_keep_wrong_shape_uses():
    assert pr.RAW == shot.RAW
    assert pr.OLD == "_old"


def test_the_ledger_never_raises_on_bad_input(film):
    path = film / ".story-shorts" / "spend.jsonl"
    path.parent.mkdir(exist_ok=True)
    path.write_text('not json\n{"item": "S01_T01_720p", "command": "shot", "usd": "x"}\n[1]\n'
                    '{"item": 3, "command": "shot", "usd": 1}\n', encoding="utf-8")
    (film / "05_prompts").mkdir(exist_ok=True)
    (film / "05_prompts" / "S01.md").write_bytes(b"\xff\xfe| T01 | bad")
    _mp4(film, "S01_T01_720p.mp4")
    assert pr.ledger(film) is not None
    pr.lines(film)
    assert pr.ledger(film.parent / "nowhere").videos == []


def test_a_long_film_prints_a_summary_not_a_line_per_take(film):
    rows = [f"T{i:02d} | 720p | | api" for i in range(1, 41)]
    _takes(film, "S01", *rows)
    for i in range(1, 41):
        _mp4(film, f"S01_T{i:02d}_720p.mp4")
    _log(film, *({"item": f"S01_T{i:02d}_720p"} for i in range(1, 41)))
    out = pr.lines(film)
    assert len(out) == 1 and out[0].startswith("Paid videos: 40 takes; US$16.00 in all")


def test_status_prints_the_ledger_through_the_cli(film, monkeypatch, capsys):
    monkeypatch.chdir(film)
    _mp4(film, "_raw", "S01_T01_720p.mp4")
    _log(film, {"item": "S01_T01_720p", "detail": "wrong shape"})
    assert main(["status"]) == 0
    out = capsys.readouterr().out
    assert "Paid videos: 1 refused video" in out
    assert "06_generations/_raw/S01_T01_720p.mp4" in out and "Do not delete it" in out


def test_an_unconfirmed_call_is_a_billed_call_with_a_recover_command_before_and_after_recovery(film):
    detail = "unconfirmed: still running when story-shorts stopped waiting; interaction job-123"
    _log(film, {"item": "S01_T03_480p", "detail": detail, "no_video": True, "recoverable": True})
    v = _by_item(film)["S01_T03_480p"]
    assert v.state == "billed, no video"
    assert "--recover job-123 --res 480p" in "\n".join(pr.lines(film))
    _takes(film, "S01", "T04 | 480p | ✓ | recovered from job-123")
    _mp4(film, "S01_T04_480p.mp4")
    assert [(v.item, v.state) for v in pr.ledger(film).videos] == [("S01_T04_480p", "recovered")]


def test_a_line_written_before_the_marker_is_still_a_billed_call(film):
    _log(film, {"item": "S01_T03_480p", "detail": "unconfirmed: still running; interaction job-9"})
    assert _by_item(film)["S01_T03_480p"].state == "billed, no video"


def test_a_billed_call_the_backend_could_not_recover_offers_no_recover_command(film):
    _log(film, {"item": "S01_T01_720p", "detail": "billed, no video; interaction j1", "no_video": True,
                "recoverable": False})
    text = "\n".join(pr.lines(film))
    assert "cannot be recovered" in text and "--recover" not in text


def test_the_stamp_pattern_matches_what_versions_writes(tmp_path):
    from story_shorts import versions
    f = tmp_path / "S01_T01_720p.mp4"
    f.write_bytes(b"x")
    first = versions.stamped(f)
    first.write_bytes(b"x")
    for name in (first.name, versions.stamped(f).name):
        m = pr._STAMP.match(name)
        assert m and m.group(1) == f.stem and m.group(2) == ".mp4"
