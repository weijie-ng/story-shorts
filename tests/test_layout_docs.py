"""Facts in the layout skill's driver reference that cost a leak or a wasted paid take if they go missing."""
from pathlib import Path

DRIVER = Path(__file__).resolve().parents[1] / "plugins" / "story-shorts" / "skills" / "layout" / "references" / "driver.md"


def test_the_driver_reference_keeps_private_things_out_and_props_followed():
    text = " ".join(DRIVER.read_text(encoding="utf-8").split())
    assert "No real person's face" in text and "no private text" in text  # the file may be put on a public URL
    assert "only on the user's own confirmation" in text
    assert "never by scaling to zero" in text  # a library prop does not follow its stand-in's scale
