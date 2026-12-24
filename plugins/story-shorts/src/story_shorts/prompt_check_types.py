"""What every advisory prompt check declares about itself (see prompt_checks, which holds the table of all of them).

A check is declared once, in the module of its rule set, as a `Check` in that module's CHECKS. The declaration says
which kind of prompt it reads, which model family it fits ("any" or the family's name), where its rule comes from, and
a sample input that trips it. A message a rule set returns is a `Finding`: a plain string that also carries the id of
the check that earned it, so a message with no declared check is caught by the tests."""
from dataclasses import dataclass

KINDS = ("video", "image", "tts")  # what a check reads: a video prompt, an image prompt, a narration line
EVIDENCE = ("measured", "documented", "advice")  # how well the rule is known: measured here, a provider's guide, a guess


@dataclass(frozen=True)
class Check:
    id: str
    kind: str  # one of KINDS
    scope: str  # "any" (every family of that kind) or one family's name
    source: str  # the guide section, skill line or issue that justifies the rule
    evidence: str  # one of EVIDENCE
    trip: dict  # a sample input that fires it: the shot fields (video), job fields (image) or line fields (tts)
    fixture: bool = False  # the sample also needs files in the film (clay-values.json, a colour script), so a test sets those up
    blocks: bool = False  # on a shot: `prompts` exits 1 and a paid `shot` refuses, unless --allow-prompt-warnings


class Finding(str):
    """A message that knows which declared check earned it. It is a str: it prints, compares and joins as one."""
    check: str

    def __new__(cls, text: str, check: str):
        self = super().__new__(cls, text)
        self.check = check
        return self


def edit_label(name: str) -> str:
    """How a message names an edit instruction: by its name in shots.json, or as "the edit instruction" when it was
    typed on the command line and has none."""
    return f'edit "{name}"' if name else "the edit instruction"
