import importlib.util
import json
from pathlib import Path

SCRIPT = Path(__file__).parent / "live" / "calibrate_cut_tone.py"
spec = importlib.util.spec_from_file_location("calibrate_cut_tone", SCRIPT)
cal = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cal)


def _row(dl, a, b, label):
    return {"dL": dl, "da": a, "db": b, "label": label}


def test_groups_that_separate_give_the_midpoint():
    rows = [_row(2, 1, 1, "ok"), _row(-6, 0, 2, "ok"), _row(14, 0, 0, "mistake"), _row(-20, 0, 0, "mistake")]
    out = cal.suggest(rows)["light_dl"]
    assert out["ok"] == [2.0, 6.0] and out["mistake"] == [14.0, 20.0]
    assert out["max_ok"] == 6.0 and out["min_mistake"] == 14.0 and out["limit"] == 10.0


def test_the_chroma_is_worked_out_from_a_and_b():
    rows = [_row(0, 3, 4, "ok"), _row(0, 6, 8, "mistake")]
    out = cal.suggest(rows)["look_chroma"]
    assert out["ok"] == [5.0] and out["mistake"] == [10.0] and out["limit"] == 7.5


def test_groups_that_overlap_give_no_limit_and_count_the_overlap():
    rows = [_row(5, 0, 0, "ok"), _row(15, 0, 0, "ok"), _row(10, 0, 0, "mistake"), _row(20, 0, 0, "mistake")]
    out = cal.suggest(rows)["light_dl"]
    assert out["limit"] is None
    assert out["text"].startswith("no clean limit: 1 ok above 1 mistake")


def test_one_empty_group_gives_no_limit():
    out = cal.suggest([_row(5, 0, 0, "ok")])["light_dl"]
    assert out["limit"] is None and out["min_mistake"] is None and "at least one ok cut" in out["text"]
    assert cal.suggest([])["look_chroma"]["limit"] is None


def test_other_labels_are_ignored():
    out = cal.suggest([_row(5, 0, 0, "ok"), _row(15, 0, 0, "mistake"), _row(99, 0, 0, "unsure")])["light_dl"]
    assert out["limit"] == 10.0


def test_collect_reads_reports_and_names_the_missing(tmp_path):
    folder = tmp_path / "cutA"
    folder.mkdir()
    (folder / "report.json").write_text(json.dumps({"cuts": [{"cut": "S01>S02", "dL": 3.0, "da": 1.0, "db": 2.0}]}),
                                        encoding="utf-8")
    rows, missing = cal.collect(tmp_path, {"cutA": {"S01>S02": "ok", "S02>S03": "ok"}, "cutB": {"S01>S02": "mistake"}})
    assert rows == [{"cut": "cutA: S01>S02", "dL": 3.0, "da": 1.0, "db": 2.0, "label": "ok"}]
    assert missing == ["cutA: S02>S03", "cutB: S01>S02"]


def test_main_prints_the_summary_and_spends_nothing(tmp_path, capsys):
    folder = tmp_path / "cuts" / "cutA"
    folder.mkdir(parents=True)
    (folder / "report.json").write_text(json.dumps({"cuts": [
        {"cut": "S01>S02", "dL": 2.0, "da": 0.0, "db": 0.0}, {"cut": "S02>S03", "dL": 16.0, "da": 0.0, "db": 0.0}]}),
        encoding="utf-8")
    labels = tmp_path / "labels.json"
    labels.write_text(json.dumps({"cutA": {"S01>S02": "ok", "S02>S03": "mistake"}}), encoding="utf-8")
    assert cal.main([str(tmp_path / "cuts"), str(labels)]) == 0
    out = capsys.readouterr().out
    assert "2 labelled cuts" in out and "limit 9" in out
    assert cal.main([]) == 2
