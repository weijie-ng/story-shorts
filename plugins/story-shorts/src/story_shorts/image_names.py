"""Reading 'Image N' out of a prompt: the numbers a prompt gives to the reference images it is sent with. Used by the
advisory checks of every model's rule set and by the group checks; it names no model."""
import re

# "Image 1", "@Image1", "image 1": every form worked in its own sources and none was tried against the others.
NAME = re.compile(r"(?i)@?\bimage\s?(\d+)\b")


def numbers(text: str) -> list:
    """The sorted, distinct N of every 'Image N' in `text`."""
    return sorted({int(n) for n in NAME.findall(text)})
