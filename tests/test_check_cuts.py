import json

import pytest
from fakes import FakeReviewer
from helpers import make_clip

from conftest import spend_lines
from story_shorts.project import ProjectError

pytestmark = pytest.mark.ffmpeg

BRIEF = "Mira finds an old brass compass in the attic.\nIt is raining.\n\n## Beats\n\n1. Not part of the summary.\n"


def _build(root, shots=(("S01", "A"), ("S02", "B"))):
    from story_shorts.cut import build_cut

    (root / "05_prompts").mkdir(exist_ok=True)
    (root / "05_prompts" / "shots.json").write_text(
        json.dumps({"shots": [{"id": s, "scene": sc} for s, sc in shots]}), encoding="utf-8")
    for sid, _ in shots:
        (root / "05_prompts" / f"{sid}.md").write_text(
            f"# {sid} · 1s · x\n\n## Takes\n\n| Take | Res | Kept | Notes |\n|---|---|---|---|\n| T01 | 360p | ✓ | |\n",
            encoding="utf-8")
        make_clip(root / "06_generations" / f"{sid}_T01_360p.mp4", seconds=1.0)
    return build_cut(root, root / "07_edit" / "t.mp4", smooth=False)


def test_story_summary_from_brief(film):
    from story_shorts.check_cuts import story_summary

    (film / "01_story").mkdir(exist_ok=True)
    (film / "01_story" / "brief.md").write_text(BRIEF, encoding="utf-8")
    assert story_summary(film) == "Mira finds an old brass compass in the attic. It is raining."
    (film / "01_story" / "brief.md").write_text("word " * 400 + "\n## X\nno", encoding="utf-8")
    assert len(story_summary(film)) <= 600
    (film / "01_story" / "brief.md").unlink()
    assert story_summary(film) == ""


def test_requires_edl(film):
    from story_shorts.check_cuts import check_cuts

    out = _build(film)
    out.with_suffix(".edl.json").unlink()
    with pytest.raises(ProjectError, match="was not built with story-shorts cut"):
        check_cuts(film, out)


def test_local_report_per_cut(film):
    from story_shorts.check_cuts import check_cuts

    out = _build(film)
    folder = check_cuts(film, out)
    assert folder == film / "qc" / "cuts" / "t"
    data = json.loads((folder / "report.json").read_text(encoding="utf-8"))
    assert len(data["cuts"]) == 1 and len(data["shots"]) == 2
    cut = data["cuts"][0]
    assert cut["cut"] == "S01>S02" and cut["frame"] == 24 and cut["same_scene"] is False and cut["move"] is None
    assert "level_jump_db" in cut and "click" in cut
    assert (folder / "report.md").is_file() and (folder / "cut_S01_S02.png").is_file()
    assert (folder / "sheet_1.jpg").is_file()
    assert spend_lines(film) == []


def test_edl_mismatch(film):
    from story_shorts.check_cuts import check_cuts

    out = _build(film)
    edl = out.with_suffix(".edl.json")
    d = json.loads(edl.read_text(encoding="utf-8"))
    d["shots"][1]["frames"] += 5
    edl.write_text(json.dumps(d), encoding="utf-8")
    with pytest.raises(ProjectError, match="does not match its edit list"):
        check_cuts(film, out)


def test_camera_move_uses_frame_size():
    import numpy as np

    from story_shorts.check_cuts import camera_move

    rng = np.random.default_rng(1)
    a = (rng.random((200, 120, 3)) * 255).astype(np.uint8)
    mv = camera_move(a, a.copy())
    assert mv and abs(mv["dx_px"]) < 0.5 and abs(mv["scale_pct"]) < 0.5


def test_listen_uses_brief_and_records_spend(film):
    from story_shorts.check_cuts import check_cuts

    (film / "01_story").mkdir(exist_ok=True)
    (film / "01_story" / "brief.md").write_text(BRIEF, encoding="utf-8")
    out = _build(film)
    rev = FakeReviewer({"shots": [{"id": "S01", "heard": "wind", "music": True, "voices": "none",
                                   "matches_intent": "no", "cut_in": "smooth", "problems": ["music"]}],
                        "overall": "ok"})
    folder = check_cuts(film, out, listen=True, reviewer=rev)
    assert len(rev.calls) == 1
    images, prompt = rev.calls[0]
    assert "Mira finds an old brass compass in the attic." in prompt and "S01" in prompt
    assert "Not part of the summary" not in prompt and "2.00 seconds" in prompt
    assert len(images) == 1
    lines = spend_lines(film)
    assert len(lines) == 1 and lines[0]["command"] == "check-cuts" and lines[0]["usd"] == 0.01
    data = json.loads((folder / "report.json").read_text(encoding="utf-8"))
    assert data["listen"]["overall"] == "ok" and data["flags"]


def test_failed_listen_still_writes_local_report(film):
    from story_shorts.check_cuts import check_cuts

    out = _build(film)
    folder = check_cuts(film, out, listen=True, reviewer=FakeReviewer(RuntimeError("boom")))
    data = json.loads((folder / "report.json").read_text(encoding="utf-8"))
    assert "boom" in data["listen_error"] and len(data["cuts"]) == 1
    assert spend_lines(film) == []


def test_listen_failure_billed_is_recorded(film):
    from story_shorts.check_cuts import check_cuts
    from story_shorts.review import ReviewFailed

    out = _build(film)
    check_cuts(film, out, listen=True, reviewer=FakeReviewer(ReviewFailed("bad json", billed=True)))
    assert len(spend_lines(film)) == 1


def test_cli_registered(film, monkeypatch, capsys):
    from story_shorts.cli import main

    out = _build(film)
    monkeypatch.chdir(film)
    assert main(["check-cuts", str(out)]) == 0
    assert "S01>S02" in capsys.readouterr().out


def test_label_bar_scales_with_frame_height():
    import numpy as np

    from story_shorts.check_cuts import label

    small = label(np.full((640, 360, 3), 255, np.uint8), "S01 last")
    assert (small[26, -3] == 0).all() and (small[28, -3] == 255).all()
    big = label(np.full((1280, 720, 3), 255, np.uint8), "S01 last")
    assert (big[50, -3] == 0).all() and (big[56, -3] == 255).all()


def test_unicode_space_path(tmp_path, monkeypatch):
    from story_shorts.cli import main
    from story_shorts.init import init_project

    root = tmp_path / "My Films" / "ショート Á"
    init_project(root, title="Test Film")
    _build(root)
    monkeypatch.chdir(root)
    assert main(["check-cuts", "07_edit/t.mp4"]) == 0
    folder = root / "qc" / "cuts" / "t"
    assert (folder / "S01_last.png").is_file() and (folder / "cut_S01_S02.png").is_file()
    assert (folder / "sheet_1.jpg").is_file()


def test_dry_run(film, monkeypatch, capsys):
    from story_shorts.cli import main

    out = _build(film)
    (film / ".env").unlink()
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.chdir(film)
    assert main(["check-cuts", str(out), "--listen", "--dry-run"]) == 0
    text = capsys.readouterr().out
    assert "t.mp4" in text and "Estimate" in text and "Total US$0.01" in text
    assert main(["check-cuts", str(out), "--dry-run"]) == 0
    assert "nothing paid" in capsys.readouterr().out
    assert not (film / "qc" / "cuts" / "t").exists() and spend_lines(film) == []
