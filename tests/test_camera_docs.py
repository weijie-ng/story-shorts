"""Facts of the camera's documents whose loss would cost money or put a picture where the user did not agree to."""
from pathlib import Path

CAMERA = Path(__file__).resolve().parents[1] / "plugins" / "story-shorts" / "skills" / "camera"


def test_camera_keeps_the_guards_of_a_paid_video_edit():
    text = " ".join((CAMERA / "SKILL.md").read_text(encoding="utf-8").split())
    assert "Before any paid video edit (a driver take or `story-shorts edit`), read [video-edit-routes.md]" in text
    assert "run only when the hand-off quotes the user's choice" in text  # the video goes on a public address
    assert "Never run the shot again because it looks failed or stopped" in text  # a second job is billed again
    assert "--recover" in text
    assert (CAMERA / "references" / "video-edit-routes.md").is_file()
