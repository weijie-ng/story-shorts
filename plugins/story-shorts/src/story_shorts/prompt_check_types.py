"""What every advisory prompt check declares about itself (see prompt_checks, which holds the table of all of them).

A check is declared once, in the module of its rule set, as a `Check` in that module's CHECKS. The declaration says
which kind of prompt it reads, which model family it fits ("any" or the family's name), where its rule comes from, and
a sample input that trips it. A message a rule set returns is a `Finding`: a plain string that also carries the id of
the check that earned it, so a message with no declared check is caught by the tests."""
import re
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
    """A message that knows which declared check earned it. It is a str: it prints, compares and joins as one.

    A message that names something of its own item also carries `shared`, the message as `said_once` says it for
    several items ("{items}" stands where a command takes their ids), and `own`, what differs between them. Without
    `shared`, only items with the very same message are said together."""
    check: str

    def __new__(cls, text: str, check: str, shared: str = "", own: str = ""):
        self = super().__new__(cls, text)
        self.check, self.shared, self.own = check, shared, own
        return self


class Line(str):
    """A printed "warn  <item>: <message>" (or "block ...") line that keeps what `said_once` needs."""

    def __new__(cls, level: str, item: str, message: str, shared: str = "", own: str = ""):
        self = super().__new__(cls, f"{level:<5} {item}: {message}")
        self.level, self.item = level, item
        self.shared = shared or getattr(message, "shared", "") or str(message)
        self.own = own or getattr(message, "own", "")
        return self


_PRINTED = re.compile(r"(warn|block) +([^\s:]+): (.*)", re.S)


def said_once(lines: list) -> list:
    """`lines` with a message that holds for several items said once, where the first of them was, naming every item
    with what is its own in brackets. A message of one item, and any other line, stays as it is."""
    out, groups = [], {}
    for line in lines:
        if isinstance(line, Line):
            level, item, shared, own = line.level, line.item, line.shared, line.own
        elif found := _PRINTED.fullmatch(line):
            (level, item, shared), own = found.groups(), ""
        else:
            out.append(line)
            continue
        key = level, shared
        if key not in groups:
            groups[key] = {}, []
            out.append(key)
        items, printed = groups[key]
        owns = items.setdefault(item, [])
        if own and own not in owns:
            owns.append(own)
        printed.append(line)
    result = []
    for entry in out:
        if not isinstance(entry, tuple):
            result.append(entry)
            continue
        (level, shared), (items, printed) = entry, groups[entry]
        if len(items) == 1:
            result += printed
            continue
        named = ", ".join(f"{item} ({', '.join(owns)})" if owns else item for item, owns in items.items())
        result.append(f"{level:<5} {named}: {shared.replace('{items}', ','.join(items))}")
    return result


def edit_label(name: str) -> str:
    """How a message names an edit instruction: by its name in shots.json, or as "the edit instruction" when it was
    typed on the command line and has none."""
    return f'edit "{name}"' if name else "the edit instruction"
