import pytest

from story_shorts import interpolate
from story_shorts.project import ProjectError


def test_without_an_engine_nothing_is_available(tmp_path):
    assert interpolate.available(tmp_path) == (False, "needs a local ComfyUI with the FILM model")


def test_retime_refuses_with_the_reason_and_writes_nothing(tmp_path):
    out = tmp_path / "slow.mp4"
    with pytest.raises(ProjectError, match=r"cannot retime take\.mp4: it needs a local ComfyUI with the FILM model"):
        interpolate.retime(tmp_path / "take.mp4", 0, 24, 48, out, tmp_path)
    assert not out.exists()
