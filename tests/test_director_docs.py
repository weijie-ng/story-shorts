"""Director doc facts whose loss would cost money or put a private picture online."""
from conftest import PLUGIN

DIRECTOR = PLUGIN / "skills" / "director"


def test_the_director_keeps_the_rules_that_guard_money_and_privacy():
    skill = (DIRECTOR / "SKILL.md").read_text(encoding="utf-8")
    driver = (DIRECTOR / "references" / "photoreal-and-driver.md").read_text(encoding="utf-8")
    assert "`story-shorts approve animatic`" in skill and "`story-shorts approve pilot --shots S01,S04`" in skill
    assert "`story-shorts take cause <shot>" in skill
    assert "with their own confirmation that neither shows" in driver
    assert "what leaves the machine" in driver
    assert "**Never run it again.**" in driver
