"""The offline half of the live grouped-take comparison: fake sidecar, spend log and reports, every column pinned."""
import importlib.util
import json
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parent / "live" / "group_compare.py"
spec = importlib.util.spec_from_file_location("group_compare", SCRIPT)
gc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gc)


def _write(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def _flag(category, at=None, severity="medium"):
    return {"category": category, "severity": severity, "text": "x", "at": at}


def _spend(root: Path, entries: list) -> None:
    path = root / ".story-shorts" / "spend.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(e) + "\n" for e in entries), encoding="utf-8")


def _film(root: Path, *, runs=("R01",), solo_retake=True):
    """A group G01 of S02 S03 S04 with one or two runs, and each shot made alone (S03 twice when solo_retake)."""
    for n, run in enumerate(runs):
        _write(root / "06_generations" / "_groups" / f"G01_{run}_480p.json", {
            "group": "G01", "run": run, "res": "480p", "cost_usd": 1.8, "seconds": 17.0,
            "cuts": [{"after": "S02", "before": "S03", "planned_s": 7, "found_s": 7.12, "found": True, "step": 31.0},
                     {"after": "S03", "before": "S04", "planned_s": 12, "found_s": 12, "found": False, "step": 0.0}],
            "pieces": [{"shot": "S02", "take": f"T0{1 + n}", "from_s": 0.0, "to_s": 7.12, "planned_s": 7},
                       {"shot": "S03", "take": f"T0{1 + n}", "from_s": 7.12, "to_s": 12.0, "planned_s": 5},
                       {"shot": "S04", "take": f"T0{1 + n}", "from_s": 12.0, "to_s": 17.0, "planned_s": 5}]})
    spend = [{"ts": f"2026-12-10T10:0{n}:00", "command": "shot", "item": f"G01_{run}_480p", "usd": 1.8}
             for n, run in enumerate(runs)]
    # shots made alone: S02 T05, S03 T05 and T06 (a retake), S04 T05; the pieces have no spend line of their own
    alone = [("S02", "T05", 0.34), ("S03", "T05", 0.25), ("S04", "T05", 0.25)] + ([("S03", "T06", 0.25)] if solo_retake else [])
    spend += [{"ts": f"2026-12-10T11:0{n}:00", "command": "shot", "item": f"{s}_{t}_480p", "usd": u}
              for n, (s, t, u) in enumerate(alone)]
    spend.append({"ts": "2026-12-10T12:00:00", "command": "check-clip", "item": "S02_T05", "usd": 0.01})
    _spend(root, spend)


def test_the_cut_error_is_found_minus_planned_and_a_missed_cut_has_none(tmp_path):
    _film(tmp_path)
    out = gc.compare(tmp_path, "G01", "R01")
    cuts = out["grouped"]["cut_error_s"]
    assert [c["between"] for c in cuts] == ["S02/S03", "S03/S04"]
    assert cuts[0]["error_s"] == pytest.approx(0.12) and cuts[1]["error_s"] is None and cuts[1]["found"] is False
    assert out["alone"]["cut_error_s"] is None


def test_identity_is_counted_for_the_first_and_the_last_shot_each_way(tmp_path):
    _film(tmp_path)
    _write(tmp_path / "qc" / "clips" / "S02_T01.json", {"flags": [_flag("identity")]})
    _write(tmp_path / "qc" / "clips" / "S04_T01.json", {"flags": [_flag("identity"), _flag("identity"), _flag("other")]})
    _write(tmp_path / "qc" / "groups" / "G01_R01.json", {"flags": [
        _flag("identity", at=14.0), _flag("identity", at=3.0), _flag("identity", at=9.0), _flag("identity", at=None)]})
    _write(tmp_path / "qc" / "clips" / "S02_T05.json", {"flags": []})
    _write(tmp_path / "qc" / "clips" / "S04_T05.json", {"flags": [_flag("identity")]})
    out = gc.compare(tmp_path, "G01", "R01")
    # early: the S02 piece's one flag; late: the S04 piece's two. The group report's flags are their own rows.
    assert out["grouped"]["identity"] == {"early": 1, "late": 2}
    assert out["grouped"]["group_check"]["identity"] == {"early": 1, "late": 1}
    assert out["alone"]["identity"] == {"early": 0, "late": 1}


def test_a_missing_report_is_not_read_never_zero(tmp_path):
    _film(tmp_path)
    out = gc.compare(tmp_path, "G01", "R01")
    assert out["grouped"]["identity"] == {"early": None, "late": None}
    assert out["alone"]["identity"] == {"early": None, "late": None}
    assert all(v is None for v in out["grouped"]["continuity"].values())
    assert "not read" in gc.render(out)


def test_continuity_flags_come_from_one_report_per_shot_in_both_arms(tmp_path):
    _film(tmp_path)
    _write(tmp_path / "qc" / "groups" / "G01_R01.json", {"flags": [
        _flag("position", at=7.1), _flag("position", at=12.0), _flag("screen_direction", at=12.0), _flag("light", at=7.1),
        _flag("look", at=7.1), _flag("look", at=12.0), _flag("timing", at=7.1)]})
    _write(tmp_path / "qc" / "clips" / "S03_T01.json", {"flags": [_flag("light"), _flag("position"), _flag("jump")]})
    _write(tmp_path / "qc" / "clips" / "S04_T01.json", {"flags": [_flag("position")]})
    _write(tmp_path / "qc" / "clips" / "S03_T05.json", {"flags": [_flag("light"), _flag("look"), _flag("jump")]})
    _write(tmp_path / "qc" / "clips" / "S03_T06.json", {"flags": [_flag("light")]})  # a retake: not counted again
    out = gc.compare(tmp_path, "G01", "R01")
    assert out["grouped"]["continuity"] == {"position": 2, "screen_direction": 0, "light": 1, "look": 0}
    assert out["alone"]["continuity"] == {"position": 0, "screen_direction": 0, "light": 1, "look": 1}
    assert out["grouped"]["group_check"]["continuity"] == {"position": 2, "screen_direction": 1, "light": 1, "look": 2}


def test_cost_counts_the_group_calls_and_a_retake_is_a_take_beyond_the_first(tmp_path):
    _film(tmp_path)
    out = gc.compare(tmp_path, "G01", "R01")
    assert out["grouped"]["cost"] == {"usd": 1.8, "calls": 1, "retakes": 0, "retake_usd": 0.0}
    # the review call is not a shot call; S03 T06 is the one retake
    assert out["alone"]["cost"] == {"usd": 1.09, "calls": 4, "retakes": 1, "retake_usd": 0.25}
    assert out["alone"]["takes"] == {"S02": ["T05"], "S03": ["T05", "T06"], "S04": ["T05"]}


def test_a_second_group_run_is_a_retake_of_the_group(tmp_path):
    _film(tmp_path, runs=("R01", "R02"), solo_retake=False)
    out = gc.compare(tmp_path, "G01", "R02")
    assert out["grouped"]["cost"] == {"usd": 3.6, "calls": 2, "retakes": 1, "retake_usd": 1.8}
    assert out["alone"]["cost"]["retakes"] == 0 and out["alone"]["cost"]["calls"] == 3


def test_a_piece_is_never_counted_as_a_take_made_alone(tmp_path):
    _film(tmp_path, solo_retake=False)
    path = tmp_path / ".story-shorts" / "spend.jsonl"
    with path.open("a", encoding="utf-8") as f:  # a stray spend line named like a piece
        f.write(json.dumps({"ts": "2026-12-10T13:00:00", "command": "shot", "item": "S03_T01_480p", "usd": 9.0}) + "\n")
    out = gc.compare(tmp_path, "G01", "R01")
    assert out["alone"]["takes"]["S03"] == ["T05"] and out["alone"]["cost"]["usd"] == 0.84


def test_compare_writes_the_markdown_table_and_render_shows_each_column(tmp_path):
    _film(tmp_path)
    _write(tmp_path / "qc" / "groups" / "G01_R01.json", {"flags": [_flag("position", at=7.1)]})
    out = gc.compare(tmp_path, "G01", "R01")
    md = (tmp_path / "qc" / "groups" / "G01_comparison.md").read_text(encoding="utf-8")
    assert md == gc.render(out)
    for need in ("| Measure | Grouped | Alone |", "Identity flags, first shot (early)", "Identity flags, last shot (late)",
                 "Continuity flags: position", "Continuity flags: screen_direction", "Continuity flags: light",
                 "Continuity flags: look", "Group check: continuity flags: position", "Group check: identity flags in the last piece",
                 "| Cost (US$) | 1.800 | 1.090 |", "| Retakes | 0 | 1 |",
                 "| S02/S03 | 7 | 7.12 | +0.12 |", "| S03/S04 | 12 | no cut found | n/a |", "at least 3 groups"):
        assert need in md, need


def test_write_false_leaves_the_folder_alone(tmp_path):
    _film(tmp_path)
    gc.compare(tmp_path, "G01", "R01", write=False)
    assert not (tmp_path / "qc" / "groups" / "G01_comparison.md").exists()


def test_a_missing_sidecar_is_an_error(tmp_path):
    with pytest.raises(FileNotFoundError, match="G01 R01"):
        gc.compare(tmp_path, "G01", "R01")
