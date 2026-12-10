import pytest

from story_shorts.project import ProjectError
from story_shorts.shotfile import Take, append_take, head_of, kept_take, newest_take, next_take_id, parse_shot, takes, takes_on_disk

TAKES = "## Takes\n\n| Take | Res | Kept | Notes |\n|---|---|---|---|\n"


def _shot(project, sid, frames, takes_block=TAKES, extra=""):
    d = project / "05_prompts"
    d.mkdir(exist_ok=True)
    (d / f"{sid}.md").write_text(
        f"# {sid} · 5s · Frames→Video\n\n{frames}\n{extra}\n## Prompt (3 words)\n\n```\nSHOT: a b\nSOUND: none\n```\n\n{takes_block}",
        encoding="utf-8",
    )


def test_parse_chained_letter_id(project):
    _shot(project, "S17c", "**Frames:** start = the last frame of the kept S17b take (chained) · end `04_frames/S17c_end.png`")
    s = parse_shot(project, "S17c")
    assert (s.chain_from, s.chain_end, s.mode) == ("S17b", "04_frames/S17c_end.png", "i2v")
    assert s.duration == 5 and s.frames == [] and s.prompt == "SHOT: a b\nSOUND: none"


def test_parse_chain_from_S17a2(project):
    _shot(project, "S17b", "**Frames:** start = the last frame of the kept S17a2 take (chained)")
    s = parse_shot(project, "S17b")
    assert s.chain_from == "S17a2" and s.chain_end is None and s.mode == "i2v"


def test_parse_frames_and_attach(project):
    _shot(
        project, "S05", "**Frames:** start `04_frames/S05_start.png` · end `04_frames/S05_end.png`",
        extra="**Attach:** `a/b.png` · `c/d.png`\n",
    )
    s = parse_shot(project, "S05")
    assert s.frames == ["04_frames/S05_start.png", "04_frames/S05_end.png"]
    assert s.attach == ["a/b.png", "c/d.png"] and s.mode == "i2v" and s.chain_from is None


def test_parse_r2v(project):
    _shot(project, "S01", "**Attach:** `a.png`")
    assert parse_shot(project, "S01").mode == "r2v"


def test_take_trim_and_head(project):
    rows = TAKES + "| T01 | 360p | | plain |\n| T02 | 720p | ✓ | trim 4.05s head 0.50s |\n"
    _shot(project, "S03", "**Frames:** start `a.png`", rows)
    ts = takes(project, "S03")
    assert ts[1] == Take("T02", "720p", True, "trim 4.05s head 0.50s", 4.05, 0.5)
    assert ts[0] == Take("T01", "360p", False, "plain", None, None)


def test_kept_take_needs_clip(project):
    _shot(project, "S03", "**Frames:** start `a.png`", TAKES + "| T01 | 360p | ✓ | trim at 3.0s |\n")
    assert kept_take(project, "S03") == (None, None)
    assert kept_take(project, "S99") == (None, None)
    gen = project / "06_generations"
    gen.mkdir()
    (gen / "S03_T01_360p.mp4").write_bytes(b"x")
    clip, take = kept_take(project, "S03")
    assert clip == gen / "S03_T01_360p.mp4" and take.trim == 3.0


def test_next_take_and_append(project):
    _shot(project, "S03", "**Frames:** start `a.png`", TAKES + "| T01 | 360p | | a |\n| T02 | 360p | | b |\n")
    assert next_take_id(project, "S03") == "T03"
    append_take(project, "S03", "T03", "360p", "note")
    text = (project / "05_prompts" / "S03.md").read_text(encoding="utf-8")
    assert text.rstrip().endswith("| T03 | 360p |  | note |")
    assert next_take_id(project, "S03") == "T04"


def test_append_take_creates_section_and_inserts_before_trailing_text(project):
    _shot(project, "S04", "**Frames:** start `a.png`", "")
    assert next_take_id(project, "S04") == "T01"
    append_take(project, "S04", "T01", "360p", "n")
    assert takes(project, "S04")[0].take == "T01"
    p = project / "05_prompts" / "S04.md"
    p.write_text(p.read_text(encoding="utf-8") + "\n## Later\n\ntext\n", encoding="utf-8")
    append_take(project, "S04", "T02", "720p", "m")
    text = p.read_text(encoding="utf-8")
    assert text.index("| T02 |") < text.index("## Later")


def test_head_of_reads_head(project):
    _shot(project, "S03", "**Frames:** start `a.png`", TAKES + "| T01 | 360p | | x |\n| T02 | 720p | ✓ | head 0.50s |\n")
    assert head_of(project, "S03") == 0.5
    _shot(project, "S04", "**Frames:** start `a.png`", TAKES + "| T01 | 360p | ✓ | x |\n")
    assert head_of(project, "S04") == 0.0


def test_missing_prompt_file_is_project_error(project):
    with pytest.raises(ProjectError, match="S99"):
        head_of(project, "S99")
    with pytest.raises(ProjectError, match="S99"):
        append_take(project, "S99", "T01", "360p", "n")


def test_append_take_keeps_lf(project):
    _shot(project, "S03", "**Frames:** start `a.png`")
    p = project / "05_prompts" / "S03.md"
    p.write_bytes(p.read_bytes().replace(b"\r\n", b"\n"))
    append_take(project, "S03", "T01", "360p", "n")
    assert b"\r" not in p.read_bytes()


def test_trim_and_head_notes_ignore_case(project):
    rows = TAKES + "| T01 | 720p | ✓ | Trim 3.2s, HEAD 0.5s |\n| T02 | 720p | | TRIM AT 2s |\n"
    _shot(project, "S04", "**Frames:** start `a.png`", rows)
    t1, t2 = takes(project, "S04")
    assert (t1.trim, t1.head) == (3.2, 0.5) and t2.trim == 2.0


def test_newest_take_is_the_highest_number_with_a_clip_kept_or_not(project):
    rows = TAKES + "| T01 | 360p | ✓ | a |\n| T02 | 720p | | b |\n| T10 | 360p | | c |\n"
    _shot(project, "S03", "**Frames:** start `a.png`", rows)
    assert newest_take(project, "S03") == (None, None)
    gen = project / "06_generations"
    gen.mkdir()
    (gen / "S03_T01_360p.mp4").write_bytes(b"x")
    (gen / "S03_T02_720p.mp4").write_bytes(b"x")
    clip, take = newest_take(project, "S03")  # T10 has no clip; T02 beats the kept T01
    assert clip == gen / "S03_T02_720p.mp4" and take.take == "T02"
    assert kept_take(project, "S03")[1].take == "T01"  # kept_take stays strict
    assert newest_take(project, "S99") == (None, None)


def test_takes_on_disk_yields_each_clip_that_exists_newest_first(project):
    rows = TAKES + "| T01 | 360p | ✓ | a |\n| T02 | 720p | | b |\n| T10 | 360p | | c |\n| T11 | 360p | | d |\n"
    _shot(project, "S03", "**Frames:** start `a.png`", rows)
    assert list(takes_on_disk(project, "S03")) == [] and list(takes_on_disk(project, "S99")) == []
    gen = project / "06_generations"
    gen.mkdir()
    for n in ("S03_T01_360p.mp4", "S03_T02_720p.mp4", "S03_T10_360p.mp4"):
        (gen / n).write_bytes(b"x")
    found = list(takes_on_disk(project, "S03"))  # T11 has no clip; T10 sorts above T02 by number, not as text
    assert [(c.name, t.take) for c, t in found] == [("S03_T10_360p.mp4", "T10"), ("S03_T02_720p.mp4", "T02"),
                                                   ("S03_T01_360p.mp4", "T01")]
    assert newest_take(project, "S03") == found[0]


# --- grouped takes ---

from story_shorts import shotfile as sf  # noqa: E402
from story_shorts.shotfile import (  # noqa: E402
    GroupPiece, append_group_run, group_clip, group_runs, group_sidecar, next_free_run, parse_group, piece_note, piece_of)


def _group(project, head, body, runs=sf.RUNS_HEADER):
    (project / "05_prompts").mkdir(exist_ok=True)
    (project / "05_prompts/G01.md").write_text(
        f"{head}\n\n**Group:** S02 0-7s · S03 7-12s · S04 12-17s\n{body}\n## Prompt (3 words)\n\n```\nONE TAKE: a b\n```\n\n{runs}",
        encoding="utf-8")


def test_parse_shot_reads_the_group_line(project):
    _shot(project, "S03", "**Frames:** start `04_frames/a.png`", extra="**Group:** G01 · shot 2 of 3 · 7-12s\n")
    assert parse_shot(project, "S03").group == "G01"


def test_parse_shot_without_a_group_line_is_ungrouped(project):
    _shot(project, "S03", "**Frames:** start `04_frames/a.png`")
    assert parse_shot(project, "S03").group is None


def test_piece_note_round_trips_and_never_looks_like_a_trim_or_head():
    note = piece_note("G01", "R01", 2, 3, 7.12, 12, 7, 12)
    assert note == "group G01 R01 piece 2 of 3, from 7.12s to 12s of the group take (planned 7s to 12s)"
    assert piece_of(note + ", api US$0.529, 5s") == GroupPiece("G01", "R01", 2, 3)
    assert piece_of("good take") is None
    assert not sf._TRIM.search(note) and not sf._HEAD.search(note)


def test_takes_sets_the_group_on_a_piece_row_and_none_on_an_old_row(project):
    note = piece_note("G01", "R01", 1, 3, 0, 7.12, 0, 7) + ", trim 7s"
    _shot(project, "S02", "**Frames:** start `04_frames/a.png`",
          takes_block=TAKES + f"| T01 | 480p |  | {note} |\n| T02 | 480p |  | plain |\n")
    one, two = takes(project, "S02")
    assert one.group == GroupPiece("G01", "R01", 1, 3) and one.trim == 7.0
    assert two.group is None


def test_parse_group_reference_group(project):
    _group(project, "# G01 · 17s · Ingredients→Video (group of 3: S02, S03, S04)",
           "**Attach:** `02_references/characters/mira/character-sheet.png` · `02_references/characters/ben/character-sheet.png`\n")
    g = parse_group(project, "G01")
    assert (g.total, g.mode, g.frames, g.chain_from) == (17, "r2v", [], None)
    assert [tuple(m) for m in g.members] == [("S02", 7, 0, 7), ("S03", 5, 7, 12), ("S04", 5, 12, 17)]
    assert len(g.attach) == 2 and g.prompt == "ONE TAKE: a b"
    one = g.as_shot()
    assert (one.id, one.duration, one.mode, one.route) == ("G01", 17, "r2v", "frames")


def test_parse_group_frame_group_with_chain(project):
    _group(project, "# G01 · 17s · Frames→Video (group of 3: S02, S03, S04)",
           "**Frames:** start = the last frame of the kept S01 take (chained) · end `04_frames/S04_end.png`\n")
    g = parse_group(project, "G01")
    assert (g.mode, g.chain_from, g.chain_end, g.attach) == ("i2v", "S01", "04_frames/S04_end.png", [])
    _group(project, "# G01 · 17s · Frames→Video (group of 3: S02, S03, S04)", "**Frames:** start `04_frames/S02_start.png` · end `04_frames/S04_end.png`\n")
    assert parse_group(project, "G01").frames == ["04_frames/S02_start.png", "04_frames/S04_end.png"]


def test_parse_group_missing_file(project):
    with pytest.raises(ProjectError, match=r"05_prompts/G01\.md not found: run story-shorts prompts"):
        parse_group(project, "G01")


def test_group_runs_and_next_free_run_count_rows_and_files(project):
    _group(project, "# G01 · 17s · Ingredients→Video (group of 3: S02, S03, S04)", "",
           runs=sf.RUNS_HEADER + "| R01 | 480p | S02 T03, S03 T01, S04 T02 | api US$1.800, 17s |\n")
    (run,) = group_runs(project, "G01")
    assert (run.run, run.res, run.pieces) == ("R01", "480p", [("S02", "T03"), ("S03", "T01"), ("S04", "T02")])
    assert next_free_run(project, "G01") == "R02"
    (project / "06_generations/_groups").mkdir(parents=True)
    (project / "06_generations/_groups/G01_R05_480p.mp4").write_bytes(b"x")
    assert next_free_run(project, "G01") == "R06"
    assert next_free_run(project, "G02") == "R01"


def test_append_group_run_adds_a_runs_table_to_a_file_with_none(project):
    (project / "05_prompts").mkdir()
    (project / "05_prompts/G01.md").write_text("# G01 · 17s · x\n\n**Group:** S02 0-17s\n", encoding="utf-8")
    append_group_run(project, "G01", "R01", "480p", [("S02", "T01"), ("S03", "T01")], "note here")
    text = (project / "05_prompts/G01.md").read_text(encoding="utf-8")
    assert "## Runs\n\n| Run | Res | Pieces | Notes |\n|---|---|---|---|\n| R01 | 480p | S02 T01, S03 T01 | note here |\n" in text
    append_group_run(project, "G01", "R02", "720p", [("S02", "T02")], "again")
    assert [r.run for r in group_runs(project, "G01")] == ["R01", "R02"]


def test_group_clip_and_sidecar_names(project):
    assert group_clip(project, "G01", "R01", "480p") == project / "06_generations/_groups/G01_R01_480p.mp4"
    assert group_sidecar(project, "G01", "R01", "480p") == project / "06_generations/_groups/G01_R01_480p.json"


def test_wants_audio_reads_the_shots_mute_flag(tmp_path):
    import json

    from story_shorts.shotfile import wants_audio

    assert wants_audio(tmp_path, "S01")  # no shots.json: sound is wanted
    d = tmp_path / "05_prompts"
    d.mkdir()
    (d / "shots.json").write_text(json.dumps({"shots": [
        {"id": "S01", "audio": {"mute": True}}, {"id": "S02", "audio": {"duck": 6}}, {"id": "S03"},
        {"id": "S04", "audio": {"mute": False}}]}), encoding="utf-8")
    assert not wants_audio(tmp_path, "S01")
    assert all(wants_audio(tmp_path, s) for s in ("S02", "S03", "S04", "S09"))
    assert not wants_audio(tmp_path, "S01", "S01") and wants_audio(tmp_path, "S01", "S02")  # a group: any shot wants it
    (d / "shots.json").write_text("{not json", encoding="utf-8")
    assert wants_audio(tmp_path, "S01")
