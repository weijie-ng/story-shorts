"""Facts of the reviewer skill whose loss would do harm: a flag waved away unseen, a likeness score read as proof,
an accepted fault passed off as the reviewer's call, or a cut checked without its joins and props."""
from conftest import PLUGIN

SKILL = PLUGIN / "skills" / "reviewer" / "SKILL.md"


def test_the_reviewer_keeps_the_rules_that_guard_money_and_the_users_decisions():
    text = " ".join(SKILL.read_text(encoding="utf-8").split())
    assert "take answer <shot> <take>" in text and "a dismissal without one of the two is refused" in text
    assert "A score is a lead, never a verdict" in text
    assert "only the user accepts it as it is (`approve <shot>:driver --override`, never yours)" in text
    assert "one `Join:` line per cut, passes included" in text
    assert "one `Prop <name>:` line for each key prop" in text
