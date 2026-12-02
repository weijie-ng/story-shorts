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


# ---- flaws logged with `story-shorts flaw` ----

from story_shorts.cli import main


def test_logged_flaws_join_the_rejects_and_format(tmp_path):
    _report(tmp_path, "S01_T01", **REJECT)
    (tmp_path / "qc" / "flaws.json").write_text(json.dumps([
        {"n": 1, "shot": "S01", "take": "T01", "text": "the trunk lid floats", "kind": "must-fix", "answer": None},
        {"n": 2, "shot": "S01", "take": "T01", "text": "trimmed over a pop", "kind": "hidden by an edit",
         "answer": "keep it"},
        {"n": 3, "shot": "S01", "take": "T02", "text": "other take", "kind": "must-fix", "answer": None}]),
        encoding="utf-8")
    items = known_flaws(tmp_path, _rows())
    assert [x["kind"] for x in items] == ["must-fix", "hidden by an edit", "reject"]
    lines = format_known_flaws(items)
    assert "story-shorts flaw --answer N" in lines[0]
    assert "  S01 T01 must-fix #1 at 4.20s: the trunk lid floats [open]" in lines
    assert "  S01 T01 hidden by an edit #2 at 4.20s: trimmed over a pop [answered: keep it]" in lines
    assert any(ln.startswith("  S01 T01 reject 3/10 at 4.20s") for ln in lines)


def test_unreadable_flaws_file_is_skipped(tmp_path):
    (tmp_path / "qc").mkdir()
    (tmp_path / "qc" / "flaws.json").write_text("{nope", encoding="utf-8")
    assert known_flaws(tmp_path, _rows()) == []
    (tmp_path / "qc" / "flaws.json").write_text('{"a": 1}', encoding="utf-8")
    assert known_flaws(tmp_path, _rows()) == []


def test_flaw_command_logs_answers_and_lists(film, monkeypatch, capsys):
    monkeypatch.chdir(film)
    assert main(["flaw"]) == 0
    assert "no flaws logged" in capsys.readouterr().out
    assert main(["flaw", "S04", "T02", "the trunk lid floats at 2.1 s"]) == 0
    assert main(["flaw", "S04", "T02", "trimmed over it", "--edit"]) == 0
    data = json.loads((film / "qc" / "flaws.json").read_text(encoding="utf-8"))
    assert [(e["n"], e["kind"], e["answer"]) for e in data] == [(1, "must-fix", None), (2, "hidden by an edit", None)]
    assert data[0]["shot"] == "S04" and data[0]["take"] == "T02" and data[0]["logged"]
    capsys.readouterr()
    assert main(["flaw", "--answer", "2", "keep it: the user, at the v2 export"]) == 0
    assert main(["flaw", "--answer", "2", "no, retake"]) == 0  # replaces the earlier answer
    assert main(["flaw", "--list"]) == 0
    out = capsys.readouterr().out
    assert "#1 S04 T02 must-fix: the trunk lid floats at 2.1 s [open]" in out
    assert "[answered: no, retake]" in out and "keep it" not in out
    assert json.loads((film / "qc" / "flaws.json").read_text(encoding="utf-8"))[1]["answered"]


def test_flaw_command_errors_are_plain(film, monkeypatch, capsys):
    monkeypatch.chdir(film)
    assert main(["flaw", "bad", "T01", "x"]) == 2
    assert main(["flaw", "S01", "take1", "x"]) == 2
    assert main(["flaw", "--answer", "9", "yes"]) == 2
    assert main(["flaw", "S01"]) == 2
    err = capsys.readouterr().err
    assert "not a shot id" in err and "not a take" in err and "no logged flaw number 9" in err


def test_a_hand_edited_entry_with_kind_reject_still_formats():
    item = {"id": "S04", "take": "T02", "start": 1.5, "flaw": "the trunk lid floats", "kind": "reject", "n": 7,
            "answer": None}
    assert format_known_flaws([item])[1] == "  S04 T02 reject #7 at 1.50s: the trunk lid floats [open]"


def test_flaws_file_with_a_bom_is_read_and_an_unusable_one_is_said(tmp_path):
    from story_shorts.known_flaws import cut_flaw_lines

    (tmp_path / "qc").mkdir()
    entry = [{"n": 1, "shot": "S01", "take": "T01", "text": "the lid floats", "kind": "must-fix"}]
    (tmp_path / "qc" / "flaws.json").write_bytes(b"\xef\xbb\xbf" + json.dumps(entry).encode("utf-8"))
    assert [x["flaw"] for x in known_flaws(tmp_path, _rows())] == ["the lid floats"]
    (tmp_path / "qc" / "flaws.json").write_text("{nope", encoding="utf-8")
    cut = tmp_path / "07_edit" / "roughcut_v1.mp4"
    cut.parent.mkdir()
    cut.with_suffix(".edl.json").write_text(json.dumps({"shots": []}), encoding="utf-8")
    assert any("qc/flaws.json could not be read" in ln for ln in cut_flaw_lines(tmp_path, cut))


def test_flaw_command_notes_a_take_the_latest_cut_does_not_use(film, monkeypatch, capsys):
    monkeypatch.chdir(film)
    assert main(["flaw", "S04", "T02", "the trunk lid floats at 2.1 s"]) == 0  # no cut yet: no note
    assert "note:" not in capsys.readouterr().out
    cut = film / "07_edit" / "roughcut_v3.mp4"
    cut.parent.mkdir(exist_ok=True)
    cut.write_bytes(b"")
    assert main(["flaw", "S04", "T02", "again"]) == 0  # a cut without an edit list: no note
    assert "note:" not in capsys.readouterr().out
    cut.with_suffix(".edl.json").write_text(json.dumps({"shots": [{"id": "S04", "clip": "04_clips/S04_T01.mp4"}]}),
                                            encoding="utf-8")
    assert main(["flaw", "S04", "T02", "the lid again"]) == 0
    out = capsys.readouterr().out
    assert "logged #3" in out
    assert "note: S04 T02 is not in roughcut_v3; the block prints it only once a cut uses that take" in out
    assert main(["flaw", "S04", "T01", "the lid"]) == 0
    assert "note:" not in capsys.readouterr().out


def test_header_says_a_kept_reject_has_no_number_and_where_its_answer_goes(tmp_path):
    _report(tmp_path, "S01_T01", **REJECT)
    header = format_known_flaws(known_flaws(tmp_path, _rows()))[0]
    assert "a kept reject has no number: write its answer under ## Decisions in production.md" in header
