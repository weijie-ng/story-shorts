import json

import pytest

from story_shorts.cli import main
from story_shorts.narrate import line_hash
from story_shorts.project import ProjectError
from story_shorts.timing import run_timing, shot_timings


def line(i, shot, off, text="x"):
    return {"id": i, "shot": shot, "offset_s": off, "text": text}


def take(x, dur):
    return {"text_sha1": line_hash(x), "dur_s": dur}


def make(lines, durs):
    return {"lines": lines}, {x["id"]: take(x, d) for x, d in zip(lines, durs)}


def test_min_length_rounds_up():
    n, t = make([line("N01", "S01", 0.3)], [4.1])
    out = shot_timings(n, t)
    assert out["tail_s"] == 0.5
    assert out["shots"]["S01"]["lines"] == [{"id": "N01", "start_s": 0.3, "end_s": 4.4}]
    assert out["shots"]["S01"]["min_s"] == 5


def test_two_lines_in_one_shot():
    n, t = make([line("N01", "S01", 0.3), line("N02", "S01", 5.0)], [4.0, 3.2])
    s = shot_timings(n, t)["shots"]["S01"]
    assert [x["id"] for x in s["lines"]] == ["N01", "N02"]
    assert s["min_s"] == 9  # ceil(8.2 + 0.5)


def test_short_shot_floor_is_3():
    n, t = make([line("N01", "S01", 0.0)], [1.0])
    assert shot_timings(n, t)["shots"]["S01"]["min_s"] == 3


def test_over_15_warns(film, capsys):
    x = line("N01", "S04", 0.3, "hello")
    (film / "01_story" / "narration.json").write_text(json.dumps({"lines": [x]}), encoding="utf-8")
    vo = film / "07_edit" / "vo"
    vo.mkdir(parents=True)
    (vo / "takes.json").write_text(json.dumps({"N01": take(x, 15.9)}), encoding="utf-8")
    path = run_timing(film)
    assert path == film / "01_story" / "timing.json"
    assert json.loads(path.read_text(encoding="utf-8"))["shots"]["S04"]["min_s"] == 17
    assert "warn  S04: needs 17 s, more than 15 s: split the shot" in capsys.readouterr().out


def _long_shot(film, sid="S04", dur=19.0):
    x = line("N01", sid, 0.3, "hello")
    (film / "01_story" / "narration.json").write_text(json.dumps({"lines": [x]}), encoding="utf-8")
    vo = film / "07_edit" / "vo"
    vo.mkdir(parents=True)
    (vo / "takes.json").write_text(json.dumps({"N01": take(x, dur)}), encoding="utf-8")


def _route(film, route, model=None):
    (film / "05_prompts").mkdir(exist_ok=True)
    (film / "05_prompts" / "shots.json").write_text(json.dumps({"shots": [{"id": "S04", "route": route}]}),
                                                    encoding="utf-8")
    if model:
        (film / "story-shorts.toml").write_text(f'title = "T"\n[models]\nvideo = "{model}"\n', encoding="utf-8")


def test_a_20_s_happywan_frames_shot_is_not_warned_about(film, capsys):
    _long_shot(film)
    _route(film, "frames", "alibaba/happywan")
    run_timing(film)
    assert "split the shot" not in capsys.readouterr().out


def test_a_long_shot_not_yet_routed_on_a_happywan_film_names_the_frames_route(film, capsys):
    _long_shot(film)  # stage 4: shots.json is still the template, with no S04
    (film / "story-shorts.toml").write_text('title = "T"\n[models]\nvideo = "alibaba/happywan"\n', encoding="utf-8")
    run_timing(film)
    out = capsys.readouterr().out
    assert "warn  S04: needs 20 s, more than 15 s: split the shot" in out
    assert "frames route" in out and "45 s" in out


def test_a_shot_over_45_s_on_a_happywan_film_gets_the_plain_split(film, capsys):
    _long_shot(film, dur=46.0)
    (film / "story-shorts.toml").write_text('title = "T"\n[models]\nvideo = "alibaba/happywan"\n', encoding="utf-8")
    run_timing(film)
    out = capsys.readouterr().out
    assert "split the shot" in out and "frames route" not in out


def test_the_unrouted_warning_on_an_omni_film_is_unchanged(film, capsys):
    _long_shot(film)
    run_timing(film)
    assert "warn  S04: needs 20 s, more than 15 s: split the shot\n" in capsys.readouterr().out


def test_the_same_shot_on_an_omni_film_is_warned_about(film, capsys):
    _long_shot(film)
    _route(film, "frames")
    run_timing(film)
    assert "split the shot" in capsys.readouterr().out


def test_a_blender_shot_on_a_happywan_film_keeps_omnis_15_s(film, capsys):
    _long_shot(film)
    _route(film, "blender", "alibaba/happywan")
    run_timing(film)
    assert "needs 20 s, more than 15 s" in capsys.readouterr().out


def test_missing_recording_raises(film):
    x = line("N01", "S01", 0.3, "hello")
    (film / "01_story" / "narration.json").write_text(json.dumps({"lines": [x]}), encoding="utf-8")
    with pytest.raises(ProjectError, match="N01"):
        run_timing(film)


def test_changed_text_counts_as_missing():
    n, t = make([line("N01", "S01", 0.3, "old")], [2.0])
    n["lines"][0]["text"] = "new"
    with pytest.raises(ProjectError, match="N01"):
        shot_timings(n, t)


def test_cli_missing_exits_2(film, monkeypatch):
    monkeypatch.chdir(film)
    (film / "01_story" / "narration.json").write_text(
        json.dumps({"lines": [line("N01", "S01", 0.3, "hi")]}), encoding="utf-8")
    assert main(["timing"]) == 2
