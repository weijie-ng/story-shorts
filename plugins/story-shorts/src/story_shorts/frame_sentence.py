"""The sentence a 9:16 Omni edit prompt carries about the output frame (issue #40)."""

PORTRAIT = "The output is a vertical 9:16 portrait video, the same tall frame as the input video."


def for_aspect(aspect: str) -> str:
    """The frame sentence for a film shape: PORTRAIT for "9:16", "" for "16:9" (Omni's default frame is wide)."""
    return PORTRAIT if aspect == "9:16" else ""


def add_to_camera(camera: str, aspect: str) -> str:
    """`camera` with the sentence at its end; unchanged for 16:9 or when it already holds it."""
    sentence = for_aspect(aspect)
    if not sentence or sentence in camera:
        return camera
    return f"{camera} {sentence}".strip()
