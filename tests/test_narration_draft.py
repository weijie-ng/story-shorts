"""`story-shorts narrate --draft`: complete alternative versions of the narration, from one paid text call."""
import json
import wave

import pytest

from fakes import FakeReviewer
from conftest import spend_lines
from story_shorts.cli import main
from story_shorts.narrate import line_hash
from story_shorts.narration_draft import check_set, run_draft
from story_shorts.project import ProjectError
from story_shorts.review import ReviewFailed

LINES = [  # written out of film order on purpose
    {"id": "N02", "shot": "S02", "offset_s": 0.5, "text": "Then the lid came up.",
     "anchor": {"beat": "lid", "word": "lid"}},
    {"id": "N01", "shot": "S01", "offset_s": 0.5, "text": "The box was shut."},
]
SHOTS = [{"id": "S01", "dur": "4s", "action": "{MIRA} pulls at a box."},
         {"id": "S02", "dur": "6s", "action": "The lid lifts.", "beats": {"lid": 2.0}}]


def version(name, one, two):
    return {"name": name, "why": f"{name} of them",
            "lines": [{"id": "N01", "text": one}, {"id": "N02", "text": two}]}


REPLY = {"sets": [version("Plain", "The box would not budge.", "Up came the lid."),
                  version("Rhyme", "A box that was shut, as tight as a nut it was.", "Then up came the top.")]}


@pytest.fixture
def story(film):
    (film / "01_story" / "narration.json").write_text(json.dumps({"voice": "", "lines": LINES}), encoding="utf-8")
    (film / "05_prompts").mkdir(exist_ok=True)
    (film / "05_prompts" / "shots.json").write_text(json.dumps({"shots": SHOTS}), encoding="utf-8")
    brief = film / "01_story" / "brief.md"
    brief.write_text(brief.read_text(encoding="utf-8").replace(
        "- **Narration register:** (", "- **Narration register:** gentle rhyme ("), encoding="utf-8")
    return film


def saved(root, n=1, ext="json"):
    path = root / "qc" / "narration" / f"draft_v{n}.{ext}"
    return json.loads(path.read_text(encoding="utf-8")) if ext == "json" else path.read_text(encoding="utf-8")


def test_dry_run_shows_the_limits_and_sends_nothing(story, capsys):
    reviewer = FakeReviewer(REPLY)
    (story / ".env").unlink()  # no key is needed
    assert run_draft(story, dry_run=True, reviewer=reviewer) is None
    out = capsys.readouterr().out
    assert "register gentle rhyme, 3 complete version(s) of 2 line(s)" in out
    assert "N01 [S01] at most 6 words" in out and "Total US$0.01" in out and "dry run: nothing sent" in out
    assert out.index("N01 [S01]") < out.index("N02 [S02]")  # film order
    assert not reviewer.calls and not spend_lines(story) and not (story / "qc" / "narration").exists()


def test_the_call_gets_the_register_the_limits_and_the_screen(story):
    reviewer = FakeReviewer(REPLY)
    run_draft(story, sets=2, reviewer=reviewer)
    (images, prompt), = reviewer.calls
    assert images == []
    assert "Register: gentle rhyme" in prompt and "Give 2 complete" in prompt
    assert "N01 | shot S01 | starts 0.5 s into the shot | at most 6 words" in prompt
    assert "on screen: MIRA pulls at a box." in prompt and 'must say the word "lid"' in prompt
    assert "01_story/brief.md" in prompt and prompt.index("N01 |") < prompt.index("N02 |")


def test_style_overrides_the_brief_and_one_of_them_is_needed(story):
    reviewer = FakeReviewer(REPLY)
    run_draft(story, style="wry", reviewer=reviewer)
    assert "Register: wry" in reviewer.calls[0][1]
    (story / "01_story" / "brief.md").write_text("# Brief\n", encoding="utf-8")
    with pytest.raises(ProjectError, match="--style NAME"):
        run_draft(story, reviewer=reviewer)
    assert len(reviewer.calls) == 1


def test_the_reply_is_saved_checked_and_read_in_order(story, capsys):
    before = (story / "01_story" / "narration.json").read_bytes()
    reviewer = FakeReviewer(REPLY, usage={"total_tokens": 9})
    md = run_draft(story, sets=2, reviewer=reviewer)
    assert md == story / "qc" / "narration" / "draft_v1.md"
    record = saved(story)
    assert record["reply"] == REPLY and record["style"] == "gentle rhyme" and record["tokens"] == {"total_tokens": 9}
    assert record["limits"] == {"N01": 6, "N02": 9}
    text = saved(story, ext="md")
    assert text.index("## 1. Plain") < text.index("- N01 [S01] (5/6 words) The box would not budge.") \
        < text.index("- N02 [S02]") < text.index("## 2. Rhyme")
    assert "**check**: N01: 12 words, limit 6" in text
    assert 'N02: does not say "lid"' in text
    assert "**check**" not in text.split("## 2. Rhyme")[0]
    assert "N01: 12 words, limit 6" in capsys.readouterr().out
    assert [(s["command"], s["item"], s["usd"]) for s in spend_lines(story)] == [("narrate", "draft", 0.01)]
    assert (story / "01_story" / "narration.json").read_bytes() == before

    run_draft(story, sets=2, reviewer=reviewer)  # a second draft never replaces the first
    assert saved(story, 2)["reply"] == REPLY and saved(story, ext="md") == text


def test_an_incomplete_version_and_a_short_reply_are_said(story):
    reply = {"sets": [{"name": "Half", "why": "", "lines": [{"id": "N01", "text": "It was shut."},
                                                          {"id": "N07", "text": "Extra."}]}]}
    run_draft(story, reviewer=FakeReviewer(reply))
    text = saved(story, ext="md")
    assert "not complete: no line for N02" in text and "unknown line id(s) N07" in text
    assert "(0/9 words) (missing)" in text and "Only 1 of the 3 versions" in text


def test_an_anchored_line_is_checked_where_its_word_now_falls(story):
    from story_shorts import narration_place

    lines = [{"id": "N02", "shot": "S02", "text": "Lid up.", "anchor": {"beat": "lid", "word": "lid"}}]
    found, _ = narration_place.slots(story, lines, {}, rewrite={"N02"})
    assert found[0].max_words == 7  # from 2.0 s to 5.5 s
    # the word moved from first to eighth: the line now starts 1.5 s before its shot, on the previous one's line
    said = check_set(story, lines, {"N02": found[0]}, {"N02": "Now at last the old and heavy lid rose."})
    assert said[0] == "N02: 9 words, limit 7" and len(said) == 1


def test_the_word_limit_of_a_recorded_line_counts_timing_json(story):
    lines = [LINES[1]]
    (story / "01_story" / "narration.json").write_text(json.dumps({"lines": lines}), encoding="utf-8")
    (story / "05_prompts" / "shots.json").write_text(json.dumps({"shots": []}), encoding="utf-8")  # stage 4
    vo = story / "07_edit" / "vo"
    vo.mkdir(parents=True)
    with wave.open(str(vo / "N01.wav"), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(48000)
        w.writeframes(b"\0\0" * 48000)
    (vo / "takes.json").write_text(json.dumps({"N01": {"text_sha1": line_hash(lines[0]), "dur_s": 1.0}}),
                                   encoding="utf-8")
    (story / "01_story" / "timing.json").write_text(json.dumps({"shots": {"S01": {"min_s": 5}}}), encoding="utf-8")
    reviewer = FakeReviewer(REPLY)
    run_draft(story, reviewer=reviewer)
    assert "at most 8 words" in reviewer.calls[0][1]  # 0.5 s to 4.5 s


@pytest.mark.parametrize("error, paid", [(ReviewFailed("reply was not JSON", billed=True), 1),
                                         (RuntimeError("429 quota"), 0)])
def test_a_failed_call_is_logged_only_when_billed(story, error, paid):
    with pytest.raises(ProjectError, match="the draft call failed"):
        run_draft(story, reviewer=FakeReviewer(error))
    assert len(spend_lines(story)) == paid and not (story / "qc" / "narration").exists()


def test_a_reply_without_versions_is_kept(story):
    with pytest.raises(ProjectError, match="draft_v1.json"):
        run_draft(story, reviewer=FakeReviewer({"sets": "none"}))
    assert saved(story)["reply"] == {"sets": "none"} and len(spend_lines(story)) == 1


def test_the_budget_cap_stops_the_call(story):
    cfg = story / "story-shorts.toml"
    cfg.write_text(cfg.read_text(encoding="utf-8").replace("# cap_usd = 25.00", "cap_usd = 0.001"), encoding="utf-8")
    reviewer = FakeReviewer(REPLY)
    with pytest.raises(ProjectError, match="budget cap"):
        run_draft(story, reviewer=reviewer)
    assert not reviewer.calls and not spend_lines(story)


def test_a_wrong_anchor_or_no_lines_stops_before_the_call(story):
    reviewer = FakeReviewer(REPLY)
    (story / "05_prompts" / "shots.json").write_text(json.dumps({"shots": []}), encoding="utf-8")
    with pytest.raises(ProjectError, match="beat"):
        run_draft(story, reviewer=reviewer)
    (story / "01_story" / "narration.json").write_text(json.dumps({"lines": []}), encoding="utf-8")
    with pytest.raises(ProjectError, match="no lines"):
        run_draft(story, reviewer=reviewer)
    with pytest.raises(ProjectError, match="--sets"):
        run_draft(story, sets=0, reviewer=reviewer)
    assert not reviewer.calls


def test_cli_drafts_with_the_review_model_at_a_high_temperature(story, monkeypatch, capsys):
    made = []

    def reviewer(key, model, temperature):
        made.append((key, model, temperature))
        return FakeReviewer(REPLY)

    monkeypatch.setattr("story_shorts.narration_draft.GeminiReviewer", reviewer)
    monkeypatch.chdir(story)
    assert main(["narrate", "--draft", "--style", "rhyme", "--sets", "2"]) == 0
    assert made == [("test-key", "gemini-4-hydrogen", 0.9)]
    out = capsys.readouterr().out
    assert "saved qc/narration/draft_v1.md" in out and "narration.json is unchanged" in out
    assert not (story / "07_edit" / "vo").exists()  # nothing was recorded


@pytest.mark.parametrize("argv, said", [
    (["--draft", "--force", "--only", "N01"], "--draft cannot go with --only, --force"),
    (["--style", "rhyme"], "need --draft"),
    (["--sets", "2", "--dry-run"], "need --draft"),
])
def test_cli_flag_clashes(story, monkeypatch, capsys, argv, said):
    monkeypatch.chdir(story)
    assert main(["narrate", *argv]) == 2
    assert said in capsys.readouterr().err


def test_a_draft_the_user_marked_up_is_not_written_over(story):
    md = story / "qc" / "narration" / "draft_v1.md"
    md.parent.mkdir(parents=True)
    md.write_text("my marks", encoding="utf-8")  # its .json was tidied away
    assert run_draft(story, reviewer=FakeReviewer(REPLY)).name == "draft_v2.md"
    assert md.read_text(encoding="utf-8") == "my marks"


def test_a_draft_call_is_money_spent_and_no_take_of_any_shot(story):
    from story_shorts import outcomes, paid_results

    run_draft(story, reviewer=FakeReviewer(REPLY))
    assert [x["command"] for x in spend_lines(story)] == ["narrate"]
    assert outcomes.Book(story).calls() == [] and outcomes.status_lines(story) == []
    assert paid_results.lines(story) == []
