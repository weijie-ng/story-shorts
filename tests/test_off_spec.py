"""`story-shorts off-spec`: the Off spec lines pooled over several films' spend logs, on synthetic films."""
import json

import pytest

from story_shorts.cli import main
from story_shorts.off_spec import report
from story_shorts.project import ProjectError
from story_shorts.status import spec_lines, spec_report

M = "gemini-omni-1.2-flash"


def _row(wrong, task="restyle", res="360p", model=M, sentence=False, retry=None, **kw):
    off = ["unreadable"] if wrong is None else (["shape"] if wrong else [])
    row = {"ts": "t", "usd": 0.1, "command": "shot", "item": f"S01_T01_{res}", "detail": "d", "task": task,
           "model": model, "res": res, "asked": {"aspect": "9:16", "fps": 24, "audio": True}, "got": {},
           "off": off, "frame_sentence": sentence}
    if retry is not None:
        row["retry"] = retry
    return {**row, **kw}


def _film(parent, name, *rows, raw=None):
    root = parent / name
    root.mkdir(parents=True)
    (root / "story-shorts.toml").write_text('title = "x"\n', encoding="utf-8")
    if rows or raw is not None:
        log = root / ".story-shorts" / "spend.jsonl"
        log.parent.mkdir()
        log.write_text(raw if raw is not None else "".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    return root


def test_a_single_film_report_equals_its_status_lines(film):
    path = film / ".story-shorts" / "spend.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = [_row(True, sentence=True), _row(False), _row(False, task="edit"),
            {"command": "shot", "item": "S01_T02_360p", "detail": "api, clay restyle 5s, edit task, uploaded clip"}]
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    assert spec_report(rows) == spec_lines(film)


def test_two_films_pool_into_one_line_with_the_film_count(tmp_path):
    a = _film(tmp_path, "a", _row(True), _row(False))
    b = _film(tmp_path, "b", _row(False), _row(False, res="720p"))
    lines = report([str(a), str(b)])
    assert lines[0] == "Pooled over 2 films, 4 paid results."
    assert lines[1].startswith(f"Off spec, restyle on {M} at 360p (2 films): 1 of 3 calls (33%; shape 1).")
    assert "Too few calls for a verdict." in lines[1]
    assert any(x.startswith(f"Off spec, restyle on {M} at 720p (1 film): none in 1 call.") for x in lines)


def test_the_portrait_sentence_split_pools(tmp_path):
    a = _film(tmp_path, "a", _row(True, sentence=True), _row(False))
    b = _film(tmp_path, "b", _row(False, sentence=True))
    assert "  With the portrait sentence: 1 of 2 wrong shape. Without it: 0 of 1." in report([str(a), str(b)])


def test_reruns_are_counted_apart(tmp_path):
    a = _film(tmp_path, "a", _row(True, retry=0), _row(False, retry=1), _row(False, retry=0))
    lines = report([str(a)])
    assert lines[1].startswith(f"Off spec, restyle on {M} at 360p (1 film): 1 of 2 calls")
    assert lines[2].startswith(f"Off spec, restyle on {M} at 360p, reruns (1 film): none in 1 call.")


def test_a_parent_folder_is_expanded_and_a_film_named_twice_counts_once(tmp_path):
    _film(tmp_path / "all", "a", _row(False))
    b = _film(tmp_path / "all", "b", _row(False))
    (tmp_path / "all" / "notes").mkdir()
    lines = report([str(tmp_path / "all"), str(b), str(tmp_path / "all" / "a")])
    assert lines[0] == "Pooled over 2 films, 2 paid results."


def test_a_path_that_is_no_film_is_an_error_naming_it(tmp_path):
    (tmp_path / "empty").mkdir()
    for name in ("empty", "missing"):
        with pytest.raises(ProjectError, match=name):
            report([str(tmp_path / name)])


def test_a_film_without_a_usable_log_is_left_out_and_the_others_still_count(tmp_path):
    a = _film(tmp_path, "a", _row(False))
    none = _film(tmp_path, "nolog")
    bad = _film(tmp_path, "bad", raw=json.dumps(_row(True)) + "\nnot json\n")
    lines = report([str(a), str(none), str(bad)])
    assert lines[0] == "Pooled over 2 films, 2 paid results."
    assert any("nolog: no spend log; left out." in x for x in lines)
    assert any("bad: 1 unreadable line left out." in x for x in lines)


def test_the_small_pool_sentence_goes_at_twenty_calls(tmp_path):
    few = _film(tmp_path, "few", *[_row(False)] * 19)
    many = _film(tmp_path, "many", *[_row(False)] * 20)
    assert "Too few calls" in report([str(few)])[1]
    assert "Too few calls" not in report([str(many)])[1]


def test_every_property_kind_appears_and_old_rows_are_named(tmp_path):
    a = _film(tmp_path, "a", _row(False, off=["fps", "audio"]),
              {"command": "shot", "item": "S01_T01_360p", "detail": "api, clay restyle 5s, wrong shape"})
    text = "\n".join(report([str(a)]))
    assert "frame rate 1" in text and "sound 1" in text
    assert "1 call had no task recorded" in text and "'unknown model'" in text


def test_the_command_prints_and_returns_zero(tmp_path, capsys):
    a = _film(tmp_path, "a", _row(False))
    b = _film(tmp_path, "b", _row(True))
    assert main(["off-spec", str(a), str(b), "--by-film"]) == 0
    out = capsys.readouterr().out
    assert "Pooled over 2 films" in out and f"{a}:" in out
    assert main(["off-spec", str(tmp_path / "nope")]) == 2
