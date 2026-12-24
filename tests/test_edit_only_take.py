"""A shot made from another shot's take ("edit": {"from": ...}) has no take of its own: every command that asks for the
take of a shot reads the one it is made from."""
import json

import pytest
from helpers import _shot, _shots, make_color_clip

from story_shorts import check_clip, gates, outcomes, take_cmd
from story_shorts.cli import main
from story_shorts.project import ProjectError
from story_shorts.review import Flag, imread, write_report

COLOURS = ["red", "lime", "blue"]  # half a second each


def _takes(film, sid, *rows, colours=COLOURS):
    (film / "05_prompts").mkdir(exist_ok=True)
    text = "".join(f"| {t} | 360p | {kept} |  |\n" for t, kept in rows)
    (film / "05_prompts" / f"{sid}.md").write_text(
        f"# {sid} · 2s · x\n\n## Takes\n\n| Take | Res | Kept | Notes |\n|---|---|---|---|\n{text}", encoding="utf-8")
    for t, _ in rows:
        make_color_clip(film / "06_generations" / f"{sid}_{t}_360p.mp4", colours, seconds=1.5)


def _channel(path):
    """The strongest of B, G and R in the middle of a picture."""
    image = imread(path)
    h, w = image.shape[:2]
    return int(image[h // 2, w // 2].argmax())


BLUE, GREEN, RED = 0, 1, 2


def _from(**edit):
    return {"id": "S02", "edit": {"from": {"shot": "S01", "start_s": 0.0, "end_s": 1.0}, **edit}}


@pytest.mark.ffmpeg
@pytest.mark.parametrize("edit, last", [({}, GREEN), ({"reverse": True}, RED), ({"drop": [[0.5, 1.0]]}, RED),
                                        ({"hold_s": 1.0}, GREEN)])
def test_the_shot_after_an_edit_only_shot_is_compared_with_what_that_shot_shows_last(film, edit, last):
    _takes(film, "S01", ("T01", "✓"))
    _shots(film, [_shot("S01"), _from(**edit), _shot("S03")])
    prev = check_clip.previous_picture(film, "S02", film / "qc" / "clips")
    assert (prev.name, prev.kind, prev.take) == ("S01_T01_360p.mp4", "kept take", "T01")
    assert _channel(prev.image) == last


@pytest.mark.ffmpeg
def test_an_edit_only_shot_shows_the_take_its_from_names(film):
    _takes(film, "S01", ("T01", ""), ("T02", "✓"))
    _shots(film, [_shot("S01"), {"id": "S02", "edit": {"from": {"shot": "S01", "take": "T01", "start_s": 0, "end_s": 1}}}])
    assert check_clip.previous_picture(film, "S02", film / "qc" / "clips").take == "T01"
    assert gates.pilot_files(film, ["S02"]) == [film / "06_generations" / "S01_T01_360p.mp4"]


@pytest.mark.ffmpeg
def test_a_previous_shot_with_its_own_take_ends_where_its_edit_ends_it(film):
    _takes(film, "S01", ("T01", "✓"))
    _shots(film, [_shot("S01", edit={"reverse": True}), _shot("S02")])
    assert _channel(check_clip.previous_picture(film, "S01", film / "qc" / "clips").image) == RED


def test_the_pilot_covers_an_edit_only_shot_by_its_sources_take(film):
    (film / "06_generations").mkdir(exist_ok=True)
    (film / "05_prompts").mkdir(exist_ok=True)
    (film / "05_prompts" / "S01.md").write_text(
        "## Takes\n\n| Take | Res | Kept | Notes |\n|---|---|---|---|\n| T01 | 360p |  |  |\n", encoding="utf-8")
    (film / "06_generations" / "S01_T01_360p.mp4").write_bytes(b"x")
    _shots(film, [_shot("S01"), _from()])
    assert gates.pilot_files(film, ["S02"]) == [film / "06_generations" / "S01_T01_360p.mp4"]


def test_a_take_two_shots_of_the_cut_show_is_listed_once(film):
    (film / "05_prompts").mkdir(exist_ok=True)
    write_report(film, "clips", "S01_T01", [Flag("anatomy", "high", "a sixth finger", 1.5)], {"notes": []})
    rows = [{"id": "S01", "clip": "06_generations/S01_T01_360p.mp4"},
            {"id": "S02", "clip": "06_generations/S01_T01_360p.mp4"}]
    lines = outcomes.open_flag_lines(film, rows)
    assert len([x for x in lines if "a sixth finger" in x]) == 1


@pytest.mark.parametrize("argv", [
    ["edit", "S02", "T01", "make the sky blue", "--dry-run"],
    ["edit", "S02", "T01", "make the sky blue", "--src", "clip.mp4", "--dry-run"],
    ["take", "add", "S02", "clip.mp4", "--note", "x", "--cost", "0"],
    ["take", "keep", "S02", "T01"],
    ["clay", "S02"],
    ["clay", "S02", "--stills"],
    ["approve", "S02:clay"],
    ["flaw", "S02", "T01", "a sixth finger at 1.0s"]])
def test_a_command_on_an_edit_only_shot_names_the_shot_it_is_made_from(film, monkeypatch, capsys, argv):
    _shots(film, [_shot("S01"), _from()])
    (film / "clip.mp4").write_bytes(b"x")
    monkeypatch.chdir(film)
    assert main(argv) == 2
    said = capsys.readouterr().err
    assert "S02 is made from S01's kept take" in said and "run this on S01" in said
    assert not (film / "qc" / "flaws.json").exists()


def test_the_refusal_names_the_take_the_from_names(film):
    _shots(film, [_shot("S01"), {"id": "S02", "edit": {"from": {"shot": "S01", "take": "T02", "start_s": 0, "end_s": 1}}}])
    with pytest.raises(ProjectError, match="made from S01's T02 take"):
        take_cmd.keep_take(film, "S02", "T01")
