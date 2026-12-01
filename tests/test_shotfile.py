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
