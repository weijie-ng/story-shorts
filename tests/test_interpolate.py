import numpy as np
import pytest

from fakes_comfy import FILM, FakeComfy, use
from story_shorts import interpolate, media
from story_shorts.project import ProjectError

SMPTE = {"matrix": "smpte170m", "range": "tv", "primaries": "bt709", "transfer": "bt709"}


def test_without_an_engine_nothing_is_available(tmp_path):
    assert interpolate.available(tmp_path) == (False, "needs a local ComfyUI with the FILM model")


def test_retime_refuses_with_the_reason_and_writes_nothing(tmp_path):
    out = tmp_path / "slow.mp4"
    with pytest.raises(ProjectError, match=r"cannot retime take\.mp4: it needs a local ComfyUI with the FILM model"):
        interpolate.retime(tmp_path / "take.mp4", 0, 24, 48, out, tmp_path)
    assert not out.exists()


def test_available_says_what_is_missing(film):
    use(film, "http://127.0.0.1:1")
    assert interpolate.available(film) == (
        False, "needs a local ComfyUI with the FILM model (no ComfyUI answers at http://127.0.0.1:1)")
    with FakeComfy(lacks={FILM}) as fake:
        toml = film / "story-shorts.toml"
        toml.write_text(f'title = "T"\n[local]\ncomfy_url = "{fake.url}"\n', encoding="utf-8")
        ok, why = interpolate.available(film)
        assert not ok and f"lacks model frame_interpolation/{FILM}" in why
    with FakeComfy() as fake:
        toml.write_text(f'title = "T"\n[local]\ncomfy_url = "{fake.url}"\n', encoding="utf-8")
        assert interpolate.available(film) == (True, "")


def _clip(path, n=40, size=(160, 96), tags=SMPTE):
    """A slowly brightening gradient that slides, in `tags`' matrix."""
    w, h = size

    def frames():
        for i in range(n):
            x = (np.arange(w) + 3 * i) % w
            row = np.stack([60 + x * 0.5, 80 + i * 2 + x * 0.3, 200 - x * 0.6], axis=1)
            yield np.broadcast_to(row.astype(np.uint8), (h, w, 3))

    return media.write_frames(frames(), path, size, 24, tags, options=["-crf", "8"])


def _means(clip):
    return np.array([f.reshape(-1, 3).mean(axis=0) for f in media.read_frames(clip)])


@pytest.fixture
def engine(film):
    with FakeComfy() as fake:
        use(film, fake.url)
        yield fake


@pytest.mark.ffmpeg
def test_retime_stretches_the_frames_and_keeps_the_ends_colour_and_tags(engine, film, tmp_path):
    clip = _clip(tmp_path / "take.mp4")
    before = clip.read_bytes()
    out = interpolate.retime(clip, 4, 30, 45, tmp_path / "slow.mp4", film)
    assert out == tmp_path / "slow.mp4" and clip.read_bytes() == before
    assert media.clip_frames(out) == 45 and media.clip_fps(out) == 24
    assert media.colour_tags(out) == SMPTE and not media.has_audio(out)
    made, source = list(media.read_frames(out)), list(media.read_frames(clip))
    for j, i in ((0, 4), (44, 33)):  # the first and last source frames are the output's
        assert np.abs(made[j].astype(int) - source[i]).mean() < 1.5
    # each output frame has the colour of its place between the source frames
    where = 4 + np.arange(45) * 29 / 44
    source_means = _means(clip)
    expected = np.stack([np.interp(where, np.arange(40), source_means[:, c]) for c in range(3)], axis=1)
    assert np.abs(_means(out) - expected).max() < 0.7
    assert abs((_means(out) - expected).mean()) < 0.25  # no darkening from ComfyUI's cut-off pictures
    assert not list(tmp_path.glob("*.part*"))


@pytest.mark.ffmpeg
def test_a_long_piece_goes_to_comfyui_in_parts_at_a_high_multiple(engine, film, tmp_path, capsys):
    clip = _clip(tmp_path / "take.mp4")
    interpolate.retime(clip, 0, 40, 60, tmp_path / "slow.mp4", film)
    out = capsys.readouterr().out  # once, not once a part
    assert out.count(f"sends 40 of its frames to ComfyUI at {engine.url}") == 1
    assert len(engine.graphs) == 3  # 39 frame pairs, 16 to a call
    assert {g["4"]["inputs"]["multiplier"] for g in engine.graphs} == {8}
    assert all(n["_meta"]["title"] for g in engine.graphs for n in g.values())


@pytest.mark.ffmpeg
def test_a_wrong_colour_from_comfyui_writes_nothing(film, tmp_path):
    clip = _clip(tmp_path / "take.mp4")
    with FakeComfy(tint=-6) as fake:
        use(film, fake.url)
        with pytest.raises(ProjectError, match="levels off the clip's colour"):
            interpolate.retime(clip, 0, 24, 48, tmp_path / "slow.mp4", film)
    assert not list(tmp_path.glob("slow*"))


@pytest.mark.ffmpeg
def test_retime_refuses_frames_the_clip_does_not_have(engine, film, tmp_path):
    clip = _clip(tmp_path / "take.mp4", n=10)
    with pytest.raises(ProjectError, match="are not in its 10"):
        interpolate.retime(clip, 5, 6, 12, tmp_path / "slow.mp4", film)
