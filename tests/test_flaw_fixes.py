import ast
import re
from pathlib import Path

import pytest

import story_shorts
from story_shorts import check_clip, check_group, clay_check
from story_shorts.flaw_fixes import (EDGE_REACH_S, FIX_FOR_KIND, NOT_A_TAKE_FLAW, RANK, TAKE_REPORT_KINDS, FixRule,
                                     suggest_fix, suggest_for_flags)
from story_shorts.known_flaws import FIX_TYPES
from story_shorts.review import Flag


def test_every_rule_is_a_real_fix_type_or_no_suggestion():
    assert set(RANK) == set(FIX_TYPES)
    for kind, rule in FIX_FOR_KIND.items():
        assert rule.fix is None or rule.fix in FIX_TYPES, kind
        assert rule.high is None or rule.high in FIX_TYPES, kind


def test_a_kind_is_mapped_or_exempt_never_both():
    assert not set(FIX_FOR_KIND) & set(NOT_A_TAKE_FLAW)


def _literal_kinds(source: str) -> set:
    """Kinds of the Flag(...) calls in `source`: its first argument when a string literal, else (an f-string id, as
    the clay checks write) its second when one."""
    kinds = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "Flag" and node.args:
            first = node.args[0]
            if isinstance(first, ast.Constant) and isinstance(first.value, str):
                kinds.add(first.value)
            elif isinstance(first, ast.JoinedStr) and len(node.args) > 1 and isinstance(node.args[1], ast.Constant):
                kinds.add(node.args[1].value)
    return kinds


def test_the_scanner_finds_a_literal_kind_and_a_clay_style_kind():
    assert _literal_kinds('Flag("wobble", "high", "x")\nFlag(f"{a}:b", "drift", 1)\nFlag(cat, "high", "t")') == {"wobble", "drift"}


def test_every_flag_kind_any_check_writes_is_declared():
    """A check that adds a Flag kind must add a row to FIX_FOR_KIND, or to NOT_A_TAKE_FLAW if it never reaches a take."""
    declared = set(FIX_FOR_KIND) | set(NOT_A_TAKE_FLAW)
    found = set()
    for path in Path(story_shorts.__file__).parent.rglob("*.py"):
        found |= _literal_kinds(path.read_text(encoding="utf-8"))
    found |= set(check_clip.CATEGORIES) | set(check_group.GROUP_CATEGORIES) | {name for name, _ in clay_check.CHECKS}
    assert found - declared == set(), f"declare a fix (flaw_fixes.FIX_FOR_KIND) for: {sorted(found - declared)}"


def test_a_low_flag_is_accept_and_an_unknown_kind_has_no_suggestion():
    assert suggest_fix(Flag("identity", "low", "x")) == "accept"
    assert suggest_fix(Flag("never_heard_of", "high", "x")) is None
    assert suggest_fix(Flag("other", "high", "x")) is None


def test_edge_flaws_are_a_trim_and_the_rest_are_not():
    assert suggest_fix(Flag("jump", "high", "x", 0.2), 5.0) == "trim"
    assert suggest_fix(Flag("jump", "high", "x", 2.5), 5.0) == "retake"
    assert suggest_fix(Flag("jump", "high", "x", 4.6), 5.0) == "trim"  # near the tail
    assert suggest_fix(Flag("jump", "high", "x", 4.6)) == "retake"  # no length: only the head counts
    assert suggest_fix(Flag("frozen", "medium", "x", 4.5), 5.0) == "trim"
    assert suggest_fix(Flag("pop", "medium", "x", 0.1), 5.0) == "edit"
    assert EDGE_REACH_S == 0.5


def test_length_is_a_trim_unless_the_restyle_came_back_short():
    assert suggest_fix(Flag("length", "medium", "x")) == "trim"
    assert suggest_fix(Flag("length", "high", "x")) == "retake"


def test_stored_flag_dicts_work_like_flags():
    assert suggest_fix({"category": "snap", "severity": "medium", "at": 2.0}) == "edit"
    assert suggest_for_flags([{"category": "snap", "severity": "medium"}]) == "edit"


def test_a_take_gets_the_most_demanding_fix_of_its_high_flags():
    both = [Flag("look", "high", "x"), Flag("motion", "high", "y")]
    assert suggest_for_flags(both) == "retake"
    assert suggest_for_flags([Flag("motion", "medium", "y"), Flag("look", "high", "x")]) == "edit"
    assert suggest_for_flags([Flag("motion", "medium", "y"), Flag("audio", "medium", "x")]) == "retake"
    assert suggest_for_flags([Flag("look", "low", "x")]) == "accept"
    assert suggest_for_flags([]) is None
    assert suggest_for_flags([Flag("other", "high", "x"), Flag("motion", "medium", "y")]) is None


def test_the_take_report_kinds_are_the_clip_and_group_folders():
    assert TAKE_REPORT_KINDS == ("clips", "groups")
    assert isinstance(FIX_FOR_KIND["jump"], FixRule)


def test_the_reference_table_is_the_code_table():
    from story_shorts.flaw_fixes import table_lines

    path = Path(story_shorts.__file__).parents[2] / "skills" / "reviewer" / "references" / "flaw-fixes.md"
    text = path.read_text(encoding="utf-8")
    body = text.split("<!-- flaw-fixes:start -->")[1].split("<!-- flaw-fixes:end -->")[0]
    assert [ln for ln in body.splitlines() if ln.strip()] == table_lines()


# --- what each fix costs, worked out for free with the estimate functions the paid commands use -------------------

def test_every_fix_type_declares_how_it_is_priced():
    from story_shorts.flaw_fixes import FREE_FIXES, PAID_FIXES

    assert set(FREE_FIXES) | set(PAID_FIXES) == set(FIX_TYPES)
    assert not set(FREE_FIXES) & set(PAID_FIXES)


def test_a_free_fix_says_so_and_reads_nothing(tmp_path):
    from story_shorts.flaw_fixes import cost_of_fix

    for fix in ("trim", "hand fix", "accept"):
        assert cost_of_fix(tmp_path, None, fix, "S01", "T01") == "free, no paid call"  # no config, no shot file


def test_a_cost_that_cannot_be_worked_out_says_why_and_never_raises(tmp_path):
    from story_shorts.flaw_fixes import cost_of_fix

    for fix in ("edit", "retake"):
        assert cost_of_fix(tmp_path, None, fix, "S01", "T01").startswith("cost not worked out: ")


def _price(text):
    return float(re.search(r"US\$(\d+\.\d+)", text).group(1))


@pytest.mark.ffmpeg
def test_an_edit_costs_what_edit_dry_run_quotes(film, capsys):
    from story_shorts import spend
    from story_shorts.edit import run_edit
    from story_shorts.flaw_fixes import cost_of_fix
    from story_shorts.project import load_config
    from test_shot import build_film, keep

    build_film(film)
    keep(film, "S01", "T04", notes="trim 1.5s")  # a 3 s clip at 360p
    report = {"metrics": {"video_s": 3.0}}
    text = cost_of_fix(film, None, "edit", "S01", "T04", report)
    assert text == f"US${spend.estimate_edit(load_config(film), 3, '360p'):.2f} for 3 s at 360p"
    run_edit(film, "S01", "T04", instruction="Add rain.", dry_run=True)
    assert f"Total US${_price(text):.2f}" in capsys.readouterr().out


@pytest.mark.ffmpeg
def test_an_edit_of_a_480p_take_is_priced_at_omnis_cheap_resolution(film):
    from story_shorts.flaw_fixes import cost_of_fix
    from test_shot import build_film, happywan_film, keep

    build_film(film)
    happywan_film(film)
    keep(film, "S01", "T01", res="480p")
    assert cost_of_fix(film, None, "edit", "S01", "T01", {"metrics": {"video_s": 3.0}}).endswith("for 3 s at 360p")


def test_an_edit_outside_omnis_window_or_not_whole_seconds_gives_no_number(film):
    from story_shorts.flaw_fixes import cost_of_fix
    from test_shot import build_film

    build_film(film)
    (film / "05_prompts" / "S01.md").write_text(
        (film / "05_prompts" / "S01.md").read_text(encoding="utf-8").rstrip("\n") + "\n| T01 | 720p | ✓ |  |\n", encoding="utf-8")
    long = cost_of_fix(film, None, "edit", "S01", "T01", {"metrics": {"video_s": 20.0}})
    assert "cost not worked out" in long and "-15 s" in long and "US$" not in long
    odd = cost_of_fix(film, None, "edit", "S01", "T01", {"metrics": {"video_s": 4.5}})
    assert "cost not worked out" in odd and "whole seconds" in odd


def test_a_retake_costs_what_shot_dry_run_quotes(film, capsys):
    from story_shorts.flaw_fixes import cost_of_fix
    from story_shorts.shot import run_shot
    from test_shot import build_film

    build_film(film)
    (film / "05_prompts" / "S01.md").write_text(
        (film / "05_prompts" / "S01.md").read_text(encoding="utf-8").rstrip("\n") + "\n| T01 | 360p | ✓ |  |\n", encoding="utf-8")
    text = cost_of_fix(film, None, "retake", "S01", "T01")
    run_shot(film, "S01", res="360p", dry_run=True)
    out = capsys.readouterr().out
    assert f"Total US${_price(text):.2f}" in out and "6 s at 360p" in text and "review" in text


def test_a_retake_of_a_blender_shot_is_priced_as_an_edit_of_its_padded_clay(film, capsys):
    from story_shorts import spend
    from story_shorts.flaw_fixes import cost_of_fix
    from story_shorts.project import load_config
    from story_shorts.shot import run_shot
    from test_shot import _blender_film, _fake_clay

    _blender_film(film, attach=[])
    _fake_clay(film, real_s=4.5, padded_s=5, clip=False)
    (film / "05_prompts" / "S04.md").write_text(
        (film / "05_prompts" / "S04.md").read_text(encoding="utf-8").rstrip("\n") + "\n| T01 | 360p | ✓ |  |\n", encoding="utf-8")
    text = cost_of_fix(film, None, "retake", "S04", "T01")
    cfg = load_config(film)
    assert _price(text) == pytest.approx(spend.estimate_edit(cfg, 5, "360p") + cfg.prices["review_call"], abs=0.006)
    run_shot(film, "S04", res="360p", dry_run=True, refs=False)
    assert f"Total US${_price(text):.2f}" in capsys.readouterr().out


@pytest.mark.ffmpeg
def test_a_shot_of_a_group_shows_alone_and_whole_group_as_the_retake_choice_prints_them(film, capsys):
    from helpers_group import build_group_film
    from story_shorts.flaw_fixes import cost_of_fix
    from story_shorts.shot import run_shot
    from test_shot import keep

    build_group_film(film)
    keep(film, "S02", res="480p")
    text = cost_of_fix(film, None, "retake", "S02", "T01")
    run_shot(film, "S02", dry_run=True)
    out = capsys.readouterr().out
    alone, whole = re.findall(r"US\$(\d+\.\d+)", text)
    assert f"(US${alone} for 5 s at 480p" in out and f"(US${whole} for 17 s at 480p" in out
