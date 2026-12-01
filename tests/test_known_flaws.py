import json

from story_shorts.known_flaws import format_known_flaws, known_flaws


def _report(root, item, **data):
    f = root / "qc" / "clips" / f"{item}.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"item": item, **data}), encoding="utf-8")


def _rows(take="T01", sid="S01", start=4.2):
    return [{"id": sid, "start": start, "clip": f"06_generations/{sid}_{take}_720p.mp4"}]


REJECT = {"adjusted_verdict": "reject", "review": {"verdict": "keep", "score": 3, "summary": "bad take"},
          "flags": [{"severity": "low", "text": "minor"}, {"severity": "high", "text": "the door opens by itself"}]}


def test_reject_in_the_cut_is_listed(tmp_path):
    _report(tmp_path, "S01_T01", **REJECT)
    (item,) = known_flaws(tmp_path, _rows())
    assert (item["id"], item["take"], item["start"], item["score"]) == ("S01", "T01", 4.2, 3)
    assert item["flaw"] == "the door opens by itself"


def test_keep_and_fix_are_not_listed(tmp_path):
    for verdict in ("keep", "fix"):
        _report(tmp_path, "S01_T01", adjusted_verdict=verdict, review={"verdict": "reject", "score": 3})
        assert known_flaws(tmp_path, _rows()) == []


def test_the_cut_clip_decides_not_the_table(tmp_path):
    _report(tmp_path, "S01_T01", **REJECT)
    _report(tmp_path, "S01_T02", adjusted_verdict="keep")
    (item,) = known_flaws(tmp_path, _rows("T01"))
    assert item["take"] == "T01"
    assert known_flaws(tmp_path, _rows("T02")) == []


def test_missing_or_bad_report_is_skipped(tmp_path):
    assert known_flaws(tmp_path, _rows()) == []
    f = tmp_path / "qc" / "clips" / "S01_T01.json"
    f.parent.mkdir(parents=True)
    f.write_text("{not json", encoding="utf-8")
    assert known_flaws(tmp_path, _rows()) == []
    f.write_text("[1, 2]", encoding="utf-8")
    assert known_flaws(tmp_path, _rows()) == []
    assert known_flaws(tmp_path, [{"id": "S02", "start": 0, "clip": "odd.mp4"}, {"id": "S03"}]) == []


def test_falls_back_to_the_review_verdict(tmp_path):
    _report(tmp_path, "S01_T01", review={"verdict": "reject", "score": 2, "summary": "the cat is gone"})
    (item,) = known_flaws(tmp_path, _rows())
    assert item["score"] == 2 and item["flaw"] == "the cat is gone"


def test_format(tmp_path):
    assert format_known_flaws([]) == []
    lines = format_known_flaws([{"id": "S01", "take": "T01", "start": 4.2, "score": 3, "flaw": "x" * 200}])
    assert lines[0].startswith("Known flaws")
    assert "S01 T01 reject 3/10 at 4.20s: " + "x" * 80 in lines[1]
    assert "x" * 81 not in lines[1]


def test_a_start_that_is_not_a_number_never_raises(tmp_path):
    _report(tmp_path, "S01_T01", **REJECT)
    for bad in ("soon", [1], None):
        items = known_flaws(tmp_path, _rows(start=bad))
        assert items[0]["start"] == 0.0
        assert "at 0.00s" in format_known_flaws(items)[1]
