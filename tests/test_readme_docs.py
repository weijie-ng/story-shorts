"""Facts of the README and the film's template that would cost money or privacy if they went missing."""
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1] / "plugins" / "story-shorts"


def _flat(path: Path) -> str:
    return " ".join(path.read_text(encoding="utf-8").split())


def test_readme_says_that_a_driver_take_puts_the_video_on_a_public_address():
    leaves = _flat(PLUGIN.parents[1] / "README.md").split("## What leaves your machine", 1)[1].split(" ## ", 1)[0]
    assert "anyone with the address can fetch it" in leaves
    assert "approve <shot>:driver --face-free" in leaves


def test_the_film_is_told_not_to_delete_a_paid_jobs_claim_on_its_own():
    project = PLUGIN / "src/story_shorts/templates/project"
    for path in (PLUGIN.parents[1] / "README.md", project / "CLAUDE.md"):
        assert "delete a claim only when a command's message says to" in _flat(path), path.name
