import json

import pytest

from conftest import spend_lines
from fakes import FakeVideo
from story_shorts import media
from story_shorts.cli import main
from story_shorts.edit import run_edit
from story_shorts.project import ProjectError
from story_shorts.shotfile import takes
from test_shot import build_film, happywan_film, keep

pytestmark = pytest.mark.ffmpeg  # nearly every test here makes or reads a clip


@pytest.fixture
def kept(film):
    build_film(film)
    keep(film, "S01", "T04", notes="trim 1.5s")
    return film


def _add_edits(root, edits):
    f = root / "05_prompts" / "shots.json"
    spec = json.loads(f.read_text(encoding="utf-8"))
    spec["shots"][0]["edits"] = edits
    f.write_text(json.dumps(spec), encoding="utf-8")


def test_logs_new_take_as_edit(kept):
    v = FakeVideo()
    tid = run_edit(kept, "S01", "T04", instruction="Make the sky pink.", video=v)
    assert tid == "T05"
    assert (kept / "06_generations" / "S01_T05_360p.mp4").exists()
    t = takes(kept, "S01")[-1]
    assert t.take == "T05" and t.res == "360p" and not t.kept
    assert t.notes.startswith("edit of T04, trim 1.5s: Make the sky pink. Keep everything else the same.")
    assert "api US$0.138" in t.notes
    assert t.trim == 1.5 and t.head is None  # the source's trim carries over
    line = spend_lines(kept)[-1]
    assert line["command"] == "edit" and line["usd"] == pytest.approx(0.138)


def test_head_carries_too(film):
    build_film(film)
    keep(film, "S01", "T01", notes="head 0.5s, trim 2s")
    run_edit(film, "S01", "T01", instruction="x", video=FakeVideo())
    t = takes(film, "S01")[-1]
    assert t.trim == 2.0 and t.head == 0.5


@pytest.mark.parametrize("text", ["", "   "])
def test_blank_instruction_rejected(kept, text):
    v = FakeVideo()
    with pytest.raises(ProjectError, match="empty"):
        run_edit(kept, "S01", "T04", instruction=text, video=v)
    assert v.calls == []


def test_non_string_named_edit_rejected(kept):
    _add_edits(kept, {"tag": 5, "blank": "  "})
    with pytest.raises(ProjectError, match="must be a string"):
        run_edit(kept, "S01", "T04", named="tag", video=FakeVideo())
    with pytest.raises(ProjectError, match="empty"):
        run_edit(kept, "S01", "T04", named="blank", video=FakeVideo())


def test_named_edit_from_shots_json(kept):
    _add_edits(kept, {"tag": "Write hello on the tag."})
    v = FakeVideo()
    run_edit(kept, "S01", "T04", named="tag", video=v)
    assert v.calls[0]["edit"] == "Write hello on the tag. Keep everything else the same."


def test_appends_keep_everything_else(kept):
    v = FakeVideo()
    run_edit(kept, "S01", "T04", instruction="Add rain.", video=v)
    run_edit(kept, "S01", "T04", instruction="Add fog. Keep everything else the same.", video=v)
    assert v.calls[0]["edit"] == "Add rain. Keep everything else the same."
    assert v.calls[1]["edit"] == "Add fog. Keep everything else the same."


def test_unknown_named_edit_lists_names(kept):
    _add_edits(kept, {"tag": "x", "rain": "y"})
    with pytest.raises(ProjectError, match="rain, tag"):
        run_edit(kept, "S01", "T04", named="nope", video=FakeVideo())


def test_dry_run_no_call(kept, monkeypatch, capsys):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    (kept / ".env").unlink()
    v = FakeVideo()
    assert run_edit(kept, "S01", "T04", instruction="Add rain.", dry_run=True, video=v) == ""
    assert run_edit(kept, "S01", "T04", instruction="Add rain.", dry_run=True) == ""
    out = capsys.readouterr().out
    assert "Estimate" in out and "US$0.11" in out  # 3 s at the 360p edit price, US$0.036 a second
    assert v.calls == [] and spend_lines(kept) == []
    assert len(takes(kept, "S01")) == 1


def test_missing_take_or_clip(kept):
    with pytest.raises(ProjectError, match="T09"):
        run_edit(kept, "S01", "T09", instruction="x", video=FakeVideo())
    (kept / "06_generations" / "S01_T04_360p.mp4").unlink()
    with pytest.raises(ProjectError, match="S01_T04_360p.mp4"):
        run_edit(kept, "S01", "T04", instruction="x", video=FakeVideo())


def test_unkept_source_and_720p(film):
    build_film(film)
    keep(film, "S01", "T01", res="720p")
    f = film / "05_prompts" / "S01.md"
    f.write_text(f.read_text(encoding="utf-8").replace("✓", ""), encoding="utf-8")
    run_edit(film, "S01", "T01", instruction="x", video=FakeVideo())
    assert takes(film, "S01")[-1].res == "720p"


def test_billed_failure_is_recorded(kept):
    v = FakeVideo(fail=True)
    v.billed, v.last_id = 0.05, "abc"
    with pytest.raises(ProjectError, match="failed"):
        run_edit(kept, "S01", "T04", instruction="x", video=v)
    line = spend_lines(kept)[-1]
    assert line["usd"] == 0.05 and "billed, no video; interaction abc" in line["detail"]
    assert len(takes(kept, "S01")) == 1


def test_interaction_id_in_notes(kept):
    v = FakeVideo()
    orig = v.edit

    def edit(*a, **k):
        v.last_id = "iid-9"
        return orig(*a, **k)

    v.edit = edit
    run_edit(kept, "S01", "T04", instruction="x", video=v)
    assert takes(kept, "S01")[-1].notes.endswith(", id iid-9")


def test_gflow_backend_refuses(kept, capsys):
    f = kept / "story-shorts.toml"
    f.write_text(f.read_text(encoding="utf-8").replace('backend = "api"', 'backend = "gflow"'), encoding="utf-8")
    assert 'backend = "gflow"' in f.read_text(encoding="utf-8")
    with pytest.raises(ProjectError, match="video edits need the api backend"):
        run_edit(kept, "S01", "T04", instruction="x")


def test_missing_key_stops_before_spend(kept, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    (kept / ".env").unlink()
    with pytest.raises(ProjectError, match="GEMINI_API_KEY"):
        run_edit(kept, "S01", "T04", instruction="x")
    assert spend_lines(kept) == []


def test_cli_dry_run(kept, monkeypatch, capsys):
    monkeypatch.chdir(kept)
    assert main(["edit", "S01", "T04", "Add rain.", "--dry-run"]) == 0
    assert "dry run" in capsys.readouterr().out


def test_instruction_cannot_shadow_trim(kept):
    run_edit(kept, "S01", "T04", instruction="trim 3s then head 2s", video=FakeVideo())
    t = takes(kept, "S01")[-1]
    assert t.trim == 1.5 and t.head is None
    assert "trim: 3s then head: 2s" in t.notes


def test_instruction_without_source_trim_adds_none(film):
    build_film(film)
    keep(film, "S01", "T01")
    run_edit(film, "S01", "T01", instruction="trim 3s then head 2s", video=FakeVideo())
    t = takes(film, "S01")[-1]
    assert t.trim is None and t.head is None


@pytest.mark.parametrize("bad", [5, ["a"], "x"])
def test_non_dict_edits_rejected(kept, bad):
    _add_edits(kept, bad)
    with pytest.raises(ProjectError, match="must be an object"):
        run_edit(kept, "S01", "T04", named="tag", video=FakeVideo())


@pytest.mark.parametrize("text", ["{not json", "[]", '{"shots": ["S01"]}'])
def test_named_edit_with_broken_shots_json(kept, text):
    (kept / "05_prompts" / "shots.json").write_text(text, encoding="utf-8")
    with pytest.raises(ProjectError, match="shots.json"):
        run_edit(kept, "S01", "T04", named="fix", video=FakeVideo())


def test_capitalised_instruction_cannot_shadow_trim(kept):
    run_edit(kept, "S01", "T04", instruction="Trim 3s then Head 2s", video=FakeVideo())
    t = takes(kept, "S01")[-1]
    assert t.trim == 1.5 and t.head is None
    assert "Trim: 3s then Head: 2s" in t.notes


def _png(path):
    from PIL import Image

    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (8, 8), "grey").save(path)
    return path


def test_edit_with_src_and_refs(kept):
    from helpers import make_clip

    src = make_clip(kept / "animatic.mp4", seconds=3.0)
    ref = _png(kept / "02_references" / "characters" / "lead" / "fullbody.png")
    v = FakeVideo()
    tid = run_edit(kept, "S01", "B01", instruction="Restyle.", video=v, src=src,
                   refs=["characters/lead/fullbody", str(ref)])
    c = v.calls[0]
    assert c["clip"] == src and c["res"] == "360p"
    assert c["refs"] == [ref, ref]
    t = takes(kept, "S01")[-1]
    assert t.take == tid and "edit of B01" in t.notes and "src animatic.mp4" in t.notes
    assert "refs characters/lead/fullbody, characters/lead/fullbody" in t.notes
    assert t.trim is None  # no source row, no carried cut points


def test_edit_src_res_override(kept):
    from helpers import make_clip

    src = make_clip(kept / "a.mp4", seconds=3.0)
    run_edit(kept, "S01", "B01", instruction="x", video=FakeVideo(), src=src, res="720p")
    assert takes(kept, "S01")[-1].res == "720p"


def test_edit_src_not_whole_seconds_raises(kept):
    from helpers import make_clip

    src = make_clip(kept / "a.mp4", seconds=2.5)
    v = FakeVideo()
    with pytest.raises(ProjectError, match="whole seconds"):
        run_edit(kept, "S01", "B01", instruction="x", video=v, src=src)
    assert v.calls == [] and spend_lines(kept) == []


def test_ref_name_resolves_under_references(kept):
    ref = _png(kept / "02_references" / "props" / "box" / "hero.png")
    v = FakeVideo()
    run_edit(kept, "S01", "T04", instruction="x", video=v, refs=["props/box/hero"])
    assert v.calls[0]["refs"] == [ref]


def test_ref_refusals(kept):
    _png(kept / "02_references" / "locations" / "glade" / "view.png")
    _png(kept / "02_references" / "a.png")
    for refs, msg in ((["nope"], "no reference image"), (["locations/glade/view"], "drift"),
                      (["a"] * 7, "at most 6")):
        v = FakeVideo()
        with pytest.raises(ProjectError, match=msg):
            run_edit(kept, "S01", "T04", instruction="x", video=v, refs=refs)
        assert v.calls == [] and spend_lines(kept) == []


@pytest.mark.parametrize("ref", ["style/colour-script/cold-night", "locations/attic/color-keys", "style/style-guide"])
def test_a_ref_made_for_review_is_refused_with_its_reason(kept, ref):
    _png(kept / "02_references" / f"{ref}.png")
    v = FakeVideo()
    with pytest.raises(ProjectError, match="made for the reviewer|made for people"):
        run_edit(kept, "S01", "T04", instruction="x", video=v, refs=[ref])
    assert v.calls == [] and spend_lines(kept) == []
    p = kept / "qc" / "clips" / "x.png"
    _png(p)
    with pytest.raises(ProjectError, match="QC render"):
        run_edit(kept, "S01", "T04", instruction="x", video=v, refs=[str(p)])


def test_missing_src_file(kept):
    with pytest.raises(ProjectError, match="no clip"):
        run_edit(kept, "S01", "B01", instruction="x", video=FakeVideo(), src=kept / "nope.mp4")


def test_cli_src_ref(kept, monkeypatch, capsys):
    from helpers import make_clip

    make_clip(kept / "a.mp4", seconds=3.0)
    _png(kept / "02_references" / "a.png")
    monkeypatch.chdir(kept)
    assert main(["edit", "S01", "B01", "x", "--src", "a.mp4", "--ref", "a", "--res", "720p", "--dry-run"]) == 0
    assert "ref  a" in capsys.readouterr().out


def test_edit_of_blender_take_keeps_planned_length(film):
    from helpers import make_clip
    from story_shorts import check_clip as cc
    from story_shorts.shotfile import parse_shot
    from test_shot import _blender_film, _fake_clay

    _blender_film(film)
    _fake_clay(film, real_s=4.5, padded_s=5)
    keep(film, "S04", "T01", notes="clay restyle, trim to 4.5s")
    make_clip(film / "06_generations" / "S04_T01_360p.mp4", seconds=5.0)
    tid = run_edit(film, "S04", "T01", instruction="Fix the ear.", video=FakeVideo(seconds=5.0))
    row = takes(film, "S04")[-1]
    assert row.take == tid and "trim to 4.5s" in row.notes
    assert cc.planned_length(film, parse_shot(film, "S04"), row) == (4.5, True)


def test_notes_and_spend_record_the_request_shape(kept):
    v = FakeVideo()
    v.last_id = "iid-3"
    run_edit(kept, "S01", "T04", instruction="x", video=v)
    t = takes(kept, "S01")[-1]
    assert t.notes.endswith(", api US$0.138, edit task, uploaded clip, id iid-3")
    assert t.trim == 1.5  # the shape text is not read as a cut point
    assert spend_lines(kept)[-1]["detail"] == "api, edit of T04, edit task, uploaded clip"


def test_wrong_shape_edit_is_paid_kept_in_raw_and_not_logged(kept, capsys):
    v = FakeVideo(size=(320, 180))
    with pytest.raises(ProjectError, match="320x180.*9:16.*no take was logged"):
        run_edit(kept, "S01", "T04", instruction="x", video=v)
    assert len(takes(kept, "S01")) == 1  # only the kept T04
    line = spend_lines(kept)[-1]
    assert line["command"] == "edit" and line["usd"] == pytest.approx(0.138) and "wrong shape" in line["detail"]
    assert (kept / "06_generations" / "_raw" / "S01_T05_360p.mp4").exists()
    assert not (kept / "06_generations" / "S01_T05_360p.mp4").exists()
    assert "06_generations/_raw/S01_T05_360p.mp4" in capsys.readouterr().out


def test_edit_spend_line_records_what_was_asked_and_got(kept):
    run_edit(kept, "S01", "T04", instruction="x", video=FakeVideo())
    line = spend_lines(kept)[-1]
    assert line["task"] == "edit" and line["model"] == "gemini-omni-1.2-flash" and line["res"] == "360p"
    assert line["asked"] == {"aspect": "9:16", "seconds": 3.0, "fps": 24, "audio": True} and line["got"]["size"] == "180x320"
    assert line["off"] == ["length"]  # the fake clip is 2 s, 3 s asked: recorded, not refused
    assert "frame_sentence" not in line and "prompt_words" not in line
    with pytest.raises(ProjectError):
        run_edit(kept, "S01", "T04", instruction="x", video=FakeVideo(size=(320, 180)))
    line = spend_lines(kept)[-1]
    assert "shape" in line["off"] and line["got"]["size"] == "320x180"


def test_edit_sends_no_portrait_sentence(kept):
    from story_shorts.frame_sentence import PORTRAIT

    _add_edits(kept, {"tag": "Write hello. Keep everything else the same."})
    v = FakeVideo()
    run_edit(kept, "S01", "T04", instruction="Add rain.", video=v)
    run_edit(kept, "S01", "T04", named="tag", video=v)
    for call in v.calls:
        assert call["edit"].endswith("Keep everything else the same.") and PORTRAIT not in call["edit"]


def test_edit_of_a_480p_take_runs_at_360p_with_a_note(film, capsys):
    build_film(film)
    happywan_film(film)
    keep(film, "S01", "T01", res="480p")
    v = FakeVideo()
    assert run_edit(film, "S01", "T01", instruction="Add rain.", video=v) == "T02"
    assert v.calls[0]["res"] == "360p" and (film / "06_generations" / "S01_T02_360p.mp4").exists()
    assert "note: Omni has no 480p, so the edit is made at 360p; pass --res 720p for a keeper" in capsys.readouterr().out
    assert run_edit(film, "S01", "T01", instruction="Add fog.", video=v, res="720p") == "T03"
    assert v.calls[1]["res"] == "720p"


def test_edit_of_a_360p_take_on_a_happywan_film_says_no_note(film, capsys):
    build_film(film)
    happywan_film(film)
    keep(film, "S01", "T01", res="360p")
    run_edit(film, "S01", "T01", instruction="Add rain.", video=FakeVideo())
    assert "Omni has no 480p" not in capsys.readouterr().out


def test_edit_of_a_non_whole_second_happywan_clip_says_so(film):
    from helpers import make_clip

    build_film(film)
    happywan_film(film)
    keep(film, "S01", "T01", res="480p")
    make_clip(film / "06_generations" / "S01_T01_480p.mp4", seconds=3.5)
    v = FakeVideo()
    with pytest.raises(ProjectError, match="HappyWan's clip is not a whole number of seconds; Omni edits need that"):
        run_edit(film, "S01", "T01", instruction="Add rain.", video=v)
    assert v.calls == [] and spend_lines(film) == []


class _Sent(FakeVideo):
    """Notes how long the clip it was sent is, while it is still on disk."""

    def edit(self, clip, *args, **kw):
        self.sent_s = media.clip_duration(clip)
        return super().edit(clip, *args, **kw)


@pytest.mark.parametrize("audio", [True, False])
def test_a_take_a_few_frames_short_of_whole_seconds_is_held_to_send_and_trimmed_back(film, capsys, audio):
    from helpers import make_clip

    build_film(film)
    happywan_film(film)
    keep(film, "S01", "T01", res="480p")
    make_clip(film / "06_generations" / "S01_T01_480p.mp4", seconds=117 / 24, audio=audio)
    assert run_edit(film, "S01", "T01", instruction="Add rain.", video=FakeVideo(), dry_run=True) == ""
    out = capsys.readouterr().out
    assert "holds its last frame up to 5 s, and the result is trimmed back to 4.88 s" in out
    assert "edit 360p 5.0s" in out
    v = _Sent(seconds=5.0)
    tid = run_edit(film, "S01", "T01", instruction="Add rain.", video=v)
    assert v.sent_s == pytest.approx(5.0, abs=0.05)
    assert media.clip_frames(film / "06_generations" / f"S01_{tid}_360p.mp4") == 117
    assert media.clip_frames(film / "06_generations" / "_raw" / f"S01_{tid}_360p.mp4") == 120  # the paid result
    assert [e["command"] for e in spend_lines(film)] == ["edit"]


def test_edit_of_a_happywan_take_outside_omnis_length_is_refused(film, capsys):
    from helpers import make_clip

    build_film(film)
    happywan_film(film)
    keep(film, "S01", "T01", res="720p")
    clip = film / "06_generations" / "S01_T01_720p.mp4"
    for seconds in (30.0, 2.0):
        make_clip(clip, seconds=seconds)
        for dry in (False, True):
            v = FakeVideo()
            with pytest.raises(ProjectError, match="3-15 s"):
                run_edit(film, "S01", "T01", instruction="Add rain.", video=v, dry_run=dry)
            assert v.calls == [] and spend_lines(film) == []
    make_clip(film / "a.mp4", seconds=16.0)
    with pytest.raises(ProjectError, match="3-15 s"):
        run_edit(film, "S01", "T01", instruction="Add rain.", video=FakeVideo(), src="a.mp4")
    for seconds in (3.0, 15.0):
        make_clip(clip, seconds=seconds)
        run_edit(film, "S01", "T01", instruction="Add rain.", video=FakeVideo(), dry_run=True)


def test_edit_uses_the_omni_model_on_a_happywan_film(film, monkeypatch, capsys):
    from story_shorts import edit as edit_mod

    build_film(film)
    happywan_film(film)
    keep(film, "S01", "T01", res="360p")
    seen = []
    monkeypatch.setattr(edit_mod, "video_backend_for", lambda cfg, root: (seen.append(cfg.models["video"]), FakeVideo())[1])
    run_edit(film, "S01", "T01", instruction="Add rain.")
    assert seen == ["gemini-omni-1.2-flash"]
    assert "with gemini-omni-1.2-flash:" in capsys.readouterr().out
    assert spend_lines(film)[-1]["model"] == "gemini-omni-1.2-flash"


def test_a_typed_instruction_is_read_before_the_estimate(kept, capsys):
    run_edit(kept, "S01", "T04", instruction="Remove the <IMAGE_REF_1> lamp and never show the door.", dry_run=True)
    out = capsys.readouterr().out
    assert "warn  S01: the edit instruction has a negative" in out and "reword it (" in out
    assert "warn  S01: the edit instruction has a control tag" in out
    assert out.index("warn  S01") < out.index("Estimate")


def test_a_named_instruction_is_read_too_and_a_clean_one_is_quiet(kept, capsys):
    _add_edits(kept, {"fix": "Never show the door.", "ok": "Make the lamp blue."})
    run_edit(kept, "S01", "T04", named="fix", dry_run=True)
    assert 'warn  S01: edit "fix" has a negative' in capsys.readouterr().out
    run_edit(kept, "S01", "T04", named="ok", dry_run=True)
    assert "warn" not in capsys.readouterr().out


def test_edit_reads_resolutions_lengths_and_the_image_cap_from_the_restyle_record(film, monkeypatch):
    import dataclasses

    from helpers import make_clip
    from story_shorts import model_table

    rec = dataclasses.replace(model_table.OMNI, family="Zed", min_s=5, max_s=8, max_images=1, resolutions=("540p", "1080p"),
                              test_res="540p", keeper_res="1080p", price_slug="zed_", label="Zed",
                              prices={"540p": 0.5, "1080p": 1.0}, edit_prices={"540p": 0.7, "1080p": 1.4})
    monkeypatch.setitem(model_table.VIDEO_MODELS, "acme/zed", rec)
    build_film(film)
    happywan_film(film, "acme/zed")
    keep(film, "S01", "T01", res="540p")
    make_clip(film / "06_generations" / "S01_T01_540p.mp4", seconds=4.0)
    v = FakeVideo()
    with pytest.raises(ProjectError, match="--res must be 540p or 1080p, not '360p'"):
        run_edit(film, "S01", "T01", instruction="Add rain.", video=v, res="360p")
    with pytest.raises(ProjectError, match="Zed takes at most 1 reference images; got 2"):
        run_edit(film, "S01", "T01", instruction="Add rain.", video=v, refs=["a", "b"])
    with pytest.raises(ProjectError, match="a Zed edit takes a clip of 5-8 s"):
        run_edit(film, "S01", "T01", instruction="Add rain.", video=v)
    make_clip(film / "06_generations" / "S01_T01_540p.mp4", seconds=6.0)
    run_edit(film, "S01", "T01", instruction="Add rain.", video=v, dry_run=True)
    assert v.calls == [] and spend_lines(film) == []


def test_an_edit_records_frame_rate_and_sound_and_passes_the_shots_plan(kept):
    f = kept / "05_prompts" / "shots.json"
    spec = json.loads(f.read_text(encoding="utf-8"))
    spec["shots"][0]["audio"] = {"mute": True}
    f.write_text(json.dumps(spec), encoding="utf-8")
    v = FakeVideo(fps=12, audio=False)
    run_edit(kept, "S01", "T04", instruction="x", video=v)
    line = spend_lines(kept)[-1]
    assert v.calls[0]["audio"] is False
    assert line["asked"]["fps"] == 24 and line["asked"]["audio"] is False
    assert line["got"]["fps"] == 12.0 and line["off"] == ["length", "fps"]  # the fake clip is 2 s, 3 s asked


def test_edit_retry_shape_reruns_inside_the_quoted_worst_case(kept, capsys):
    v = FakeVideo(sizes=[(320, 180), (180, 320)])
    assert run_edit(kept, "S01", "T04", instruction="x", video=v, retry_shape=1) == "T06"
    assert len(v.calls) == 2
    assert [l["retry"] for l in spend_lines(kept)[-2:]] == [0, 1]
    assert [t.take for t in takes(kept, "S01")] == ["T04", "T06"]
    assert "rerunning (retry 1 of 1)" in capsys.readouterr().out


def test_edit_retry_shape_stops_when_the_rerun_misses_too(kept):
    v = FakeVideo(size=(320, 180))
    with pytest.raises(ProjectError, match="after 1 rerun"):
        run_edit(kept, "S01", "T04", instruction="x", video=v, retry_shape=1)
    assert len(v.calls) == 2 and len(takes(kept, "S01")) == 1


def test_edit_retry_shape_dry_run_adds_the_worst_case(kept, capsys):
    run_edit(kept, "S01", "T04", instruction="x", dry_run=True, retry_shape=2)
    assert "retry of a wrong shape, only if it happens x2" in capsys.readouterr().out
