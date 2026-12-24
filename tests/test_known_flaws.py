import json

import pytest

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
    assert "  S01 T01 hidden by a hand fix #2 at 4.20s: trimmed over a pop (fix: hand fix, suggested, free, no paid call) [answered: keep it]" in lines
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
    assert main(["flaw", "S04", "T02", "trimmed over it", "--hand-fix"]) == 0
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


# ---- the fix type (#45) ----

from story_shorts.known_flaws import FIX_TYPES, display_kind, normalize_fix


def _logged(root, *entries):
    (root / "qc").mkdir(exist_ok=True)
    (root / "qc" / "flaws.json").write_text(json.dumps(list(entries)), encoding="utf-8")


def _entry(n=1, **kw):
    return {"n": n, "shot": "S01", "take": "T01", "text": "the trunk lid floats", "kind": "must-fix",
            "answer": None, **kw}


def test_normalize_fix_accepts_the_five_types_and_spellings():
    assert FIX_TYPES == ("edit", "retake", "blocking", "trim", "hand fix", "accept")
    for t in FIX_TYPES:
        assert normalize_fix(t) == t
    assert normalize_fix("Hand-Fix") == "hand fix"
    assert normalize_fix("hand_fix") == "hand fix"
    assert normalize_fix("nope") is None and normalize_fix(None) is None and normalize_fix(5) is None


def test_a_logged_fix_is_shown_before_the_state(tmp_path):
    _logged(tmp_path, _entry(fix="edit"), _entry(2, fix="retake", answer="x"))
    lines = format_known_flaws(known_flaws(tmp_path, _rows()))
    assert any(ln.startswith("  S01 T01 must-fix #1 at 4.20s: the trunk lid floats (fix: edit, ") and ln.endswith(") [open]") for ln in lines)
    assert "  S01 T01 must-fix #2 at 4.20s: the trunk lid floats (fix: retake, cost not worked out" in lines[2] and lines[2].endswith(") [answered: x]")


def test_old_and_bad_fix_values_show_no_fix(tmp_path):
    _logged(tmp_path, _entry(), _entry(2, fix="bogus"), _entry(3, fix=None))
    lines = format_known_flaws(known_flaws(tmp_path, _rows()))
    assert all("(fix:" not in ln for ln in lines)
    assert "  S01 T01 must-fix #2 at 4.20s: the trunk lid floats [open]" in lines


def test_a_reject_line_has_no_fix(tmp_path):
    _report(tmp_path, "S01_T01", **REJECT)
    assert all("(fix:" not in ln for ln in format_known_flaws(known_flaws(tmp_path, _rows())))


def test_header_names_the_fix_type_only_when_one_is_typed(tmp_path):
    _logged(tmp_path, _entry(fix="edit"))
    typed = format_known_flaws(known_flaws(tmp_path, _rows()))[0]
    assert "(fix: ...)" in typed and "--dry-run" in typed and "export). A line's (fix: ...)" in typed and "next step" in typed
    _logged(tmp_path, _entry())
    plain = format_known_flaws(known_flaws(tmp_path, _rows()))[0]
    assert "(fix:" not in plain and plain.startswith("Known flaws")


def test_hand_fix_kind_is_displayed_not_stored(tmp_path):
    assert display_kind("hidden by an edit") == "hidden by a hand fix"
    assert display_kind("must-fix") == "must-fix"
    _logged(tmp_path, _entry(kind="hidden by an edit"))
    (item,) = known_flaws(tmp_path, _rows())
    assert item["kind"] == "hidden by an edit"


def test_flaw_command_logs_a_fix(film, monkeypatch, capsys):
    monkeypatch.chdir(film)
    assert main(["flaw", "S04", "T02", "x", "--fix", "hand-fix"]) == 0
    assert main(["flaw", "S04", "T02", "y", "--hand-fix"]) == 0
    data = json.loads((film / "qc" / "flaws.json").read_text(encoding="utf-8"))
    assert data[0]["fix"] == "hand fix" and data[1]["fix"] is None
    capsys.readouterr()
    assert main(["flaw", "--list"]) == 0
    out = capsys.readouterr().out
    assert "x (fix: hand fix) [open]" in out
    assert "hidden by a hand fix: y [open]" in out


def test_flaw_command_rejects_a_bad_fix(film, monkeypatch, capsys):
    monkeypatch.chdir(film)
    assert main(["flaw", "S04", "T02", "x", "--fix", "nope"]) == 2
    assert "--fix must be one of edit, retake, blocking, trim, hand fix, accept, not 'nope'" in capsys.readouterr().err
    assert main(["flaw", "S04", "T02", "x"]) == 0
    before = (film / "qc" / "flaws.json").read_text(encoding="utf-8")
    assert main(["flaw", "--answer", "1", "x", "--fix", "edit"]) == 2
    assert "--fix goes with a new flaw" in capsys.readouterr().err
    assert main(["flaw", "--list", "--fix", "edit"]) == 2
    assert main(["flaw", "--fix", "edit"]) == 2
    assert (film / "qc" / "flaws.json").read_text(encoding="utf-8") == before


def test_every_fix_type_prints_its_next_step(film, monkeypatch, capsys):
    monkeypatch.chdir(film)
    want = {"edit": 'next: story-shorts edit S04 T02 "<one positive change>" --ref <character sheet> --dry-run',
            "retake": "fix the shot in 05_prompts/shots.json (or its clay, for a blender shot), run story-shorts prompts, "
                      "then story-shorts shot S04 --res 720p --dry-run",
            "trim": "story-shorts cut",
            "hand-fix": "--hand-fix; no paid call",
            "accept": "next: none"}
    for fix, text in want.items():
        assert main(["flaw", "S04", "T02", "x", "--fix", fix]) == 0
        out = capsys.readouterr().out
        assert "next: " in out and text in out
    assert main(["flaw", "S04", "T02", "y"]) == 0
    assert "next:" not in capsys.readouterr().out


def test_fix_survives_in_the_cut_block(tmp_path):
    from story_shorts.known_flaws import cut_flaw_lines

    _logged(tmp_path, _entry(fix="edit"))
    cut = tmp_path / "07_edit" / "roughcut_v1.mp4"
    cut.parent.mkdir()
    cut.with_suffix(".edl.json").write_text(json.dumps({"shots": _rows()}), encoding="utf-8")
    assert any("(fix: edit, " in ln and ") [open]" in ln for ln in cut_flaw_lines(tmp_path, cut))


def test_flaw_usage_line_names_the_fix_flag(film, monkeypatch, capsys):
    monkeypatch.chdir(film)
    assert main(["flaw", "S04"]) == 2
    assert "--fix" in capsys.readouterr().err


def test_a_retake_of_a_grouped_shot_names_both_ways_and_the_director_chooses():
    from story_shorts.known_flaws import next_step

    text = next_step("retake", "S03", "T01", group="G01")
    assert text == ("next: S03 is in group G01: retake it alone (story-shorts shot S03 --alone --dry-run) or rerun the "
                    "group (story-shorts shot G01 --dry-run); the dry run shows both costs and the director chooses")
    assert next_step("retake", "S03", "T01") == next_step("retake", "S03", "T01", group=None)
    assert "--alone" not in next_step("retake", "S03", "T01")
    for fix in ("trim", "edit", "hand fix", "accept"):  # a piece is a normal take: these do not change
        assert next_step(fix, "S03", "T01", group="G01") == next_step(fix, "S03", "T01")


def test_flaw_prints_the_group_choice_only_for_a_grouped_shot(film, monkeypatch, capsys):
    import json as _json

    from story_shorts.cli import main

    spec = {"shots": [{"id": "S03", "group": "G01"}, {"id": "S04"}]}
    (film / "05_prompts").mkdir(exist_ok=True)
    (film / "05_prompts" / "shots.json").write_text(_json.dumps(spec), encoding="utf-8")
    monkeypatch.chdir(film)
    assert main(["flaw", "S03", "T01", "x", "--fix", "retake"]) == 0
    assert "S03 is in group G01: retake it alone" in capsys.readouterr().out
    assert main(["flaw", "S04", "T01", "x", "--fix", "retake"]) == 0
    assert "in group" not in capsys.readouterr().out


# --- a reject of the group review ---

def _group_report(root, item="G01_R01", **data):
    f = root / "qc" / "groups" / f"{item}.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"item": item, **data}), encoding="utf-8")


def _piece_take(root, sid, take="T01", run="R01"):
    f = root / "05_prompts" / f"{sid}.md"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(f"# {sid}\n\n## Takes\n\n| Take | Res | Kept | Notes |\n|---|---|---|---|\n"
                 f"| {take} | 720p | ✓ | group G01 {run} piece 2 of 3, from 4s to 8s of the group take (planned 4s to 8s) |\n",
                 encoding="utf-8")


def _group_rows():
    return [{"id": s, "start": 4.0 * i, "clip": f"06_generations/{s}_T01_720p.mp4"} for i, s in enumerate(("S01", "S02", "S03"))]


def test_a_group_reject_is_listed_for_every_piece_and_a_piece_keep_does_not_hide_it(tmp_path):
    for s in ("S01", "S02", "S03"):
        _piece_take(tmp_path, s)
        _report(tmp_path, f"{s}_T01", adjusted_verdict="keep")
    _group_report(tmp_path, adjusted_verdict="reject", review={"score": 2, "summary": "her face drifts"},
                  flags=[{"severity": "high", "text": "her face drifts late in the take", "category": "identity"}])
    got = known_flaws(tmp_path, _group_rows())
    assert [x["id"] for x in got] == ["S01", "S02", "S03"]
    assert all(x["group"] == "G01 R01" and x["score"] == 2 for x in got)
    assert "(the group call G01 R01)" in format_known_flaws(got)[1]


def test_a_group_reject_across_one_cut_lists_only_the_shots_it_names(tmp_path):
    for s in ("S01", "S02", "S03"):
        _piece_take(tmp_path, s)
    _group_report(tmp_path, adjusted_verdict="reject", review={"score": 3},
                  flags=[{"severity": "high", "text": "(between S02/S03) she leaves left, enters left"}])
    assert [x["id"] for x in known_flaws(tmp_path, _group_rows())] == ["S02", "S03"]


def test_each_shot_lists_the_group_flaw_that_touches_it(tmp_path):
    for s in ("S01", "S02", "S03"):
        _piece_take(tmp_path, s)
    _group_report(tmp_path, adjusted_verdict="reject", review={"score": 3}, flags=[
        {"severity": "high", "text": "(between S01/S02) the cup jumps left"},
        {"severity": "high", "text": "(between S02/S03) she reverses direction"}])
    by_id = {}
    for x in known_flaws(tmp_path, _group_rows()):
        by_id.setdefault(x["id"], []).append(x["flaw"])
    assert by_id == {"S01": ["(between S01/S02) the cup jumps left"], "S02": ["(between S01/S02) the cup jumps left"],
                     "S03": ["(between S02/S03) she reverses direction"]}


def test_a_group_flaw_across_a_cut_that_names_no_shot_touches_every_piece(tmp_path):
    for s in ("S01", "S02", "S03"):
        _piece_take(tmp_path, s)
    _group_report(tmp_path, adjusted_verdict="reject", review={"score": 3},
                  flags=[{"severity": "high", "text": "(between the second and third shots) she reverses"}])
    got = known_flaws(tmp_path, _group_rows())
    assert [x["id"] for x in got] == ["S01", "S02", "S03"]
    assert format_known_flaws(got)


def test_a_group_keep_or_a_missing_group_report_lists_nothing(tmp_path):
    _piece_take(tmp_path, "S01")
    assert known_flaws(tmp_path, _group_rows()[:1]) == []
    _group_report(tmp_path, adjusted_verdict="keep", review={"verdict": "reject"})
    assert known_flaws(tmp_path, _group_rows()[:1]) == []


# --- a suggested fix from the flags that raised the flaw ---

def _flag(category, severity="high", at=None):
    return {"category": category, "severity": severity, "text": f"a {category} flaw", "at": at}


def test_a_kept_reject_shows_its_stored_suggested_fix(tmp_path):
    _report(tmp_path, "S01_T01", adjusted_verdict="reject", review={"score": 3}, suggested_fix="edit",
            flags=[_flag("motion")])
    (item,) = known_flaws(tmp_path, _rows())
    assert item["fix"] == "edit" and item["fix_source"] == "suggested"
    assert "a motion flaw (fix: edit, suggested, " in format_known_flaws([item])[1]


def test_an_old_report_has_its_suggestion_worked_out_and_a_bad_stored_one_is_ignored(tmp_path):
    _report(tmp_path, "S01_T01", adjusted_verdict="reject", review={"score": 3}, flags=[_flag("motion")])
    assert known_flaws(tmp_path, _rows())[0]["fix"] == "retake"
    _report(tmp_path, "S01_T01", adjusted_verdict="reject", review={"score": 3}, suggested_fix="bogus",
            flags=[_flag("jump", at=0.1)], metrics={"video_s": 4.0})
    assert known_flaws(tmp_path, _rows())[0]["fix"] == "trim"


def test_a_logged_entry_with_no_fix_takes_the_suggestion_and_a_typed_fix_wins(tmp_path):
    _report(tmp_path, "S01_T01", adjusted_verdict="keep", flags=[_flag("look", at=3.0)])
    _logged(tmp_path, _entry(text="the trunk lid floats at 3.2s"), _entry(2, fix="accept"))
    lines = format_known_flaws(known_flaws(tmp_path, _rows()))
    assert "(fix: edit, suggested, " in lines[1] and lines[1].endswith(") [open]")
    assert lines[2].endswith("(fix: accept, free, no paid call) [open]")
    assert "advice and a starting point, not a decision" in lines[0]


def test_a_group_reject_takes_the_fix_of_the_flag_that_touches_the_shot(tmp_path):
    for s in ("S01", "S02", "S03"):
        _piece_take(tmp_path, s)
    _group_report(tmp_path, adjusted_verdict="reject", review={"score": 3}, flags=[
        {"severity": "high", "text": "(between S01/S02) the cup jumps left", "category": "identity"},
        {"severity": "high", "text": "(between S02/S03) she reverses direction", "category": "screen_direction"}])
    fixes = {x["id"]: x["fix"] for x in known_flaws(tmp_path, _group_rows())}
    assert fixes == {"S01": "edit", "S02": "retake", "S03": "retake"}


def test_flaw_command_prints_the_suggestion_but_stores_none(film, monkeypatch, capsys):
    _report(film, "S04_T02", adjusted_verdict="reject", review={"score": 3}, flags=[_flag("look", at=2.0)])
    monkeypatch.chdir(film)
    assert main(["flaw", "S04", "T02", "the face drifts at 2.1s"]) == 0
    assert "suggested fix: edit" in capsys.readouterr().out
    assert json.loads((film / "qc" / "flaws.json").read_text(encoding="utf-8"))[0]["fix"] is None
    assert main(["flaw", "S04", "T02", "again", "--fix", "retake"]) == 0
    assert "suggested fix" not in capsys.readouterr().out


def test_a_line_carries_its_cost_and_a_failed_cost_leaves_the_block_intact(tmp_path):
    _report(tmp_path, "S01_T01", adjusted_verdict="reject", review={"score": 3}, suggested_fix="trim",
            flags=[_flag("jump")])
    (item,) = known_flaws(tmp_path, _rows())
    assert item["cost"] == "free, no paid call"
    assert "(fix: trim, suggested, free, no paid call)" in format_known_flaws([item])[1]
    _report(tmp_path, "S01_T02", adjusted_verdict="reject", review={"score": 3}, suggested_fix="edit", flags=[_flag("look")])
    items = known_flaws(tmp_path, _rows() + _rows("T02", start=9.0))  # no config in this folder: the cost fails
    assert items[1]["cost"].startswith("cost not worked out")
    lines = format_known_flaws(items)
    assert len(lines) == 3 and "(fix: trim, suggested, free, no paid call)" in lines[1]
    assert "(fix: edit, suggested, cost not worked out" in lines[2]


def test_the_header_no_longer_tells_the_director_to_quote_by_hand(tmp_path):
    _report(tmp_path, "S01_T01", adjusted_verdict="reject", review={"score": 3}, suggested_fix="edit", flags=[_flag("look")])
    header = format_known_flaws(known_flaws(tmp_path, _rows()))[0]
    assert "show its cost beside it" not in header
    assert "estimated cost" in header and "--dry-run is the quote" in header


def test_a_hand_fix_entry_keeps_its_hand_fix_whatever_the_take_suggests(tmp_path):
    _report(tmp_path, "S01_T01", adjusted_verdict="keep", flags=[_flag("look")], suggested_fix="retake")
    _logged(tmp_path, _entry(kind="hidden by an edit"))
    line = format_known_flaws(known_flaws(tmp_path, _rows()))[1]
    assert "(fix: hand fix, suggested, free, no paid call)" in line
    assert "retake" not in line


# --- a typed fix attaches to a logged line, replaces a reject's suggestion, and a must-fix keeps to its own flags ---------

def test_set_fix_attaches_a_fix_to_a_logged_entry_and_logs_nothing_new(film, monkeypatch, capsys):
    monkeypatch.chdir(film)
    _report(film, "S04_T02", adjusted_verdict="reject", review={"score": 3}, flags=[_flag("look", at=2.0)])
    assert main(["flaw", "S04", "T02", "the face drifts at 2.1s"]) == 0
    assert "--set-fix 1 TYPE" in capsys.readouterr().out
    assert main(["flaw", "--set-fix", "1", "Hand-Fix"]) == 0
    out = capsys.readouterr().out
    assert "fix is now hand fix" in out and "next:" in out
    (entry,) = json.loads((film / "qc" / "flaws.json").read_text(encoding="utf-8"))
    assert entry["fix"] == "hand fix" and entry["n"] == 1


def test_set_fix_refuses_an_unknown_entry_a_bad_type_and_company(film, monkeypatch):
    monkeypatch.chdir(film)
    main(["flaw", "S04", "T02", "x"])
    for argv in (["flaw", "--set-fix", "9", "retake"], ["flaw", "--set-fix", "1", "nope"], ["flaw", "--set-fix", "one", "retake"],
                 ["flaw", "--set-fix", "1", "retake", "--fix", "edit"], ["flaw", "--set-fix", "1", "retake", "S04"]):
        assert main(argv) != 0, argv  # main reports a ProjectError and exits non-zero
    assert json.loads((film / "qc" / "flaws.json").read_text(encoding="utf-8"))[0]["fix"] is None


def test_a_typed_fix_of_a_logged_flaw_replaces_the_kept_rejects_suggestion(tmp_path):
    _report(tmp_path, "S01_T01", adjusted_verdict="reject", review={"score": 3}, flags=[_flag("motion")])
    _logged(tmp_path, _entry(fix="edit"))
    reject, entry = [x for x in known_flaws(tmp_path, _rows()) if x["kind"] == "reject" or x.get("n")]
    assert (reject["fix"], reject["fix_source"]) == ("edit", "typed") and entry["fix"] == "edit"
    _logged(tmp_path, _entry(fix="edit", answer="accepted by the user"))  # an answered entry no longer decides
    assert [x["fix"] for x in known_flaws(tmp_path, _rows()) if x["kind"] == "reject"] == ["retake"]


def test_a_must_fix_takes_only_the_suggestion_of_the_flags_that_touch_it(tmp_path):
    _report(tmp_path, "S01_T01", adjusted_verdict="keep", flags=[_flag("look", "low", at=3.0), _flag("jump", "high", at=8.0)])
    _logged(tmp_path, _entry(text="the cup vanishes at 3.1s"))  # only a low flag lies near: no fix, never accept
    (item,) = known_flaws(tmp_path, _rows())
    assert item["fix"] is None and "(fix:" not in format_known_flaws([item])[1]
    _logged(tmp_path, _entry(text="the arm bends at 7.6s"))  # the high jump flag is near
    assert known_flaws(tmp_path, _rows())[0]["fix"] == "retake"
    _logged(tmp_path, _entry(text="the arm bends"))  # no time named: no flag can be said to touch it
    assert known_flaws(tmp_path, _rows())[0]["fix"] is None


@pytest.mark.parametrize("flag", [
    {"severity": "high", "category": "light", "between": "S01/S02", "text": "brightness changes +9.0 L* at the cut"},
    {"severity": "high", "category": "light", "text": "(between S01/S02) the second shot is darker"},
])
def test_a_light_step_between_two_shots_offers_the_tone_match_first(tmp_path, flag):
    for s in ("S01", "S02", "S03"):
        _piece_take(tmp_path, s)
    _group_report(tmp_path, adjusted_verdict="reject", review={"score": 3}, flags=[flag])
    got = known_flaws(tmp_path, _group_rows())
    assert [(x["id"], x["fix"]) for x in got] == [("S01", "hand fix"), ("S02", "hand fix")]
    assert '(fix: hand fix, suggested, free, no paid call: match the light with "tone" in 05_prompts/shots.json' \
        in format_known_flaws(got)[1]
