import base64
import hashlib
import json
import re
from pathlib import Path

import pytest
from PIL import Image

from conftest import spend_lines
from fakes import FakeVideo
from helpers import make_clip, make_color_clip
from story_shorts import check_clip as cc
from story_shorts import clay, media
from story_shorts import shot as shot_mod
from story_shorts.backends import video_backend_for
from story_shorts.backends.omni_api import OmniAPI
from story_shorts.check_clip import check_clip as real_check_clip  # bound before the autouse fixture stubs it
from story_shorts.cli import main
from story_shorts.init import init_project
from story_shorts.project import ProjectError, load_config
from story_shorts.prompts import build_prompts
from story_shorts.shot import next_free_take, run_shot
from story_shorts.shotfile import parse_shot, takes

def _shot(sid, **kw):
    """A Frames-route row (the route these older tests cover); Blender rows use _clay_shot."""
    base = {"id": sid, "dur": "6s", "route": "frames", "mode": "ING", "camera": "Slow push in.", "lighting": "Soft.",
            "location": "A glade.", "action": "Hero walks.", "sound": "Wind."}
    return {**base, **kw}


def _png(path, color=(200, 100, 50)):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (90, 160), color).save(path)


def build_film(root, shots=None, extra_frames=("S02_start", "S02_end", "S03_end")):
    spec = {"defaults": {"style": "STY", "voice": "No dialogue.", "text": "none"},
            "shots": shots or [
                _shot("S01", attach=["hero"]),
                _shot("S02", mode="F2V", frames=["S02_start", "S02_end"]),
                _shot("S03", mode="F2V", chain=True, frames=["-", "S03_end"]),
            ]}
    (root / "05_prompts").mkdir(parents=True, exist_ok=True)
    (root / "05_prompts" / "shots.json").write_text(json.dumps(spec), encoding="utf-8")
    _png(root / "02_references" / "hero.png")
    for name in extra_frames:
        _png(root / "04_frames" / f"{name}.png")
    build_prompts(root)
    return root


@pytest.fixture(autouse=True)
def _no_clip_check(monkeypatch):
    """Takes made in these tests are not checked (the check would call the review model)."""
    from story_shorts import check_clip as cc

    monkeypatch.setattr(cc, "check_clip", lambda *a, **k: [])


@pytest.fixture
def film_with_shots(film):
    return build_film(film)


def keep(root, sid, take="T01", res="360p", notes=""):
    """Make a kept (✓) take row and clip for a shot."""
    f = root / "05_prompts" / f"{sid}.md"
    text = f.read_text(encoding="utf-8").rstrip("\n") + f"\n| {take} | {res} | ✓ | {notes} |\n"
    f.write_text(text, encoding="utf-8")
    return make_clip(root / "06_generations" / f"{sid}_{take}_{res}.mp4", seconds=3.0)


def happywan_film(root, model="alibaba/happywan"):
    """Point the film's video model at HappyWan on OpenRouter."""
    (root / "story-shorts.toml").write_text(f'title = "Test Film"\n[models]\nvideo = "{model}"\n', encoding="utf-8")
    return root


def test_dry_run_estimate_no_calls(film_with_shots, capsys):
    fake = FakeVideo()
    assert run_shot(film_with_shots, "S01", dry_run=True, video=fake) == []
    out = capsys.readouterr().out
    assert fake.calls == []
    assert "US$0.14" in out and "Estimate" in out
    assert takes(film_with_shots, "S01") == []
    assert spend_lines(film_with_shots) == []


@pytest.mark.ffmpeg
def test_ingredients_shot_sends_attachments_and_roles(film_with_shots):
    fake = FakeVideo()
    assert run_shot(film_with_shots, "S01", video=fake) == ["T01"]
    call = fake.calls[0]
    assert call["images"] == [film_with_shots / "02_references" / "hero.png"]
    assert "references for the characters" in call["roles"]
    assert (call["res"], call["duration"]) == ("360p", 6)
    assert call["out"] == film_with_shots / "06_generations" / "S01_T01_360p.mp4"
    assert call["out"].exists()
    assert call["prompt"].startswith("SHOT & CAMERA:")


@pytest.mark.ffmpeg
def test_backend_contract_target_name_and_roles(film_with_shots):
    """What a gflow-style backend relies on: the target is {sid}_{take}_{res}.mp4 and r2v roles are ROLES_R2V."""
    from story_shorts.backends import ROLES_R2V

    fake = FakeVideo()
    run_shot(film_with_shots, "S01", video=fake)
    call = fake.calls[0]
    assert call["out"].name == "S01_T01_360p.mp4"
    assert call["roles"] is ROLES_R2V


@pytest.mark.ffmpeg
def test_frames_shot_sends_start_and_end(film_with_shots):
    fake = FakeVideo()
    run_shot(film_with_shots, "S02", video=fake)
    f = film_with_shots / "04_frames"
    assert fake.calls[0]["images"] == [f / "S02_start.png", f / "S02_end.png"]
    assert "opening frame" in fake.calls[0]["roles"] and "closing frame" in fake.calls[0]["roles"]


@pytest.mark.ffmpeg
def test_chained_shot_uses_cut_frame(film_with_shots, tmp_path):
    clip = keep(film_with_shots, "S02", notes="trim 1.50s")
    fake = FakeVideo()
    run_shot(film_with_shots, "S03", video=fake)
    first, end = fake.calls[0]["images"]
    assert first == film_with_shots / "06_generations" / "_frames" / "S03_start_from_S02_T01_at1.5s.png"
    expected = media.cut_frame(clip, 1.5, tmp_path / "expected.png")
    assert first.read_bytes() == expected.read_bytes()
    assert end == film_with_shots / "04_frames" / "S03_end.png"


@pytest.mark.ffmpeg
def test_chained_without_trim_uses_last_frame(film_with_shots, tmp_path):
    clip = keep(film_with_shots, "S02")
    fake = FakeVideo()
    run_shot(film_with_shots, "S03", video=fake)
    first = fake.calls[0]["images"][0]
    assert first.name == "S03_start_from_S02_T01.png"
    assert first.read_bytes() == media.last_frame(clip, tmp_path / "expected.png").read_bytes()


def test_chained_without_kept_take(film_with_shots):
    fake = FakeVideo()
    with pytest.raises(ProjectError, match=r"S03 is chained from S02, but no S02 take is marked kept \(✓\)"):
        run_shot(film_with_shots, "S03", video=fake)
    assert fake.calls == []


def test_chained_dry_run_without_kept_take_fails_too(film_with_shots):
    with pytest.raises(ProjectError, match="no S02 take is marked kept"):
        run_shot(film_with_shots, "S03", dry_run=True)


@pytest.mark.ffmpeg
def test_letter_suffixed_chain_ids(film):
    build_film(film, shots=[
        _shot("S10", mode="F2V", frames=["a_start"]),
        _shot("S10a", mode="F2V", chain=True),
        _shot("S17b", mode="F2V", frames=["b_start"]),
        _shot("S17c", mode="F2V", chain=True, frames=["-", "c_end"]),
    ], extra_frames=("a_start", "b_start", "c_end"))
    clip = keep(film, "S17b", notes="trim 1.00s")
    keep(film, "S10", notes="trim 0.50s")
    fake = FakeVideo()
    assert run_shot(film, "S17c", video=fake) == ["T01"]
    first, end = fake.calls[0]["images"]
    assert first.name == "S17c_start_from_S17b_T01_at1s.png" and first.exists()
    assert end.name == "c_end.png"
    assert clip.exists()
    assert run_shot(film, "S10a", video=fake) == ["T01"]
    assert fake.calls[1]["images"][0].name == "S10a_start_from_S10_T01_at0.5s.png"


def test_refuses_i2v_without_inputs(film_with_shots, monkeypatch):
    from story_shorts import shot as shot_mod
    from story_shorts.shotfile import ShotFile

    monkeypatch.setattr(shot_mod, "parse_shot", lambda root, sid: ShotFile(
        id=sid, duration=6, mode="i2v", frames=[], chain_from=None, chain_end=None, attach=[], prompt="p"))
    fake = FakeVideo()
    with pytest.raises(ProjectError, match="S03: no input frames; refusing a call that would ignore the chain"):
        run_shot(film_with_shots, "S03", video=fake)
    assert fake.calls == []


@pytest.mark.ffmpeg
def test_missing_end_frame_stops_before_any_call(film_with_shots):
    keep(film_with_shots, "S02")
    (film_with_shots / "04_frames" / "S03_end.png").unlink()
    fake = FakeVideo()
    with pytest.raises(ProjectError, match="S03_end.png"):
        run_shot(film_with_shots, "S03", video=fake)
    assert fake.calls == [] and spend_lines(film_with_shots) == []


def test_missing_start_frame_stops_before_any_call(film_with_shots):
    (film_with_shots / "04_frames" / "S02_start.png").unlink()
    fake = FakeVideo()
    with pytest.raises(ProjectError, match="S02_start.png"):
        run_shot(film_with_shots, "S02", video=fake)
    assert fake.calls == []


@pytest.mark.ffmpeg
def test_720p_keeper_row(film_with_shots):
    fake = FakeVideo()
    assert run_shot(film_with_shots, "S01", res="720p", video=fake) == ["T01"]
    assert "| T01 | 720p |" in (film_with_shots / "05_prompts" / "S01.md").read_text(encoding="utf-8")
    assert (film_with_shots / "06_generations" / "S01_T01_720p.mp4").exists()


def test_unsupported_res_rejected(film_with_shots):
    with pytest.raises(ProjectError, match="720p"):
        run_shot(film_with_shots, "S01", res="1080p", video=FakeVideo())


@pytest.mark.ffmpeg
def test_happywan_default_res_is_480p_and_names_the_take(film_with_shots):
    happywan_film(film_with_shots)
    fake = FakeVideo()
    assert run_shot(film_with_shots, "S01", video=fake) == ["T01"]
    assert fake.calls[0]["res"] == "480p"
    assert (film_with_shots / "06_generations" / "S01_T01_480p.mp4").exists()
    assert "| T01 | 480p |" in (film_with_shots / "05_prompts" / "S01.md").read_text(encoding="utf-8")


def test_happywan_dry_run_estimate(film_with_shots, capsys):
    happywan_film(film_with_shots)
    assert run_shot(film_with_shots, "S01", dry_run=True, check=False, video=FakeVideo()) == []
    assert "US$0.30" in capsys.readouterr().out  # 6 s at US$0.05


def test_happywan_allows_45_s_and_refuses_46(film):
    build_film(film, [_shot("S01", dur="45s", attach=["hero"]), _shot("S02", dur="46s", attach=["hero"])])
    happywan_film(film)
    run_shot(film, "S01", dry_run=True, video=FakeVideo())
    with pytest.raises(ProjectError, match=r"S02 is 46s, but a clip runs 2-45 s"):
        run_shot(film, "S02", dry_run=True, video=FakeVideo())


def test_omni_still_refuses_16_s(film):
    build_film(film, [_shot("S01", dur="16s", attach=["hero"])])
    with pytest.raises(ProjectError, match=r"S01 is 16s, but a clip runs 3-15 s"):
        run_shot(film, "S01", dry_run=True, video=FakeVideo())


def test_happywan_unsupported_res(film_with_shots):
    with pytest.raises(ProjectError, match="runs Omni at 360p or 720p"):
        run_shot(film_with_shots, "S01", res="480p", video=FakeVideo())
    happywan_film(film_with_shots)
    with pytest.raises(ProjectError, match="HappyWan runs at 480p or 720p here"):
        run_shot(film_with_shots, "S01", res="360p", video=FakeVideo())


def test_register_leaves_res_open_so_the_film_decides(film_with_shots, monkeypatch, capsys):
    happywan_film(film_with_shots)
    monkeypatch.chdir(film_with_shots)
    assert main(["shot", "S01", "--res", "480p", "--dry-run", "--no-check"]) == 0
    assert main(["shot", "S01", "--dry-run", "--no-check"]) == 0
    assert "480p" in capsys.readouterr().out


@pytest.mark.ffmpeg
def test_happywan_frames_shot_sends_frames_only(film, capsys):
    from story_shorts.backends import ROLES_TWO

    build_film(film, [_shot("S02", mode="F2V", frames=["S02_start", "S02_end"], attach=["hero"])])
    happywan_film(film)
    fake = FakeVideo()
    assert run_shot(film, "S02", video=fake) == ["T01"]
    call = fake.calls[0]
    assert call["images"] == [film / "04_frames" / "S02_start.png", film / "04_frames" / "S02_end.png"]
    assert call["roles"].startswith(ROLES_TWO) and "references only" not in call["roles"]
    out = capsys.readouterr().out
    assert "note: S02 sends its frames only: HappyWan takes frames or references, not both" in out
    assert "its 1 reference image(s) are left out" in out and "story-shorts prompts" in out


@pytest.mark.ffmpeg
def test_happywan_chained_shot_note_says_take_chain_out(film, capsys):
    shots = [_shot("S01", attach=["hero"]),
             _shot("S02", mode="F2V", chain=True, frames=["-", "S02_end"], attach=["hero"])]
    build_film(film, shots=shots, extra_frames=("S02_end",))
    happywan_film(film)
    keep(film, "S01")
    run_shot(film, "S02", video=FakeVideo())
    out = capsys.readouterr().out
    assert '"chain"' in out and '"ING"' in out


@pytest.mark.ffmpeg
def test_happywan_take_says_how_long_it_can_take(film, capsys):
    build_film(film, [_shot("S02", mode="F2V", frames=["S02_start", "S02_end"], dur="45s")])
    happywan_film(film)
    run_shot(film, "S02", video=FakeVideo(), check=False)
    out = capsys.readouterr().out
    assert "up to 45 minutes" in out and "background" in out and "a few minutes" not in out


@pytest.mark.ffmpeg
def test_omni_frames_shot_still_says_a_few_minutes(film, capsys):
    build_film(film, [_shot("S02", mode="F2V", frames=["S02_start", "S02_end"])])
    run_shot(film, "S02", video=FakeVideo(), check=False)
    assert "this can take a few minutes" in capsys.readouterr().out


@pytest.mark.ffmpeg
def test_happywan_frames_shot_with_no_attach_says_nothing(film, capsys):
    build_film(film, [_shot("S02", mode="F2V", frames=["S02_start", "S02_end"])])
    happywan_film(film)
    run_shot(film, "S02", video=FakeVideo())
    out = capsys.readouterr().out
    assert "frames only" not in out and "sends no reference images" not in out


def _many_refs(film, n, **kw):
    names = [f"characters/c{i:02d}/character-sheet" for i in range(n)]
    for name in names:
        _png(film / "02_references" / f"{name}.png")
    build_film(film, [_shot("S04", attach=names, **kw)], extra_frames=())
    happywan_film(film)
    return names


@pytest.mark.ffmpeg
def test_happywan_reference_shot_sends_up_to_50(film, capsys):
    from story_shorts.backends import ROLES_R2V

    names = _many_refs(film, 50)
    fake = FakeVideo()
    assert run_shot(film, "S04", video=fake) == ["T01"]
    call = fake.calls[0]
    assert call["images"] == [film / "02_references" / f"{n}.png" for n in names] and call["roles"] == ROLES_R2V
    out = capsys.readouterr().out
    assert 'S04: reference order, as in "attach" (name them in the prompt as Image 1, Image 2, ...): ' \
           "1 characters/c00/character-sheet, 2 characters/c01/character-sheet" in out


def test_happywan_refuses_51_references_and_a_set_reference(film):
    _many_refs(film, 51)
    with pytest.raises(ProjectError, match=r"S04: 51 reference images on its \*\*Attach:\*\* line, but HappyWan takes at most 50"):
        run_shot(film, "S04", video=FakeVideo(), dry_run=True)
    build_film(film, [_shot("S01", attach=["hero", "locations/glade/view"])], extra_frames=())
    _png(film / "02_references" / "locations" / "glade" / "view.png")
    with pytest.raises(ProjectError, match=r"S01.*locations/glade/view.*set reference"):
        run_shot(film, "S01", video=FakeVideo(), dry_run=True)


def test_omni_reference_shot_prints_no_reference_order(film_with_shots, capsys):
    run_shot(film_with_shots, "S01", dry_run=True, video=FakeVideo())
    assert "reference order" not in capsys.readouterr().out


@pytest.mark.ffmpeg
def test_billed_failure_without_recoverable_prints_no_recover_hint(film_with_shots, capsys):
    class Failed(FakeVideo):
        recoverable = False

        def generate(self, *a, **k):
            super().generate(*a, **k)
            self.billed, self.last_id = 0.3, "job-1"
            return None

    assert run_shot(film_with_shots, "S01", video=Failed(fail=True)) == []
    (line,) = spend_lines(film_with_shots)
    assert line["usd"] == pytest.approx(0.3) and "job-1" in line["detail"]
    assert "--recover" not in capsys.readouterr().out


@pytest.mark.ffmpeg
def test_billed_failure_uses_its_note_and_still_prints_the_recover_hint(film_with_shots, capsys):
    class Unconfirmed(FakeVideo):
        def generate(self, *a, **k):
            super().generate(*a, **k)
            self.billed, self.last_id = 0.3, "job-2"
            self.billed_note = "unconfirmed: still running when story-shorts stopped waiting"
            return None

    run_shot(film_with_shots, "S01", video=Unconfirmed(fail=True))
    (line,) = spend_lines(film_with_shots)
    assert "unconfirmed: still running" in line["detail"] and "job-2" in line["detail"]
    assert "story-shorts shot S01 --recover job-2 --res 360p" in capsys.readouterr().out


@pytest.mark.ffmpeg
def test_cost_note_goes_into_the_spend_detail(film_with_shots):
    class Estimated(FakeVideo):
        cost_note = "cost estimated: the poll gave no usage.cost"

    run_shot(film_with_shots, "S01", video=Estimated())
    (line,) = spend_lines(film_with_shots)
    assert "cost estimated: the poll gave no usage.cost" in line["detail"]


@pytest.mark.ffmpeg
def test_wrong_shape_applies_to_happywan(film_with_shots, capsys):
    happywan_film(film_with_shots)
    fake = FakeVideo(size=(640, 360))
    assert run_shot(film_with_shots, "S01", video=fake) == []
    assert (film_with_shots / "06_generations" / "_raw" / "S01_T01_480p.mp4").exists()
    (line,) = spend_lines(film_with_shots)
    assert "wrong shape" in line["detail"]


@pytest.mark.ffmpeg
def test_a_rounded_480p_size_is_not_a_wrong_shape(film):
    build_film(film)
    (film / "story-shorts.toml").write_text('title = "T"\naspect = "16:9"\n[models]\nvideo = "alibaba/happywan"\n',
                                           encoding="utf-8")
    assert run_shot(film, "S01", video=FakeVideo(size=(854, 480))) == ["T01"]


def test_gflow_override_on_a_happywan_film_raises(film_with_shots):
    happywan_film(film_with_shots)
    with pytest.raises(ProjectError, match="runs Omni only"):
        run_shot(film_with_shots, "S01", backend="gflow", dry_run=True, video=FakeVideo())


@pytest.mark.ffmpeg
def test_spend_recorded_and_row_notes(film_with_shots):
    fake = FakeVideo()
    run_shot(film_with_shots, "S01", video=fake)
    (line,) = spend_lines(film_with_shots)
    assert line["command"] == "shot" and line["item"] == "S01_T01_360p"
    assert line["usd"] == pytest.approx(0.138)
    (t,) = takes(film_with_shots, "S01")
    assert t.notes.startswith("api US$0.138")
    assert "id fake-1" in t.notes and "6s" in t.notes
    assert not t.kept and t.trim is None and t.head is None
    assert "generate, frames or references" in t.notes and "generate, frames or references" in line["detail"]


@pytest.mark.ffmpeg
def test_count_makes_one_call_per_take_with_new_ids(film_with_shots):
    fake = FakeVideo()
    assert run_shot(film_with_shots, "S01", count=3, video=fake) == ["T01", "T02", "T03"]
    assert len(fake.calls) == 3 and len(spend_lines(film_with_shots)) == 3
    assert run_shot(film_with_shots, "S01", video=fake) == ["T04"]


@pytest.mark.ffmpeg
def test_new_take_id_skips_orphan_clip_files(film_with_shots):
    make_clip(film_with_shots / "06_generations" / "S01_T01_360p.mp4", seconds=1.0)
    fake = FakeVideo()
    assert run_shot(film_with_shots, "S01", video=fake) == ["T02"]


@pytest.mark.ffmpeg
def test_failed_generation_leaves_no_row_and_no_spend(film_with_shots, capsys):
    fake = FakeVideo(fail=True)
    assert run_shot(film_with_shots, "S01", count=3, video=fake) == []
    assert len(fake.calls) == 1  # stopped at the first failure
    assert takes(film_with_shots, "S01") == [] and spend_lines(film_with_shots) == []
    assert "fake failure" in capsys.readouterr().out


@pytest.mark.ffmpeg
def test_failure_after_success_keeps_earlier_takes(film_with_shots):
    class Flaky(FakeVideo):
        def generate(self, *a, **k):
            self.fail = len(self.calls) >= 1
            return super().generate(*a, **k)

    fake = Flaky()
    assert run_shot(film_with_shots, "S01", count=3, video=fake) == ["T01"]
    assert len(fake.calls) == 2 and len(spend_lines(film_with_shots)) == 1


@pytest.mark.ffmpeg
def test_cli_exits_1_when_a_take_fails(film_with_shots, monkeypatch):
    from story_shorts import shot as shot_mod

    monkeypatch.chdir(film_with_shots)
    monkeypatch.setattr(shot_mod, "video_backend_for", lambda cfg, root: FakeVideo(fail=True))
    assert main(["shot", "S01"]) == 1
    monkeypatch.setattr(shot_mod, "video_backend_for", lambda cfg, root: FakeVideo())
    assert main(["shot", "S01", "--count", "2", "--no-check"]) == 0


@pytest.mark.ffmpeg
def test_missing_key_stops_before_work(film_with_shots, monkeypatch, capsys):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    (film_with_shots / ".env").unlink()
    monkeypatch.chdir(film_with_shots)
    assert main(["shot", "S01"]) == 2
    assert "GEMINI_API_KEY not found" in capsys.readouterr().err
    assert takes(film_with_shots, "S01") == []
    assert not (film_with_shots / "06_generations").exists() or not list((film_with_shots / "06_generations").glob("*.mp4"))
    assert spend_lines(film_with_shots) == []


@pytest.mark.ffmpeg
def test_missing_key_stops_chained_shot_before_frame_extraction(film_with_shots, monkeypatch, capsys):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    (film_with_shots / ".env").unlink()
    keep(film_with_shots, "S02", notes="trim 1.50s")
    monkeypatch.chdir(film_with_shots)
    before = (film_with_shots / "05_prompts" / "S03.md").read_text(encoding="utf-8")
    assert main(["shot", "S03"]) == 2
    assert "GEMINI_API_KEY not found" in capsys.readouterr().err
    assert not (film_with_shots / "06_generations" / "_frames").exists()
    assert (film_with_shots / "05_prompts" / "S03.md").read_text(encoding="utf-8") == before


def test_dry_run_needs_no_key(film_with_shots, monkeypatch, capsys):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    (film_with_shots / ".env").unlink()
    monkeypatch.chdir(film_with_shots)
    assert main(["shot", "S01", "--dry-run"]) == 0
    assert "Estimate" in capsys.readouterr().out


def test_dry_run_in_unicode_space_path(tmp_path, monkeypatch, capsys):
    root = tmp_path / "My Films" / "ショート"
    init_project(root, title="Test Film")
    build_film(root)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.chdir(root)
    assert main(["shot", "S01", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "S01" in out and "US$0.14" in out


def test_video_backend_for_api(film_with_shots):
    cfg = load_config(film_with_shots)
    backend = video_backend_for(cfg, film_with_shots)
    assert isinstance(backend, OmniAPI) and backend.model == "gemini-omni-1.2-flash"
    assert backend.api_key == "test-key"


def test_video_backend_for_happywan(film_with_shots):
    from story_shorts.backends.openrouter import OpenRouterVideo

    happywan_film(film_with_shots, "alibaba/happywan-prime")
    cfg = load_config(film_with_shots)
    with pytest.raises(ProjectError, match="OPENROUTER_API_KEY not found"):
        video_backend_for(cfg, film_with_shots)
    (film_with_shots / ".env").write_text("OPENROUTER_API_KEY=or-key\n", encoding="utf-8")
    backend = video_backend_for(cfg, film_with_shots)
    assert isinstance(backend, OpenRouterVideo) and backend.model == "alibaba/happywan-prime"
    assert backend.api_key == "or-key" and backend.aspect == "9:16"


def test_video_backend_for_refuses_gflow_with_happywan(film_with_shots):
    import dataclasses

    happywan_film(film_with_shots)
    cfg = dataclasses.replace(load_config(film_with_shots), backend="gflow")
    with pytest.raises(ProjectError, match="runs Omni only"):
        video_backend_for(cfg, film_with_shots)


# --- OmniAPI, with urllib.request.urlopen patched: no network ---------------------------------

class FakeResponse:
    def __init__(self, payload):
        self.payload = payload if isinstance(payload, bytes) else json.dumps(payload).encode()

    def read(self):
        return self.payload

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


PRICES = {"omni_in_per_token": 1.5e-6, "omni_out_per_token": 12e-6, "omni_think_per_token": 9e-6}
VIDEO = b"not really an mp4"


def _reply(**extra):
    return {"id": "int-123",
            "steps": [{"type": "model_output", "content": [{"type": "video", "data": base64.b64encode(VIDEO).decode()}]}],
            "usage": {"total_input_tokens": 1000, "total_output_tokens": 10000, "total_thought_tokens": 500}, **extra}


def test_omni_generate_writes_video_and_costs_from_usage(monkeypatch, tmp_path, capsys):
    sent = []

    def urlopen(req, timeout=None):
        sent.append(req)
        return FakeResponse(_reply())

    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    img = tmp_path / "a.png"
    _png(img)
    api = OmniAPI("k", "model-x", PRICES)
    cost = api.generate("PROMPT", [img], "ROLES", "720p", 6, tmp_path / "out" / "x.mp4")
    assert cost == pytest.approx(1000 * 1.5e-6 + 10000 * 12e-6 + 500 * 9e-6)
    assert (tmp_path / "out" / "x.mp4").read_bytes() == VIDEO
    assert api.last_id == "int-123" and "int-123" in capsys.readouterr().out
    (req,) = sent
    assert req.get_method() == "POST" and req.get_header("X-goog-api-key") == "k"
    body = json.loads(req.data)
    assert body["model"] == "model-x"
    assert body["response_format"] == {"type": "video", "aspect_ratio": "9:16", "resolution": "720p", "duration": "6s"}
    assert body["input"][0]["type"] == "image" and body["input"][0]["mime_type"] == "image/jpeg"
    assert body["input"][-1] == {"type": "text", "text": "ROLES\n\nPROMPT"}


def test_omni_falls_back_to_outputs_and_downloads_file_uri(monkeypatch, tmp_path):
    urls = []

    def urlopen(req, timeout=None):
        urls.append(req.full_url)
        if req.full_url.endswith("/interactions"):
            return FakeResponse({"id": "i", "outputs": [{"type": "video", "uri": "https://x/v1beta/files/abc123"}],
                                 "usage": {}})
        return FakeResponse(VIDEO)

    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    api = OmniAPI("k", "m", PRICES)
    assert api.generate("p", [], "", "360p", 4, tmp_path / "x.mp4") == 0
    assert urls[1].endswith("/files/abc123:download?alt=media")
    assert (tmp_path / "x.mp4").read_bytes() == VIDEO


def test_omni_http_error_returns_none(monkeypatch, tmp_path, capsys):
    import io
    import urllib.error

    def urlopen(req, timeout=None):
        raise urllib.error.HTTPError(req.full_url, 429, "quota", {}, io.BytesIO(b"slow down"))

    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    assert OmniAPI("k", "m", PRICES).generate("p", [], "", "360p", 4, tmp_path / "x.mp4") is None
    assert "429" in capsys.readouterr().out and not (tmp_path / "x.mp4").exists()


def test_omni_no_video_returns_none(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr("urllib.request.urlopen", lambda req, timeout=None: FakeResponse({"id": "z", "steps": []}))
    assert OmniAPI("k", "m", PRICES).generate("p", [], "", "360p", 4, tmp_path / "x.mp4") is None
    assert "no video in the reply" in capsys.readouterr().out and not (tmp_path / "x.mp4").exists()


def test_recover_writes_video_without_new_call(monkeypatch, tmp_path):
    calls = []

    def urlopen(req, timeout=None):
        calls.append((req.get_method(), req.full_url))
        return FakeResponse(_reply())

    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    out = tmp_path / "rec.mp4"
    assert OmniAPI("k", "m", PRICES).recover("int-123", out) is True
    assert out.read_bytes() == VIDEO
    assert calls == [("GET", "https://generativelanguage.googleapis.com/v1beta/interactions/int-123")]


def test_recover_reports_failure(monkeypatch, tmp_path):
    monkeypatch.setattr("urllib.request.urlopen", lambda req, timeout=None: FakeResponse({"id": "z"}))
    assert OmniAPI("k", "m", PRICES).recover("z", tmp_path / "rec.mp4") is False
    assert not (tmp_path / "rec.mp4").exists()


# --- billed but failed, and no tracebacks after a paid call ----------------------------------

USAGE = {"total_input_tokens": 1000, "total_output_tokens": 10000, "total_thought_tokens": 500}
BILLED = 1000 * 1.5e-6 + 10000 * 12e-6 + 500 * 9e-6


class PatchedOmni:
    """run_shot with a real OmniAPI whose HTTP is patched to return `payload`."""

    def __init__(self, monkeypatch, payload):
        monkeypatch.setattr("urllib.request.urlopen", lambda req, timeout=None: FakeResponse(payload))
        self.api = OmniAPI("k", "m", PRICES)


@pytest.mark.ffmpeg
def test_usage_but_no_video_records_spend_and_no_row(film_with_shots, monkeypatch, capsys):
    api = PatchedOmni(monkeypatch, {"id": "int-9", "steps": [], "usage": USAGE}).api
    assert run_shot(film_with_shots, "S01", video=api) == []
    assert takes(film_with_shots, "S01") == []
    (line,) = spend_lines(film_with_shots)
    assert line["usd"] == pytest.approx(BILLED) and line["item"] == "S01_T01_360p"
    assert line["detail"] == "billed, no video; interaction int-9, generate, frames or references"
    out = capsys.readouterr().out
    assert "int-9" in out and "story-shorts shot S01 --recover int-9 --res 360p" in out


@pytest.mark.ffmpeg
def test_corrupt_base64_gives_failure_and_spend_without_traceback(film_with_shots, monkeypatch, capsys):
    bad = {"id": "int-8", "usage": USAGE,
           "steps": [{"type": "model_output", "content": [{"type": "video", "data": "***not base64***"}]}]}
    api = PatchedOmni(monkeypatch, bad).api
    assert run_shot(film_with_shots, "S01", video=api) == []
    assert takes(film_with_shots, "S01") == []
    (line,) = spend_lines(film_with_shots)
    assert line["usd"] == pytest.approx(BILLED) and "int-8" in line["detail"]
    assert "int-8" in capsys.readouterr().out
    assert not (film_with_shots / "06_generations" / "S01_T01_360p.mp4").exists()


def test_non_json_reply_is_a_failure_not_a_traceback(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr("urllib.request.urlopen", lambda req, timeout=None: FakeResponse(b"<html>bad gateway"))
    api = OmniAPI("k", "m", PRICES)
    assert api.generate("p", [], "", "360p", 4, tmp_path / "x.mp4") is None
    assert api.billed is None
    assert "not valid JSON" in capsys.readouterr().out


def test_write_error_after_paid_call_is_a_failure(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr("urllib.request.urlopen", lambda req, timeout=None: FakeResponse(_reply()))
    blocker = tmp_path / "blocker"
    blocker.write_text("a file where a folder is needed")
    api = OmniAPI("k", "m", PRICES)
    assert api.generate("p", [], "", "360p", 4, blocker / "x.mp4") is None
    assert api.billed == pytest.approx(BILLED)
    assert "int-123" in capsys.readouterr().out


def test_recover_survives_bad_json(monkeypatch, tmp_path):
    monkeypatch.setattr("urllib.request.urlopen", lambda req, timeout=None: FakeResponse(b"nope"))
    assert OmniAPI("k", "m", PRICES).recover("z", tmp_path / "r.mp4") is False


@pytest.mark.ffmpeg
def test_shot_runs_check_after_take(film_with_shots, monkeypatch):
    from story_shorts import check_clip as cc

    calls = []
    monkeypatch.setattr(cc, "check_clip", lambda root, sid, **k: calls.append((sid, k)) or [])
    run_shot(film_with_shots, "S01", video=FakeVideo(), check=False)
    assert calls == []
    run_shot(film_with_shots, "S01", video=FakeVideo())
    assert calls == [("S01", {"take": "T02"})]


# --- shot --recover: save the video of a billed call that gave none ---------------------------

@pytest.mark.ffmpeg
def test_recover_saves_next_take_without_new_spend(film_with_shots, capsys):
    from story_shorts.shot import recover_take

    assert run_shot(film_with_shots, "S01", video=FakeVideo()) == ["T01"]
    fake = FakeVideo()
    assert recover_take(film_with_shots, "S01", "int-7", res="720p", video=fake) == "T02"
    assert fake.calls == [{"recover": "int-7", "out": film_with_shots / "06_generations" / "S01_T02_720p.mp4"}]
    assert (film_with_shots / "06_generations" / "S01_T02_720p.mp4").exists()
    t = takes(film_with_shots, "S01")[-1]
    assert (t.take, t.res, t.kept) == ("T02", "720p", False) and "recovered from int-7" in t.notes
    assert len(spend_lines(film_with_shots)) == 1  # only T01's: the recovered call's billed line already exists


def test_recover_failure_logs_nothing(film_with_shots):
    from story_shorts.shot import recover_take

    with pytest.raises(ProjectError, match="could not recover int-7"):
        recover_take(film_with_shots, "S01", "int-7", res="360p", video=FakeVideo(fail=True))
    assert takes(film_with_shots, "S01") == [] and spend_lines(film_with_shots) == []
    assert not list((film_with_shots / "06_generations").glob("S01_*.mp4"))


@pytest.mark.ffmpeg
def test_recover_cli_with_the_real_backend(film_with_shots, monkeypatch, capsys, tmp_path):
    calls = []
    video = make_clip(tmp_path / "real.mp4").read_bytes()  # a paid take is shape-checked, so it must be a real clip
    reply = _reply()
    reply["steps"][0]["content"][0]["data"] = base64.b64encode(video).decode()

    def urlopen(req, timeout=None):
        calls.append((req.get_method(), req.full_url))
        return FakeResponse(reply)

    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    monkeypatch.chdir(film_with_shots)
    assert main(["shot", "S01", "--recover", "int-123", "--res", "720p", "--no-check"]) == 0
    url = "https://generativelanguage.googleapis.com/v1beta/interactions/int-123"
    assert calls == [("GET", url), ("DELETE", url)]  # the stored request goes once the take is logged
    assert (film_with_shots / "06_generations" / "S01_T01_720p.mp4").read_bytes() == video
    (t,) = takes(film_with_shots, "S01")
    assert "recovered from int-123" in t.notes and spend_lines(film_with_shots) == []


def test_recover_cli_needs_res_and_one_take(film_with_shots, monkeypatch, capsys):
    monkeypatch.chdir(film_with_shots)
    assert main(["shot", "S01", "--recover", "int-1"]) == 2
    assert "--res" in capsys.readouterr().err
    assert main(["shot", "S01", "--recover", "int-1", "--res", "360p", "--count", "2"]) == 2
    assert main(["shot", "S01", "--recover", "int-1", "--res", "360p", "--backend", "gflow"]) == 2
    assert takes(film_with_shots, "S01") == []


def test_recover_list_reply_is_a_failure_not_a_traceback(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr("urllib.request.urlopen", lambda req, timeout=None: FakeResponse([1, 2]))
    assert OmniAPI("k", "m", PRICES).recover("z", tmp_path / "r.mp4") is False
    assert "not a JSON object" in capsys.readouterr().out and not (tmp_path / "r.mp4").exists()


@pytest.mark.ffmpeg
def test_billed_failure_without_interaction_id(film_with_shots, monkeypatch, capsys):
    api = PatchedOmni(monkeypatch, {"steps": [], "usage": USAGE}).api
    assert run_shot(film_with_shots, "S01", video=api) == []
    (line,) = spend_lines(film_with_shots)
    assert line["detail"] == "billed, no video; no interaction id, generate, frames or references"
    out = capsys.readouterr().out
    assert "None" not in out and "no interaction id" in out


def test_dry_run_estimate_includes_the_clip_check(film_with_shots, capsys):
    run_shot(film_with_shots, "S01", count=2, dry_run=True)
    out = capsys.readouterr().out
    assert "check-clip" in out and "US$0.02" in out and "Total US$0.30" in out  # 2 x 6 s x 0.023 + 2 x 0.01
    run_shot(film_with_shots, "S01", count=2, dry_run=True, check=False)
    out = capsys.readouterr().out
    assert "check-clip" not in out and "Total US$0.28" in out


def test_missing_ffmpeg_stops_before_the_paid_call(film_with_shots, monkeypatch):
    monkeypatch.setattr(media.shutil, "which", lambda name: None)
    fake = FakeVideo()
    with pytest.raises(ProjectError, match="ffmpeg not found"):
        run_shot(film_with_shots, "S01", video=fake)
    assert fake.calls == [] and spend_lines(film_with_shots) == [] and takes(film_with_shots, "S01") == []


def _refs_film(root, attach, **kw):
    shots = [_shot("S01", mode="F2V", frames=["S01_start", "S01_end"], attach=attach, **kw)]
    build_film(root, shots=shots, extra_frames=("S01_start", "S01_end"))
    for name in attach:
        _png(root / "02_references" / f"{name}.png")
    build_prompts(root)
    return root


REFS = ["characters/hero/character-sheet", "locations/glade/view", "props/key/hero", "characters/hero/pose-sheet"]


@pytest.mark.ffmpeg
def test_frames_shot_sends_character_and_prop_refs_after_frames(film):
    _refs_film(film, REFS)
    fake = FakeVideo()
    assert run_shot(film, "S01", video=fake) == ["T01"]
    call = fake.calls[0]
    f, r = film / "04_frames", film / "02_references"
    # frames first, then characters, then props; the set reference is left out
    assert call["images"] == [f / "S01_start.png", f / "S01_end.png", r / "characters/hero/character-sheet.png",
                              r / "characters/hero/pose-sheet.png", r / "props/key/hero.png"]
    assert "opening frame" in call["roles"] and "closing frame" in call["roles"]
    assert "references only" in call["roles"] and "head-to-body proportions" in call["roles"]
    assert "never show them as pictures" in call["roles"]


@pytest.mark.ffmpeg
def test_frames_shot_caps_images_at_six(film, capsys):
    attach = [f"characters/c{i}/sheet" for i in range(6)]
    _refs_film(film, attach)
    fake = FakeVideo()
    run_shot(film, "S01", video=fake, check=False)
    assert len(fake.calls[0]["images"]) == 6  # 2 frames + 4 references
    assert "left out: characters/c4/sheet.png, characters/c5/sheet.png" in capsys.readouterr().out.replace("02_references/", "")


@pytest.mark.ffmpeg
def test_frames_shot_single_frame_roles_name_the_first_image(film):
    _refs_film(film, ["characters/hero/character-sheet"])
    (film / "05_prompts" / "S01.md").write_text(
        (film / "05_prompts" / "S01.md").read_text(encoding="utf-8").replace(" · end `04_frames/S01_end.png`", ""),
        encoding="utf-8")
    fake = FakeVideo()
    run_shot(film, "S01", video=fake, check=False)
    assert fake.calls[0]["roles"].startswith("The first attached image is the opening frame")
    assert "closing frame" not in fake.calls[0]["roles"]


@pytest.mark.ffmpeg
def test_no_refs_sends_frames_only(film, capsys):
    _refs_film(film, REFS)
    fake = FakeVideo()
    run_shot(film, "S01", video=fake, check=False, refs=False)
    assert len(fake.calls[0]["images"]) == 2
    from story_shorts.backends import ROLES_TWO

    assert fake.calls[0]["roles"] == ROLES_TWO
    assert "warning" not in capsys.readouterr().out  # an explicit opt-out is not warned about


def test_no_refs_flag_on_the_command_line(film, monkeypatch):
    _refs_film(film, REFS)
    monkeypatch.chdir(film)
    sent = []
    monkeypatch.setattr("story_shorts.shot.run_shot", lambda *a, **k: sent.append(k) or ["T01"])
    assert main(["shot", "S01", "--no-refs"]) == 0
    assert sent[0]["refs"] is False


def test_frames_shot_without_refs_warns(film_with_shots, capsys):
    run_shot(film_with_shots, "S02", dry_run=True, video=FakeVideo())
    out = capsys.readouterr().out
    assert "warning: S02 sends no reference images" in out and "--no-refs" in out


def test_dry_run_lists_the_refs_in_the_inputs_line(film, capsys):
    _refs_film(film, REFS)
    capsys.readouterr()
    run_shot(film, "S01", dry_run=True, video=FakeVideo())
    out = capsys.readouterr().out
    # named by their path under 02_references/, as the take notes name them: two characters' sheets share a file name
    assert "ref characters/hero/character-sheet, ref characters/hero/pose-sheet, ref props/key/hero" in out
    (inputs,) = [line for line in out.splitlines() if "inputs:" in line]
    assert "locations/glade/view" not in inputs  # left out, with a note


@pytest.mark.ffmpeg
def test_gflow_frames_shot_sends_no_refs_and_says_so(film, capsys):
    _refs_film(film, REFS)
    fake = FakeVideo()
    run_shot(film, "S01", backend="gflow", video=fake, check=False)
    from story_shorts.backends import ROLES_TWO

    assert len(fake.calls[0]["images"]) == 2 and fake.calls[0]["roles"] == ROLES_TWO
    assert "Flow's Frames mode can't take reference images" in capsys.readouterr().out


def test_missing_ref_stops_before_any_call(film):
    _refs_film(film, REFS)
    (film / "02_references" / "props" / "key" / "hero.png").unlink()
    fake = FakeVideo()
    with pytest.raises(ProjectError, match="reference image 02_references/props/key/hero.png not found"):
        run_shot(film, "S01", video=fake)
    assert fake.calls == []


@pytest.mark.ffmpeg
def test_chained_frames_shot_sends_refs_after_the_chain_start(film):
    shots = [_shot("S01", attach=["characters/hero/character-sheet"]),
             _shot("S02", mode="F2V", chain=True, frames=["-", "S02_end"], attach=["characters/hero/character-sheet"])]
    build_film(film, shots=shots, extra_frames=("S02_end",))
    _png(film / "02_references/characters/hero/character-sheet.png")
    build_prompts(film)
    keep(film, "S01")
    fake = FakeVideo()
    run_shot(film, "S02", video=fake)
    images = fake.calls[0]["images"]
    assert [p.name for p in images[1:]] == ["S02_end.png", "character-sheet.png"]
    assert "references only" in fake.calls[0]["roles"]


@pytest.mark.ffmpeg
@pytest.mark.parametrize("edit, starts_on", [
    (None, "blue"), ({"reverse": True}, "red"), ({"drop": [[1.0, 1.5]]}, "lime"), ({"pingpong_s": 1.0}, "red"),
    ({"from": {"shot": "S00", "start_s": 0.0, "end_s": 0.5}}, "red")])
def test_a_chained_shot_starts_from_the_frame_the_cut_ends_on(film, edit, starts_on):
    shots = [_shot("S00"), _shot("S01"), _shot("S02", mode="F2V", chain=True)]
    build_film(film, shots=shots, extra_frames=())
    source = "S00" if edit and "from" in edit else "S01"
    make_color_clip(keep(film, source), ["red", "lime", "blue"], seconds=1.5)
    if edit:  # "from" comes after `prompts`, which refuses a chain to an edit-only shot
        spec = json.loads((film / "05_prompts" / "shots.json").read_text(encoding="utf-8"))
        spec["shots"][1]["edit"] = edit
        (film / "05_prompts" / "shots.json").write_text(json.dumps(spec), encoding="utf-8")
    fake = FakeVideo()
    run_shot(film, "S02", video=fake)
    with Image.open(fake.calls[0]["images"][0]) as start:
        rgb = start.convert("RGB").getpixel((start.width // 2, start.height // 2))
    assert ["red", "lime", "blue"][rgb.index(max(rgb))] == starts_on


def test_shot_file_keeps_the_attach_line_of_a_chained_shot(film):
    shots = [_shot("S01"), _shot("S02", chain=True, attach=["characters/hero/character-sheet"])]
    build_film(film, shots=shots, extra_frames=())
    assert "characters/hero/character-sheet.png" in (film / "05_prompts" / "S02.md").read_text(encoding="utf-8")


# --- the Blender route: the approved clay restyled by an Omni edit ---------------------------------

def _clay_shot(sid, **kw):
    """A shots.json row on the default route: no "route", no "mode", no frames."""
    base = {"id": sid, "dur": "5s", "camera": "Slow push in.", "lighting": "Soft.", "location": "A glade.",
            "action": "Hero hops.", "sound": "Wind."}
    return {**base, **kw}


# 2 characters, 5 props and a set: the set is never sent, characters go first, and six is the cap
CLAY_REFS = ["locations/glade/view", "props/key/hero", "characters/hero/character-sheet", "props/hat/hero",
             "characters/fox/character-sheet", "props/cup/hero", "props/lamp/hero", "props/rope/hero"]


def _blender_film(root, attach=CLAY_REFS, **kw):
    build_film(root, shots=[_clay_shot("S04", attach=list(attach), **kw)], extra_frames=())
    for name in attach:
        _png(root / "02_references" / f"{name}.png")
    return root


def _fake_clay(root, sid="S04", *, real_s=4.5, padded_s=5, approved=True, clip=True, seconds=None):
    """What `story-shorts clay` and `approve <sid>:clay` leave behind: the padded mp4 and clay.json.

    `clip=False` writes placeholder bytes instead of a video (enough for the refusals and the dry run; no ffmpeg).
    `seconds` makes the mp4 a different length from the `padded_s` that clay.json records."""
    p = clay.clay_paths(root, sid)
    if clip:
        make_clip(p.mp4, seconds=seconds or padded_s, audio=False)
    else:
        p.dir.mkdir(parents=True, exist_ok=True)
        p.mp4.write_bytes(b"clay placeholder")
    digest = hashlib.sha256(p.mp4.read_bytes()).hexdigest()
    data = {"shot": sid, "real_s": real_s, "padded_s": padded_s, "fps": 24, "frames": round(real_s * 24),
            "renderer": "workbench", "lighting": "studio", "sha256": digest}
    if approved:
        data["approved_hash"] = digest
    p.json.write_text(json.dumps(data), encoding="utf-8")
    return p


def _local_check(monkeypatch):
    """Run the real check-clip after each take, local measurements only (no review call)."""
    monkeypatch.setattr(cc, "check_clip", lambda root, sid, **k: real_check_clip(root, sid, local_only=True, **k))


def _clip_flags(root, item="S04_T01"):
    return json.loads((root / "qc" / "clips" / f"{item}.json").read_text(encoding="utf-8"))["flags"]


def test_route_defaults_to_blender(film):
    _blender_film(film, attach=["characters/hero/character-sheet"])
    text = (film / "05_prompts" / "S04.md").read_text(encoding="utf-8")
    assert text.startswith("# S04 · 5s · Clay→Video\n\n**Clay:** `03_blender/shots/S04/clay/S04_clay.mp4`\n"
                           "**Attach:** `02_references/characters/hero/character-sheet.png`\n\n## Prompt (")
    assert parse_shot(film, "S04").route == "blender"
    fake = FakeVideo()
    with pytest.raises(ProjectError, match="story-shorts clay S04"):  # the clay route, not a Frames call
        run_shot(film, "S04", video=fake)
    assert fake.calls == []


@pytest.mark.ffmpeg
def test_frames_route_unchanged(film_with_shots):
    """A row with "route": "frames" builds and runs as before: its mode's header, one generate call, no clay."""
    text = (film_with_shots / "05_prompts" / "S01.md").read_text(encoding="utf-8")
    assert text.startswith("# S01 · 6s · Ingredients→Video\n\n**Attach:** `02_references/hero.png`\n\n## Prompt (")
    assert "Clay" not in text
    assert parse_shot(film_with_shots, "S01").route == "frames"
    fake = FakeVideo()
    assert run_shot(film_with_shots, "S01", video=fake) == ["T01"]
    (call,) = fake.calls
    assert "edit" not in call and call["images"] == [film_with_shots / "02_references" / "hero.png"]
    assert not (film_with_shots / "06_generations" / "_raw").exists()


@pytest.mark.ffmpeg
def test_blender_shot_sends_clay_and_refs(film, capsys):
    _blender_film(film)
    p = _fake_clay(film)
    fake = FakeVideo(seconds=5.0)
    fake.last_id = "iid-4"  # FakeVideo.edit leaves it as set, like a real edit's interaction id
    assert run_shot(film, "S04", video=fake) == ["T01"]
    (call,) = fake.calls
    r = film / "02_references"
    assert call["clip"] == p.mp4 and call["res"] == "360p"
    assert set(call) == {"edit", "clip", "res", "out", "refs", "audio"}  # one request shape: no task, no duration
    assert call["edit"] == parse_shot(film, "S04").prompt  # the prompt file's words, nothing added
    assert call["refs"] == [r / "characters/hero/character-sheet.png", r / "characters/fox/character-sheet.png",
                            r / "props/key/hero.png", r / "props/hat/hero.png", r / "props/cup/hero.png",
                            r / "props/lamp/hero.png"]
    assert not any("locations" in ref.parts for ref in call["refs"])
    assert call["out"] == film / "06_generations" / "_raw" / "S04_T01_360p.mp4"
    out = capsys.readouterr().out
    assert "left out: 02_references/props/rope/hero.png" in out
    assert "inputs: S04_clay.mp4, ref characters/hero/character-sheet, ref characters/fox/character-sheet," in out
    (t,) = takes(film, "S04")
    assert t.res == "360p" and not t.kept
    assert ("clay restyle, refs characters/hero/character-sheet, characters/fox/character-sheet, props/key/hero, "
            "props/hat/hero, props/cup/hero, props/lamp/hero, trim to 4.5s") in t.notes
    assert t.notes.startswith("api US$0.138, gemini-omni-1.2-flash, 5s, ") and t.notes.endswith(", id iid-4")
    assert "trim to 4.5s, edit task, uploaded clip, id iid-4" in t.notes  # the shape sits before the id
    assert t.trim is None  # "trim to" is the clay's length, not a cut point for the editor
    (line,) = spend_lines(film)
    assert line["command"] == "shot" and line["item"] == "S04_T01_360p" and line["usd"] == pytest.approx(0.138)
    assert line["detail"] == "api, clay restyle 5s, edit task, uploaded clip"


def test_blender_shot_needs_approved_clay(film):
    _blender_film(film)
    fake = FakeVideo()
    with pytest.raises(ProjectError, match=r"no clay yet.*story-shorts clay S04.*approve S04:clay.*story-shorts prompts"):
        run_shot(film, "S04", video=fake)
    p = _fake_clay(film, approved=False, clip=False)
    with pytest.raises(ProjectError, match=r"not approved.*approve S04:clay"):
        run_shot(film, "S04", video=fake)
    _fake_clay(film, clip=False)
    assert run_shot(film, "S04", video=fake, dry_run=True) == []  # approved: the dry run goes through
    p.mp4.write_bytes(b"re-rendered clay")
    assert clay.clay_state(film, "S04") == "stale"
    with pytest.raises(ProjectError, match=r"changed after it was approved.*approve S04:clay"):
        run_shot(film, "S04", video=fake)
    with pytest.raises(ProjectError, match="approve S04:clay"):
        run_shot(film, "S04", video=fake, dry_run=True)  # the dry run refuses it too
    assert fake.calls == [] and spend_lines(film) == [] and takes(film, "S04") == []


def test_blender_shot_refused_on_gflow(film):
    _blender_film(film)
    fake = FakeVideo()
    msg = ('S04 is a Blender shot: restyling clay needs the api backend. Set backend = "api", '
           'or give the shot "route": "frames" in 05_prompts/shots.json, then run `story-shorts prompts`.')
    with pytest.raises(ProjectError) as e:  # said first: no clay can help on gflow
        run_shot(film, "S04", backend="gflow", video=fake)
    assert str(e.value) == msg
    _fake_clay(film, clip=False)
    for dry_run in (False, True):
        with pytest.raises(ProjectError) as e:
            run_shot(film, "S04", backend="gflow", video=fake, dry_run=dry_run)
        assert str(e.value) == msg
    toml = film / "story-shorts.toml"
    toml.write_text(toml.read_text(encoding="utf-8").replace('backend = "api"', 'backend = "gflow"'), encoding="utf-8")
    assert load_config(film).backend == "gflow"
    with pytest.raises(ProjectError) as e:
        run_shot(film, "S04", video=fake)
    assert str(e.value) == msg
    assert fake.calls == [] and spend_lines(film) == []


@pytest.mark.ffmpeg
def test_result_trimmed_to_real_s(film, monkeypatch):
    """Omni has returned double length: a 10 s result for a 5 s clay is cut back to the clay's real 4.25 s."""
    _blender_film(film)
    _fake_clay(film, real_s=4.25, padded_s=5)
    _local_check(monkeypatch)
    assert run_shot(film, "S04", video=FakeVideo(seconds=10.0)) == ["T01"]
    assert media.clip_frames(film / "06_generations" / "S04_T01_360p.mp4") == 102  # 4.25 s at 24 fps
    assert media.clip_frames(film / "06_generations" / "_raw" / "S04_T01_360p.mp4") == 240  # the paid result, kept
    # checked against the clay's 4.25 s: against the shot's 5 s it would be 0.75 s short
    assert [f for f in _clip_flags(film) if f["category"] == "length"] == []


@pytest.mark.ffmpeg
def test_short_result_flagged(film, monkeypatch):
    _blender_film(film)
    _fake_clay(film, real_s=4.5, padded_s=5)
    _local_check(monkeypatch)
    assert run_shot(film, "S04", video=FakeVideo(seconds=4.0)) == ["T01"]  # half a second short of the clay
    length = [f for f in _clip_flags(film) if f["category"] == "length"]
    assert [f["severity"] for f in length] == ["high"] and "4.5" in length[0]["text"]
    (t,) = takes(film, "S04")
    assert "trim to 4.5s" in t.notes  # paid for, so logged; the flag says what is wrong with it


def test_blender_dry_run_estimates_padded_seconds(film, capsys):
    _blender_film(film)
    _fake_clay(film, real_s=5.5, padded_s=6, clip=False)
    fake = FakeVideo()
    assert run_shot(film, "S04", res="720p", count=2, dry_run=True, video=fake) == []
    out = capsys.readouterr().out
    assert "Estimate (not a quote)" in out
    assert "S04 720p clay restyle 6s x2: US$1.32" in out  # 2 x 6 s x the edit price US$0.11, not the shot's 5 s
    assert "check-clip review x2" in out and "Total US$1.34" in out
    assert "dry run: nothing sent" in out
    assert "the clay is 5.5s" in out  # the shot list's 5 s and the clay disagree: said, and the clay wins
    assert fake.calls == [] and spend_lines(film) == [] and takes(film, "S04") == []


def test_blender_shot_without_refs_warns(film, capsys):
    _blender_film(film, attach=[])
    _fake_clay(film, clip=False)
    run_shot(film, "S04", dry_run=True, video=FakeVideo())
    out = capsys.readouterr().out
    assert "warning: S04 sends no reference images" in out and "--no-refs" in out
    _blender_film(film, attach=CLAY_REFS)
    run_shot(film, "S04", dry_run=True, video=FakeVideo(), refs=False)
    out = capsys.readouterr().out
    assert "warning" not in out and "ref " not in out


@pytest.mark.ffmpeg
def test_blender_no_refs_sends_the_clay_alone(film):
    _blender_film(film)
    _fake_clay(film)
    fake = FakeVideo(seconds=5.0)
    run_shot(film, "S04", video=fake, check=False, refs=False)
    assert fake.calls[0]["refs"] == []
    assert "clay restyle, refs none, trim to 4.5s" in takes(film, "S04")[0].notes


@pytest.mark.ffmpeg
def test_clay_that_is_not_whole_seconds_is_refused(film):
    _blender_film(film)
    _fake_clay(film, real_s=4.5, padded_s=5, seconds=4.5)  # an unpadded clay
    fake = FakeVideo()
    with pytest.raises(ProjectError, match="whole seconds"):
        run_shot(film, "S04", video=fake)
    _fake_clay(film, real_s=4.5, padded_s=5, seconds=6.0)  # clay.json no longer describes the mp4
    with pytest.raises(ProjectError, match=r"not the 5 s.*story-shorts clay S04"):
        run_shot(film, "S04", video=fake)
    assert fake.calls == [] and spend_lines(film) == [] and takes(film, "S04") == []


@pytest.mark.parametrize("real_s, padded_s", [(1.5, 2), (15.5, 16)])
def test_clay_outside_3_to_15_seconds_is_refused(film, real_s, padded_s):
    """Omni clips run 3-15 s; the clay's length comes from the animation, so it is checked before any call."""
    _blender_film(film)
    _fake_clay(film, real_s=real_s, padded_s=padded_s, clip=False)
    fake = FakeVideo()
    for dry_run in (True, False):
        with pytest.raises(ProjectError) as e:
            run_shot(film, "S04", video=fake, dry_run=dry_run)
        msg = str(e.value)
        assert msg.startswith(f"S04's clay is {real_s:g}s (sent as {padded_s}s)") and "3-15 s" in msg
        assert "in Blender" in msg and "story-shorts clay S04" in msg
    with pytest.raises(ProjectError, match="3-15 s"):
        from story_shorts.shot import recover_take

        recover_take(film, "S04", "int-1", res="360p", video=fake)
    assert fake.calls == [] and spend_lines(film) == [] and takes(film, "S04") == []


@pytest.mark.parametrize("real_s, padded_s", [(2.5, 3), (14.5, 15)])
def test_clay_of_3_or_15_seconds_passes(film, capsys, real_s, padded_s):
    _blender_film(film)
    _fake_clay(film, real_s=real_s, padded_s=padded_s, clip=False)
    assert run_shot(film, "S04", video=FakeVideo(), dry_run=True) == []
    assert f"clay restyle {padded_s}s x1" in capsys.readouterr().out


@pytest.mark.ffmpeg
def test_clay_of_3_seconds_is_sent(film):
    _blender_film(film)
    _fake_clay(film, real_s=2.5, padded_s=3)
    fake = FakeVideo(seconds=3.0)
    assert run_shot(film, "S04", video=fake, check=False) == ["T01"]
    assert fake.calls[0]["clip"] == clay.clay_paths(film, "S04").mp4


@pytest.mark.ffmpeg
def test_failed_restyle_leaves_no_row_and_no_spend(film, capsys):
    _blender_film(film)
    _fake_clay(film)
    fake = FakeVideo(fail=True)
    assert run_shot(film, "S04", count=2, video=fake) == []
    assert len(fake.calls) == 1 and takes(film, "S04") == [] and spend_lines(film) == []
    assert not (film / "06_generations" / "S04_T01_360p.mp4").exists()


def test_next_take_skips_a_paid_raw_restyle(film_with_shots):
    """A restyle paid for but never trimmed into a take is still never overwritten."""
    raw = film_with_shots / "06_generations" / "_raw" / "S01_T01_360p.mp4"
    raw.parent.mkdir(parents=True)
    raw.write_bytes(b"paid")
    assert next_free_take(film_with_shots, "S01") == "T02"


@pytest.mark.ffmpeg
def test_recovered_blender_take_is_trimmed_too(film):
    from story_shorts.shot import recover_take

    _blender_film(film)
    _fake_clay(film, real_s=4.5, padded_s=5)
    fake = FakeVideo(seconds=10.0)
    assert recover_take(film, "S04", "int-7", res="360p", video=fake, check=False) == "T01"
    assert fake.calls == [{"recover": "int-7", "out": film / "06_generations" / "_raw" / "S04_T01_360p.mp4"}]
    assert media.clip_frames(film / "06_generations" / "S04_T01_360p.mp4") == 108
    (t,) = takes(film, "S04")
    assert "recovered from int-7" in t.notes and "trim to 4.5s" in t.notes
    assert spend_lines(film) == []


# --- a Blender shot on a film whose video model is HappyWan stays on Omni ---------------------------

@pytest.mark.ffmpeg
def test_blender_shot_on_a_happywan_film_runs_on_omni(film, monkeypatch, capsys):
    _blender_film(film)
    _fake_clay(film)
    happywan_film(film)
    seen = []

    def backend(cfg, root):
        seen.append(cfg.models["video"])
        return FakeVideo(seconds=5.0)

    monkeypatch.setattr(shot_mod, "video_backend_for", backend)
    assert run_shot(film, "S04", check=False) == ["T01"]
    assert seen == ["gemini-omni-1.2-flash"]
    (t,) = takes(film, "S04")
    assert t.res == "360p" and "gemini-omni-1.2-flash" in t.notes and "alibaba" not in t.notes
    assert ("note: S04 is a Blender shot: its clay restyle runs on Omni (gemini-omni-1.2-flash), "
            "not on alibaba/happywan") in capsys.readouterr().out
    (line,) = spend_lines(film)
    assert line["usd"] == pytest.approx(0.138)
    assert line["task"] == "restyle" and line["model"] == "gemini-omni-1.2-flash"


def test_blender_shot_on_a_happywan_film_refuses_480p(film):
    _blender_film(film)
    _fake_clay(film, clip=False)
    happywan_film(film)
    fake = FakeVideo()
    with pytest.raises(ProjectError, match="S04 is a Blender shot, which runs on Omni, so its resolution is "
                                           "360p or 720p, not 480p"):
        run_shot(film, "S04", res="480p", video=fake, dry_run=True)
    assert fake.calls == []


def test_blender_dry_run_on_an_omni_film_prints_no_happywan_note(film, capsys):
    _blender_film(film)
    _fake_clay(film, clip=False)
    run_shot(film, "S04", dry_run=True, video=FakeVideo())
    assert "runs on Omni" not in capsys.readouterr().out


@pytest.mark.ffmpeg
def test_recover_of_a_blender_shot_on_a_happywan_film_at_360p(film):
    from story_shorts.shot import recover_take

    _blender_film(film)
    _fake_clay(film, real_s=4.5, padded_s=5)
    happywan_film(film)
    assert recover_take(film, "S04", "int-7", res="360p", video=FakeVideo(seconds=10.0), check=False) == "T01"
    with pytest.raises(ProjectError, match="runs Omni at 360p or 720p"):
        recover_take(film, "S04", "int-7", res="480p", video=FakeVideo(), check=False)


@pytest.mark.ffmpeg
def test_recover_of_a_frames_shot_on_a_happywan_film_uses_the_openrouter_backend(film_with_shots, monkeypatch):
    from story_shorts.shot import recover_take

    happywan_film(film_with_shots)
    fake = FakeVideo()
    monkeypatch.setattr(shot_mod, "video_backend_for", lambda cfg, root: fake)
    assert recover_take(film_with_shots, "S01", "job-9", res="480p", check=False) == "T01"
    assert fake.calls[0]["recover"] == "job-9"
    with pytest.raises(ProjectError, match="HappyWan runs at 480p or 720p"):
        recover_take(film_with_shots, "S01", "job-9", res="360p", check=False)


@pytest.mark.ffmpeg
def test_recover_of_a_blender_shot_uses_the_restyle_models_backend_on_the_api(film, monkeypatch):
    from story_shorts.shot import recover_take

    _blender_film(film)
    _fake_clay(film, real_s=4.5, padded_s=5)
    happywan_film(film)
    seen = []
    monkeypatch.setattr(shot_mod, "video_backend_for",
                        lambda cfg, root: (seen.append((cfg.models["video"], cfg.backend)), FakeVideo(seconds=10.0))[1])
    assert recover_take(film, "S04", "int-7", res="360p", check=False) == "T01"
    assert seen == [("gemini-omni-1.2-flash", "api")]  # an id comes from the model's provider, whatever the toml's backend


# --- refusals before any estimate or call -----------------------------------------------------------

def test_ingredients_shot_refuses_a_set_reference(film):
    build_film(film, shots=[_shot("S01", attach=["hero", "locations/glade/view"])], extra_frames=())
    _png(film / "02_references" / "locations" / "glade" / "view.png")
    fake = FakeVideo()
    for dry_run in (True, False):
        with pytest.raises(ProjectError, match=r"S01.*locations/glade/view.*set reference"):
            run_shot(film, "S01", video=fake, dry_run=dry_run)
    assert fake.calls == [] and spend_lines(film) == []


def test_ingredients_shot_refuses_more_than_six_images(film):
    attach = [f"characters/c{i}/sheet" for i in range(7)]
    build_film(film, shots=[_shot("S01", attach=attach)], extra_frames=())
    for name in attach:
        _png(film / "02_references" / f"{name}.png")
    fake = FakeVideo()
    for dry_run in (True, False):
        with pytest.raises(ProjectError, match=r"S01.*7 reference images.*at most 6"):
            run_shot(film, "S01", video=fake, dry_run=dry_run)
    assert fake.calls == []


@pytest.mark.parametrize("dur, frames, top", [("16s", None, 15), ("2s", None, 15), ("11s", ["S01_start", "S01_end"], 10)])
def test_frames_shot_length_outside_what_omni_makes_is_refused(film, dur, frames, top):
    kw = {"mode": "F2V", "frames": frames} if frames else {}
    build_film(film, shots=[_shot("S01", dur=dur, attach=["hero"], **kw)], extra_frames=("S01_start", "S01_end"))
    fake = FakeVideo()
    for dry_run in (True, False):
        with pytest.raises(ProjectError, match=rf"S01 is {dur}.*3-{top} s.*story-shorts prompts"):
            run_shot(film, "S01", video=fake, dry_run=dry_run)
    assert fake.calls == []


def test_frames_shot_of_10_seconds_with_two_frames_passes(film, capsys):
    build_film(film, shots=[_shot("S01", dur="10s", mode="F2V", frames=["S01_start", "S01_end"])],
               extra_frames=("S01_start", "S01_end"))
    assert run_shot(film, "S01", video=FakeVideo(), dry_run=True, refs=False) == []
    assert "dry run: nothing sent" in capsys.readouterr().out


def test_frames_shot_says_when_a_set_reference_is_left_out(film, capsys):
    _refs_film(film, REFS)
    run_shot(film, "S01", video=FakeVideo(), dry_run=True)
    out = capsys.readouterr().out
    assert "note: S01 never sends a set reference, so these are left out: 02_references/locations/glade/view.png" in out


def test_prompt_with_a_leftover_variable_is_refused(film_with_shots):
    f = film_with_shots / "05_prompts" / "S01.md"
    f.write_text(f.read_text(encoding="utf-8").replace("Hero walks.", "{MIRA} walks."), encoding="utf-8")
    fake = FakeVideo()
    for dry_run in (True, False):
        with pytest.raises(ProjectError, match=r"S01.*\{MIRA\}.*story-shorts prompts"):
            run_shot(film_with_shots, "S01", video=fake, dry_run=dry_run)
    assert fake.calls == []


# --- a paid take of the wrong shape is kept in _raw/, never logged -----------------------------------

WIDE = (320, 180)  # 16:9, from a 9:16 film


def _raw_names(root):
    raw = root / "06_generations" / "_raw"
    return sorted(p.name for p in raw.glob("*.mp4")) if raw.is_dir() else []


@pytest.mark.ffmpeg
def test_wrong_shape_restyle_is_paid_kept_and_not_logged(film, capsys):
    _blender_film(film)
    _fake_clay(film)
    fake = FakeVideo(seconds=5.0, size=WIDE)
    assert run_shot(film, "S04", count=2, video=fake) == []
    assert len(fake.calls) == 1  # the loop stopped, so the exit code is non-zero
    assert takes(film, "S04") == []
    (line,) = spend_lines(film)  # money first
    assert line["usd"] == pytest.approx(0.138)
    assert "320x180" in line["detail"] and "wrong shape" in line["detail"] and "no take logged" in line["detail"]
    assert _raw_names(film) == ["S04_T01_360p.mp4"]
    assert not (film / "06_generations" / "S04_T01_360p.mp4").exists()  # no trim
    out = capsys.readouterr().out
    assert "320x180" in out and "9:16" in out and "06_generations/_raw/S04_T01_360p.mp4" in out


@pytest.mark.ffmpeg
def test_wrong_shape_restyle_exits_non_zero(film, monkeypatch):
    _blender_film(film)
    _fake_clay(film)
    monkeypatch.chdir(film)
    monkeypatch.setattr(shot_mod, "video_backend_for", lambda cfg, root: FakeVideo(seconds=5.0, size=WIDE))
    assert main(["shot", "S04"]) == 1


@pytest.mark.ffmpeg
def test_right_shape_restyle_is_still_logged(film):
    _blender_film(film)
    _fake_clay(film)
    assert run_shot(film, "S04", video=FakeVideo(seconds=5.0), check=False) == ["T01"]


@pytest.mark.ffmpeg
def test_wrong_shape_frames_take_moves_to_raw(film_with_shots, capsys):
    fake = FakeVideo(size=WIDE)
    assert run_shot(film_with_shots, "S01", count=2, video=fake) == []
    assert len(fake.calls) == 1 and takes(film_with_shots, "S01") == []
    (line,) = spend_lines(film_with_shots)
    assert "wrong shape" in line["detail"] and line["usd"] == pytest.approx(0.138)
    assert _raw_names(film_with_shots) == ["S01_T01_360p.mp4"]
    assert not (film_with_shots / "06_generations" / "S01_T01_360p.mp4").exists()  # check-clip --all finds nothing
    assert "320x180" in capsys.readouterr().out


@pytest.mark.ffmpeg
def test_wrong_shape_recovery_keeps_the_video_and_logs_no_take(film_with_shots):
    from story_shorts.shot import recover_take

    before = len(spend_lines(film_with_shots))
    fake = FakeVideo(size=WIDE)
    with pytest.raises(ProjectError, match="320x180.*9:16"):
        recover_take(film_with_shots, "S01", "int-7", res="720p", video=fake)
    assert len(takes(film_with_shots, "S01")) == 0 and len(spend_lines(film_with_shots)) == before
    assert _raw_names(film_with_shots) == ["S01_T01_720p.mp4"]
    assert not (film_with_shots / "06_generations" / "S01_T01_720p.mp4").exists()


@pytest.mark.ffmpeg
def test_wrong_shape_blender_recovery_stays_in_raw(film):
    from story_shorts.shot import recover_take

    _blender_film(film)
    _fake_clay(film)
    with pytest.raises(ProjectError, match="320x180"):
        recover_take(film, "S04", "int-1", res="360p", video=FakeVideo(size=WIDE))
    assert takes(film, "S04") == [] and _raw_names(film) == ["S04_T01_360p.mp4"]


@pytest.mark.ffmpeg
def test_shape_text_has_no_cut_words():
    from story_shorts.shot import shape_note

    for shape in ("edit task, uploaded clip", "generate, frames or references"):
        assert not re.search(r"trim|head", shape)
    v = FakeVideo()
    v.last_shape = "edit task, uploaded clip"
    assert shape_note(v) == ", edit task, uploaded clip" and shape_note(object()) == ""


def _unreadable(monkeypatch):
    def boom(clip):
        raise ProjectError("no video stream in clip")

    monkeypatch.setattr(shot_mod.media, "clip_size", boom)


def test_unreadable_paid_take_is_refused_not_logged(film_with_shots, monkeypatch, capsys):
    _unreadable(monkeypatch)
    assert run_shot(film_with_shots, "S01", count=2, video=FakeVideo()) == []
    assert takes(film_with_shots, "S01") == []
    (line,) = spend_lines(film_with_shots)  # money first
    assert "unreadable" in line["detail"] and "no take logged" in line["detail"]
    assert "unreadable" in capsys.readouterr().out


def test_unreadable_recovery_without_ffmpeg_warns_and_logs(film_with_shots, monkeypatch, capsys):
    from story_shorts.shot import recover_take

    _unreadable(monkeypatch)
    monkeypatch.setattr(shot_mod.shutil, "which", lambda name: None)
    recover_take(film_with_shots, "S01", "int-7", res="720p", video=FakeVideo(), check=False)
    assert len(takes(film_with_shots, "S01")) == 1
    assert "could not check the shape" in capsys.readouterr().out


def test_unreadable_recovery_with_ffmpeg_is_refused(film_with_shots, monkeypatch):
    from story_shorts.shot import recover_take

    _unreadable(monkeypatch)
    monkeypatch.setattr(shot_mod.shutil, "which", lambda name: "/bin/x")
    with pytest.raises(ProjectError, match="unreadable"):
        recover_take(film_with_shots, "S01", "int-7", res="720p", video=FakeVideo())


# --- the frame approval gate (issue #8, item 6) ---

def _list_frames(root, names=("S02_start", "S02_end"), approve_names=()):
    """frames.json listing these frames (as `story-shorts frames` would), some of them approved."""
    from story_shorts.approvals import FRAMES, approve

    (root / FRAMES).write_text(json.dumps({"jobs": [
        {"id": n, "out": f"04_frames/{n}.png", "prompt": "p"} for n in names]}), encoding="utf-8")
    for n in approve_names:
        approve(root, n)


def test_a_listed_frame_that_is_not_approved_stops_the_shot(film_with_shots, monkeypatch):
    _list_frames(film_with_shots, approve_names=["S02_start"])
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)  # refused before a key is read
    (film_with_shots / ".env").unlink()
    fake = FakeVideo()
    for dry_run in (True, False):
        with pytest.raises(ProjectError) as e:
            run_shot(film_with_shots, "S02", video=fake, dry_run=dry_run)
        msg = str(e.value)
        assert "S02_end" in msg and "04_frames/S02_end.png" in msg and "not approved" in msg
        assert "S02_start" not in msg.replace("S02_start.png", "")  # the approved frame is not named
        assert "story-shorts approve <id>" in msg and "--allow-unapproved" in msg
    assert fake.calls == [] and spend_lines(film_with_shots) == []


def test_a_frame_changed_after_its_approval_stops_the_shot(film_with_shots):
    _list_frames(film_with_shots, approve_names=["S02_start", "S02_end"])
    _png(film_with_shots / "04_frames" / "S02_end.png", color=(1, 2, 3))
    fake = FakeVideo()
    with pytest.raises(ProjectError, match=r"S02_end.*changed after it was approved"):
        run_shot(film_with_shots, "S02", video=fake)
    assert fake.calls == []


@pytest.mark.ffmpeg
def test_approved_frames_go_through(film_with_shots):
    _list_frames(film_with_shots, approve_names=["S02_start", "S02_end"])
    fake = FakeVideo()
    assert run_shot(film_with_shots, "S02", video=fake) == ["T01"]


def test_frames_no_job_lists_are_not_judged(film_with_shots):
    _list_frames(film_with_shots, names=["S09_start"])  # a frames.json that lists none of this shot's frames
    fake = FakeVideo()
    assert run_shot(film_with_shots, "S02", video=fake, dry_run=True) == []


def test_allow_unapproved_warns_and_goes_on(film_with_shots, capsys):
    _list_frames(film_with_shots)
    fake = FakeVideo()
    assert run_shot(film_with_shots, "S02", video=fake, dry_run=True, allow_unapproved=True) == []
    out = capsys.readouterr().out
    assert "warning" in out and "S02_start" in out and "S02_end" in out


def test_shot_cli_has_allow_unapproved(film_with_shots, monkeypatch, capsys):
    _list_frames(film_with_shots)
    monkeypatch.chdir(film_with_shots)
    assert main(["shot", "S02", "--dry-run"]) == 2
    assert "story-shorts approve" in capsys.readouterr().err
    assert main(["shot", "S02", "--dry-run", "--allow-unapproved"]) == 0


# --- an approval remembers what it was built from (issue #2) ---

def _hero_clay_film(root):
    """A Blender shot S04 that uses hero, with its clay approved on the record of hero's character.md."""
    from cast import write_character

    write_character(root, "hero")
    _blender_film(root, attach=["characters/hero/character-sheet"], characters=["hero"])
    _fake_clay(root, approved=False, clip=False)
    clay.approve_clay(root, "S04")
    return root


def test_a_changed_rule_stops_a_blender_shot_before_any_call(film):
    from cast import edit_rule

    _hero_clay_film(film)
    fake = FakeVideo()
    assert run_shot(film, "S04", video=fake, dry_run=True) == []  # nothing changed: goes through
    edit_rule(film, "hero", "at most 45 degrees", "at most 30 degrees")
    (film / ".env").unlink()  # refused before a key is read
    for dry_run in (True, False):
        with pytest.raises(ProjectError) as e:
            run_shot(film, "S04", video=fake, dry_run=dry_run)
        msg = str(e.value)
        assert "Moving in 02_references/characters/hero/character.md changed since the approval" in msg
        assert "reviewer" in msg and "story-shorts approve S04:clay" in msg and "--allow-unapproved" in msg
    assert fake.calls == [] and spend_lines(film) == []
    clay.approve_clay(film, "S04")  # approving again records the new inputs
    assert run_shot(film, "S04", video=fake, dry_run=True) == []


def test_a_changed_blend_stops_a_blender_shot_and_says_to_render_again(film):
    _hero_clay_film(film)
    clay.clay_paths(film, "S04").blend.parent.mkdir(parents=True, exist_ok=True)
    clay.clay_paths(film, "S04").blend.write_bytes(b"saved again")
    fake = FakeVideo()
    with pytest.raises(ProjectError) as e:
        run_shot(film, "S04", video=fake, dry_run=True)
    msg = str(e.value)
    assert "render the clay again with `story-shorts clay S04`" in msg and "--allow-unapproved" in msg
    assert "reviewer" not in msg
    assert fake.calls == []


def test_a_changed_shot_script_stops_a_blender_shot_and_says_to_run_it_but_a_shared_script_does_not(film):
    _hero_clay_film(film)
    script = film / "03_blender" / "shots" / "S04" / "build_S04.py"
    shared = film / "03_blender" / "standins" / "build_standin.py"
    for f in (script, shared):
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("# v1\n", encoding="utf-8")
    clay.approve_clay(film, "S04")
    shared.write_text("# v2\n", encoding="utf-8")
    fake = FakeVideo()
    assert run_shot(film, "S04", video=fake, dry_run=True) == []  # a shared script is not an input
    script.write_text("# v2\n", encoding="utf-8")
    with pytest.raises(ProjectError) as e:
        run_shot(film, "S04", video=fake, dry_run=True)
    msg = str(e.value)
    assert ("run the shot's build script again to rebuild the shot's .blend, the way layout runs it "
            "(`story-shorts blender run <the build script> -- S04`)") in msg
    assert "then render the clay again with `story-shorts clay S04`" in msg and "build_standin" not in msg
    assert fake.calls == []


def test_allow_unapproved_lets_a_review_clay_through_with_a_warning(film, capsys):
    from cast import edit_rule

    _hero_clay_film(film)
    edit_rule(film, "hero", "at most 45 degrees", "at most 30 degrees")
    assert run_shot(film, "S04", video=FakeVideo(), dry_run=True, allow_unapproved=True) == []
    out = capsys.readouterr().out
    assert "warning" in out and "needs review" in out and "Moving in" in out


def test_a_clay_approved_without_a_record_is_not_refused(film):
    from cast import edit_rule

    _hero_clay_film(film)
    p = clay.clay_paths(film, "S04")
    data = json.loads(p.json.read_text(encoding="utf-8"))
    del data["inputs"]
    p.json.write_text(json.dumps(data), encoding="utf-8")
    edit_rule(film, "hero", "at most 45 degrees", "at most 30 degrees")
    assert run_shot(film, "S04", video=FakeVideo(), dry_run=True) == []


def test_a_changed_rule_stops_a_shot_from_a_frame_built_under_it(film_with_shots):
    from cast import edit_rule, write_character
    from story_shorts.approvals import FRAMES, approve

    write_character(film_with_shots, "hero")
    (film_with_shots / FRAMES).write_text(json.dumps({"jobs": [
        {"id": n, "out": f"04_frames/{n}.png", "prompt": "hero stands"} for n in ("S02_start", "S02_end")]}),
        encoding="utf-8")
    approve(film_with_shots, "S02_start")
    approve(film_with_shots, "S02_end")
    edit_rule(film_with_shots, "hero", "at most 45 degrees", "at most 30 degrees")
    fake = FakeVideo()
    with pytest.raises(ProjectError) as e:
        run_shot(film_with_shots, "S02", video=fake)
    msg = str(e.value)
    assert "S02_start" in msg and "S02_end" in msg and "Moving in" in msg and "reviewer" in msg
    assert fake.calls == []
    run_shot(film_with_shots, "S02", video=fake, dry_run=True, allow_unapproved=True)


def test_record_billed_failure_can_leave_out_the_recover_command(film_with_shots, capsys):
    class Billed:
        billed, last_id, last_shape = 0.108, "int-9", ""

    shot_mod.record_billed_failure(film_with_shots, "x", "S01_T01_360p", Billed())
    assert "--recover int-9" in capsys.readouterr().out
    shot_mod.record_billed_failure(film_with_shots, "x", "S01_T01_360p", Billed(), recover_hint=False)
    assert "--recover" not in capsys.readouterr().out
    assert len(spend_lines(film_with_shots)) == 2


# ---- a dropped prop image that the prompt names is a warning, not just a note (#18) ----

COMPASS_LOCKED = "A brass pocket compass about 6 cm across with a cracked glass lid and one red needle."


def _compass_film(root, action, locked=True):
    attach = [f"characters/c{i}/sheet" for i in range(4)] + ["props/compass/hero", "props/lamp/hero"]
    shots = [_shot("S01", mode="F2V", frames=["S01_start", "S01_end"], attach=attach, action=action)]
    build_film(root, shots=shots, extra_frames=("S01_start", "S01_end"))
    for name in attach:
        _png(root / "02_references" / f"{name}.png")
    for folder, text in (("compass", COMPASS_LOCKED), ("lamp", "A brass lamp with a green glass shade and a short cord.")):
        (root / "02_references/props" / folder).mkdir(parents=True, exist_ok=True)
        (root / "02_references/props" / folder / "prop.md").write_text(
            f"# Prop: {folder.title()}\n\n## Locked description\n> {text}\n", encoding="utf-8")
    build_prompts(root)


def _warnings(capsys):
    out = capsys.readouterr().out
    return out, [ln for ln in out.splitlines() if ln.startswith("warning:") and "leaves out the image" in ln]


@pytest.mark.parametrize("dry", [True, pytest.param(False, marks=pytest.mark.ffmpeg)])
def test_a_dropped_prop_the_prompt_names_gets_a_warning_and_keeps_the_note(film, capsys, dry):
    _compass_film(film, "The compass glows for 1 s.")
    # the compass has a locked description and a hero image, so a paid run that leaves it out needs the override
    run_shot(film, "S01", video=FakeVideo(), check=False, dry_run=dry, allow_missing_refs=True)
    out, (line,) = _warnings(capsys)
    assert "S01" in line and "props/compass" in line and "does not describe" in line and "attach" in line
    assert "left out: props/compass/hero.png, props/lamp/hero.png" in out.replace("02_references/", "")
    assert "lamp" not in line  # a dropped prop that is not named gets only the note


def test_the_warning_is_softer_when_the_description_is_in_the_prompt(film, capsys):
    _compass_film(film, f"The compass glows. {COMPASS_LOCKED}")
    run_shot(film, "S01", video=FakeVideo(), check=False, dry_run=True)
    _, (line,) = _warnings(capsys)
    assert "props/compass" in line and "only its words reach Omni" in line and "does not describe" not in line


def test_no_warning_when_the_named_prop_is_sent(film, capsys):
    _compass_film(film, "Hero walks.")
    run_shot(film, "S01", video=FakeVideo(), check=False, dry_run=True)
    assert _warnings(capsys)[1] == []


def test_a_prop_word_in_the_camera_line_is_not_a_named_prop(film, capsys):
    _compass_film(film, "The lamp glows for 1 s.")
    from story_shorts.prompts import build_prompts

    spec_path = film / "05_prompts" / "shots.json"
    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    spec["shots"][0]["camera"] = "Slow push-in on the compass"
    spec_path.write_text(json.dumps(spec), encoding="utf-8")
    build_prompts(film)
    run_shot(film, "S01", video=FakeVideo(), check=False, dry_run=True)
    _, lines = _warnings(capsys)
    assert not any("props/compass" in ln for ln in lines)  # the action names the lamp only
    assert any("props/lamp" in ln for ln in lines)


# --- the spend line records the shape an edit call returned (#40) -------------------------------------

@pytest.mark.ffmpeg
def test_restyle_spend_line_records_what_was_asked_and_got(film):
    _blender_film(film)
    _fake_clay(film)
    run_shot(film, "S04", video=FakeVideo(seconds=5.0))
    (line,) = spend_lines(film)
    assert line["task"] == "restyle" and line["model"] == "gemini-omni-1.2-flash" and line["res"] == "360p"
    assert line["asked"] == {"aspect": "9:16", "seconds": 5, "fps": 24, "audio": True} and line["got"]["size"] == "180x320"
    assert line["off"] == []
    assert isinstance(line["prompt_words"], int) and line["prompt_words"] > 0
    assert line["detail"] == "api, clay restyle 5s, edit task, uploaded clip"


@pytest.mark.ffmpeg
def test_wrong_shape_restyle_spend_line_records_got_and_off(film):
    _blender_film(film)
    _fake_clay(film)
    run_shot(film, "S04", video=FakeVideo(seconds=5.0, size=WIDE))
    (line,) = spend_lines(film)
    assert line["got"]["size"] == "320x180" and line["off"] == ["shape"] and line["task"] == "restyle"


@pytest.mark.ffmpeg
def test_unreadable_restyle_is_logged_apart_from_a_wrong_shape(film, monkeypatch):
    from story_shorts import conformance

    _blender_film(film)
    _fake_clay(film)
    monkeypatch.setattr(conformance.media, "clip_size",
                        lambda clip: (_ for _ in ()).throw(conformance.ProjectError("no stream")))
    run_shot(film, "S04", video=FakeVideo(seconds=5.0))
    (line,) = spend_lines(film)
    assert line["off"] == ["unreadable"] and line["got"] == {}


@pytest.mark.ffmpeg
def test_frames_take_spend_line_records_the_length_off_the_ask(film_with_shots):
    run_shot(film_with_shots, "S01", video=FakeVideo(seconds=2.0), check=False)
    line = spend_lines(film_with_shots)[-1]
    assert line["task"] == "frames" and line["asked"]["aspect"] == "9:16" and line["got"]["size"] == "180x320"
    assert line["asked"]["seconds"] == 6 and line["off"] == ["length"]  # 6 s asked, 2 s came back: recorded only


@pytest.mark.ffmpeg
def test_frame_sentence_flag_follows_the_prompt(film, capsys):
    from story_shorts.frame_sentence import PORTRAIT

    _blender_film(film)
    _fake_clay(film)
    run_shot(film, "S04", video=FakeVideo(seconds=5.0))
    assert spend_lines(film)[-1]["frame_sentence"] is True
    assert "no portrait-frame sentence" not in capsys.readouterr().out
    f = film / "05_prompts" / "S04.md"
    f.write_text(f.read_text(encoding="utf-8").replace(" " + PORTRAIT, ""), encoding="utf-8")
    note = ("note: S04's prompt has no portrait-frame sentence; run story-shorts prompts --only S04 to add it "
            "(a 9:16 restyle has come back 640x360)")
    run_shot(film, "S04", video=FakeVideo(seconds=5.0), dry_run=True)
    assert note in capsys.readouterr().out
    run_shot(film, "S04", video=FakeVideo(seconds=5.0))
    assert note in capsys.readouterr().out
    assert spend_lines(film)[-1]["frame_sentence"] is False


# --- a second model with the restyle role: its record drives the Blender route ---------------------

def _zed(monkeypatch):
    import dataclasses

    from story_shorts import model_table

    rec = dataclasses.replace(model_table.OMNI, family="Zed", min_s=5, max_s=8, max_images=2, resolutions=("540p", "1080p"),
                              test_res="540p", keeper_res="1080p", price_slug="zed_", label="Zed",
                              prices={"540p": 0.5, "1080p": 1.0}, edit_prices={"540p": 0.7, "1080p": 1.4})
    monkeypatch.setitem(model_table.VIDEO_MODELS, "acme/zed", rec)


def test_blender_shot_reads_resolution_length_and_price_from_the_restyle_record(film, monkeypatch, capsys):
    _zed(monkeypatch)
    _blender_film(film)
    _fake_clay(film, clip=False)  # a 5 s clay
    happywan_film(film, "acme/zed")
    fake = FakeVideo()
    with pytest.raises(ProjectError, match="runs on Zed, so its resolution is 540p or 1080p, not 360p"):
        run_shot(film, "S04", res="360p", video=fake, dry_run=True)
    run_shot(film, "S04", dry_run=True, video=fake)  # the default is the record's cheap resolution
    out = capsys.readouterr().out
    assert "540p" in out and "US$3.50" in out and "runs on" not in out  # 5 s x US$0.70
    assert fake.calls == []


def test_blender_clay_length_is_checked_against_the_restyle_record(film, monkeypatch):
    _zed(monkeypatch)
    _blender_film(film)
    _fake_clay(film, real_s=3.5, padded_s=4, clip=False)
    happywan_film(film, "acme/zed")
    with pytest.raises(ProjectError, match="but clips run 5-8 s: lengthen"):
        run_shot(film, "S04", dry_run=True, video=FakeVideo())


def test_the_note_on_a_film_whose_model_cannot_restyle_names_the_family_from_the_record(film, monkeypatch, capsys):
    _zed(monkeypatch)
    monkeypatch.setattr("story_shorts.model_table.first_with_role", lambda role: "acme/zed")
    _blender_film(film)
    _fake_clay(film, clip=False)
    happywan_film(film)
    run_shot(film, "S04", dry_run=True, video=FakeVideo())
    assert "its clay restyle runs on Zed (acme/zed), not on alibaba/happywan" in capsys.readouterr().out


def test_a_frames_shot_names_its_models_family_in_its_warnings(film_with_shots, monkeypatch, capsys):
    _zed(monkeypatch)
    happywan_film(film_with_shots, "acme/zed")
    with open(film_with_shots / "story-shorts.toml", "a", encoding="utf-8") as f:
        f.write("[prices]\nvideo_zed_540p_per_s = 0.5\n")
    run_shot(film_with_shots, "S02", dry_run=True, video=FakeVideo())
    out = capsys.readouterr().out
    assert "warning: S02 sends no reference images, so Zed sees only the frame(s)" in out and "Omni" not in out


def _mute(root, sid):
    f = root / "05_prompts" / "shots.json"
    spec = json.loads(f.read_text(encoding="utf-8"))
    next(r for r in spec["shots"] if r["id"] == sid)["audio"] = {"mute": True}
    f.write_text(json.dumps(spec), encoding="utf-8")


@pytest.mark.ffmpeg
def test_a_frames_take_records_frame_rate_and_sound_from_the_shots_plan(film_with_shots):
    fake = FakeVideo(seconds=6.0)
    run_shot(film_with_shots, "S01", video=fake)
    (line,) = spend_lines(film_with_shots)
    assert fake.calls[0]["audio"] is True
    assert line["asked"]["fps"] == 24 and line["asked"]["audio"] is True
    assert line["got"]["fps"] == 24.0 and line["got"]["audio"] is True and line["off"] == []


@pytest.mark.ffmpeg
def test_a_muted_shot_asks_for_no_sound_and_a_track_that_comes_back_is_off_only_where_the_request_sets_it(film_with_shots):
    _mute(film_with_shots, "S01")
    fake = FakeVideo(seconds=6.0)
    run_shot(film_with_shots, "S01", video=fake)
    (line,) = spend_lines(film_with_shots)
    assert fake.calls[0]["audio"] is False and line["asked"]["audio"] is False
    assert line["off"] == []  # an Omni frames take cannot set sound: a surprise track is harmless (the cut mutes it)
    happywan_film(film_with_shots)
    run_shot(film_with_shots, "S01", video=FakeVideo(seconds=6.0), res="480p")
    assert spend_lines(film_with_shots)[-1]["off"] == ["audio"]  # HappyWan sets it: the track is a miss


@pytest.mark.ffmpeg
def test_a_wanted_track_that_does_not_come_back_and_a_wrong_rate_are_recorded_not_refused(film_with_shots):
    run_shot(film_with_shots, "S01", video=FakeVideo(seconds=6.0, fps=12, audio=False))
    (line,) = spend_lines(film_with_shots)
    assert line["off"] == ["fps", "audio"] and "wrong shape" not in line["detail"]
    assert len(takes(film_with_shots, "S01")) == 1  # the take is kept in the film, only recorded


@pytest.mark.ffmpeg
def test_a_clay_restyle_records_frame_rate_and_sound(film):
    _blender_film(film)
    _fake_clay(film)
    fake = FakeVideo(seconds=5.0)
    run_shot(film, "S04", video=fake)
    (line,) = spend_lines(film)
    assert fake.calls[0]["audio"] is True
    assert line["task"] == "restyle" and line["asked"]["fps"] == 24 and line["got"]["audio"] is True


# --- --retry-shape: a rerun of a wrong-shape restyle, inside the quoted budget ---------------------------

TALL = (180, 320)


def _restyle_film(film):
    _blender_film(film)
    _fake_clay(film)
    return film


@pytest.mark.ffmpeg
def test_retry_shape_reruns_a_wrong_shape_and_logs_both_calls(film, capsys):
    _restyle_film(film)
    fake = FakeVideo(seconds=5.0, sizes=[WIDE, TALL])
    assert run_shot(film, "S04", video=fake, retry_shape=1, check=False) == ["T02"]
    assert len(fake.calls) == 2
    first, second = spend_lines(film)
    assert "wrong shape" in first["detail"] and first["retry"] == 0 and second["retry"] == 1
    assert _raw_names(film) == ["S04_T01_360p.mp4", "S04_T02_360p.mp4"]
    assert [t.take for t in takes(film, "S04")] == ["T02"]  # one row, for the call that came back right
    assert "wrong shape, rerunning (retry 1 of 1)" in capsys.readouterr().out


@pytest.mark.ffmpeg
def test_retry_shape_stops_after_the_last_rerun_misses(film, capsys, monkeypatch):
    _restyle_film(film)
    monkeypatch.chdir(film)
    fake = FakeVideo(seconds=5.0, size=WIDE)
    monkeypatch.setattr(shot_mod, "video_backend_for", lambda cfg, root: fake)
    assert main(["shot", "S04", "--retry-shape", "1", "--no-check"]) == 1
    assert len(fake.calls) == 2 and len(spend_lines(film)) == 2 and takes(film, "S04") == []
    assert "1 rerun(s) used" in capsys.readouterr().out


@pytest.mark.ffmpeg
def test_without_retry_shape_the_first_wrong_shape_stops(film):
    _restyle_film(film)
    fake = FakeVideo(seconds=5.0, sizes=[WIDE, TALL])
    assert run_shot(film, "S04", video=fake, check=False) == []
    assert len(fake.calls) == 1


@pytest.mark.ffmpeg
def test_retry_shape_does_not_rerun_a_missing_video(film):
    _restyle_film(film)
    fake = FakeVideo(seconds=5.0, fail=True)
    assert run_shot(film, "S04", video=fake, retry_shape=2, check=False) == []
    assert len(fake.calls) == 1


@pytest.mark.ffmpeg
def test_retry_shape_counts_takes_made_and_retries_each_slot(film):
    _restyle_film(film)
    fake = FakeVideo(seconds=5.0, sizes=[WIDE, TALL, TALL])
    assert run_shot(film, "S04", count=2, video=fake, retry_shape=1, check=False) == ["T02", "T03"]
    assert len(fake.calls) == 3


def test_retry_shape_is_refused_where_the_request_sets_the_shape(film_with_shots):
    fake = FakeVideo()
    with pytest.raises(ProjectError, match="--retry-shape.*do not retry.*doctor --live"):
        run_shot(film_with_shots, "S01", video=fake, retry_shape=1)
    with pytest.raises(ProjectError, match="--retry-shape is 0 to 2"):
        run_shot(film_with_shots, "S01", video=fake, retry_shape=3)
    assert fake.calls == []


def test_retry_shape_is_refused_for_a_group_and_a_recovery(film_with_shots, monkeypatch, capsys):
    monkeypatch.chdir(film_with_shots)
    assert main(["shot", "G01", "--retry-shape", "1"]) == 2
    assert "--retry-shape" in capsys.readouterr().err
    assert main(["shot", "S01", "--retry-shape", "1", "--recover", "abc", "--res", "360p"]) == 2
    assert "--retry-shape does not go with --recover" in capsys.readouterr().err


def test_retry_shape_dry_run_quotes_the_worst_case_and_sends_nothing(film, capsys):
    _blender_film(film)
    _fake_clay(film, clip=False)
    fake = FakeVideo()
    run_shot(film, "S04", count=2, dry_run=True, retry_shape=1, video=fake, check=False)
    out = capsys.readouterr().out
    assert "retry of a wrong shape, only if it happens x2" in out
    base = re.search(r"clay restyle 5s x2: US\$([\d.]+)", out)
    total = re.search(r"Total US\$([\d.]+)", out)
    assert float(total.group(1)) == pytest.approx(2 * float(base.group(1)), abs=0.011)
    assert fake.calls == []


def test_the_dry_run_total_with_reruns_is_the_shared_estimates_total(film, capsys):
    """One estimate path: the retry line is part of retake_estimate, so the dry run and the Known flaws block's
    estimate cannot disagree."""
    from story_shorts.project import load_config
    from story_shorts.shot import parse_shot, retake_estimate

    _blender_film(film)
    _fake_clay(film, clip=False)
    run_shot(film, "S04", count=2, dry_run=True, retry_shape=1, video=FakeVideo(), check=False)
    total = float(re.search(r"Total US\$([\d.]+)", capsys.readouterr().out).group(1))
    got = retake_estimate(film, load_config(film), parse_shot(film, "S04"), "360p", 2, False, retry_shape=1)
    assert total == pytest.approx(got.total, abs=0.011)
    assert any("retry of a wrong shape" in label for label, _ in got.lines)


@pytest.mark.ffmpeg
def test_retry_shape_refuses_before_any_call_when_the_worst_case_passes_the_cap(film):
    from test_budget import set_cap

    _restyle_film(film)
    set_cap(film, 0.25)  # one 5 s restyle is US$0.18, two are US$0.36
    fake = FakeVideo(seconds=5.0)
    with pytest.raises(ProjectError, match="worst case.*Nothing was paid"):
        run_shot(film, "S04", video=fake, retry_shape=1, check=False)
    assert fake.calls == [] and spend_lines(film) == []
    assert run_shot(film, "S04", video=fake, check=False) == ["T01"]  # without the rerun it fits


def test_retry_shape_never_reruns_an_unreadable_video(capsys):
    calls = []

    def call(n):
        calls.append(n)
        return shot_mod.Attempt("T01", 0.4, "unreadable")

    attempt, reruns = shot_mod.retry_shape_loop(2, "S04", call)
    assert calls == [0] and reruns == 0 and attempt.size == "unreadable"
    assert "rerunning" not in capsys.readouterr().out
