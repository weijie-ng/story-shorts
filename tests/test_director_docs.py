"""Director doc facts whose loss would cost money or put a private picture online."""
import re
import shlex
import subprocess

import pytest

from conftest import PLUGIN

DIRECTOR = PLUGIN / "skills" / "director"


def test_the_director_keeps_the_rules_that_guard_money_and_privacy():
    skill = (DIRECTOR / "SKILL.md").read_text(encoding="utf-8")
    driver = (DIRECTOR / "references" / "photoreal-and-driver.md").read_text(encoding="utf-8")
    assert "`story-shorts approve animatic`" in skill and "`story-shorts approve pilot --shots S01,S04`" in skill
    assert "`story-shorts take cause <shot>" in skill
    assert "with their own confirmation that neither shows" in driver
    assert "what leaves the machine" in driver
    assert "**Never run it again.**" in driver


@pytest.mark.ffmpeg
def test_the_shot_sheet_line_finds_each_cut(tmp_path):
    """The director's own ffmpeg line for a video the user brings, run on three one-second colours."""
    skill = (DIRECTOR / "SKILL.md").read_text(encoding="utf-8")
    (line,) = re.findall(r"`(ffmpeg -hide_banner -y -i \"raw/<file>\" .*?) 2>&1 \| grep", skill)
    (tmp_path / "raw").mkdir()
    (tmp_path / "qc" / "references").mkdir(parents=True)
    colours = [a for c in ("red", "blue", "white") for a in ("-f", "lavfi", "-i", f"color={c}:s=320x180:r=30:d=1")]
    subprocess.run(["ffmpeg", "-v", "error", *colours, "-filter_complex", "concat=n=3", "-pix_fmt", "yuv420p",
                    "raw/a clip.mp4"], cwd=tmp_path, check=True)
    argv = shlex.split(line.replace("<file>", "a clip.mp4").replace("<name>", "clip"))
    log = subprocess.run(argv, cwd=tmp_path, check=True, capture_output=True, text=True, errors="replace").stderr
    assert [float(t) for t in re.findall(r"pts_time:([0-9.]+)", log)] == [0, 1, 2]
    assert "Duration: 00:00:03.00" in log and (tmp_path / "qc" / "references" / "clip_01.png").is_file()
