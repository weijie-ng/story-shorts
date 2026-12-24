import errno
import json
import multiprocessing
import sys
import threading
from pathlib import Path

import pytest

from helpers_spend import record_many
from story_shorts import spend
from story_shorts.project import ProjectError, load_config
from story_shorts.spend import (
    estimate_edit,
    estimate_images,
    estimate_video,
    format_estimate,
    record,
    total,
)


def test_record_appends_one_line_per_call(project):
    record(project, "shot", "S01 T01", 0.138)
    record(project, "refs", "hero", 0.13)
    lines = (project / ".story-shorts/spend.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2 and json.loads(lines[0])["usd"] == 0.138
    assert set(json.loads(lines[0])) == {"ts", "command", "item", "usd", "detail"}
    assert total(project) == pytest.approx(0.268)


def test_total_without_log(project):
    assert total(project) == 0.0


def test_concurrent_records_stay_valid(project):
    def work():
        for i in range(50):
            record(project, "shot", f"item {i}", 0.01, detail="x" * 200)

    threads = [threading.Thread(target=work) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    lines = (project / ".story-shorts/spend.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 100
    for line in lines:
        json.loads(line)


def test_estimate_video(project):
    cfg = load_config(project)
    assert estimate_video(cfg, 6, "360p") == pytest.approx(0.138)
    assert estimate_video(cfg, 123, "720p") == pytest.approx(8.61)


def test_estimate_edit_uses_the_edit_price(project):
    """Restyles and edits bill more per second than a generation: they have their own price."""
    cfg = load_config(project)
    assert estimate_edit(cfg, 5, "360p") == pytest.approx(5 * 0.036)
    assert estimate_edit(cfg, 5, "720p") == pytest.approx(5 * 0.11)
    with pytest.raises(ProjectError, match="runs Omni at 360p or 720p"):
        estimate_edit(cfg, 5, "1080p")


def test_old_film_gets_the_edit_prices_from_the_defaults(project):
    """A story-shorts.toml written before the edit prices existed still estimates edits at them."""
    (project / "story-shorts.toml").write_text(
        'title = "T"\n[prices]\nvideo_360p_per_s = 0.023\nvideo_720p_per_s = 0.07\n', encoding="utf-8")
    cfg = load_config(project)
    assert (cfg.prices["edit_360p_per_s"], cfg.prices["edit_720p_per_s"]) == (0.036, 0.11)
    assert estimate_edit(cfg, 10, "360p") == pytest.approx(0.36)


def test_template_toml_carries_every_default_price():
    from story_shorts.project import DEFAULT_PRICES, tomllib

    toml = Path(spend.__file__).parent / "templates" / "project" / "story-shorts.toml"
    text = toml.read_text(encoding="utf-8").replace("{{title}}", '"T"').replace("{{slug}}", "t")
    prices = tomllib.loads(text)["prices"]
    for key in ("edit_360p_per_s", "edit_720p_per_s", *HAPPYWAN_PRICES, "image"):
        assert prices[key] == DEFAULT_PRICES[key]


HAPPYWAN_PRICES = {"video_happywan_480p_per_s": 0.05, "video_happywan_720p_per_s": 0.10,
                   "video_happywan_prime_480p_per_s": 0.068, "video_happywan_prime_720p_per_s": 0.14}


def test_old_film_gets_the_happywan_prices_from_the_defaults(project):
    (project / "story-shorts.toml").write_text(
        'title = "T"\n[prices]\nvideo_360p_per_s = 0.023\nvideo_720p_per_s = 0.07\n', encoding="utf-8")
    prices = load_config(project).prices
    assert {k: prices[k] for k in HAPPYWAN_PRICES} == HAPPYWAN_PRICES


def test_template_toml_names_the_default_image_model():
    from story_shorts.project import DEFAULT_MODELS, tomllib

    toml = Path(spend.__file__).parent / "templates" / "project" / "story-shorts.toml"
    text = toml.read_text(encoding="utf-8").replace("{{title}}", '"T"').replace("{{slug}}", "t")
    assert tomllib.loads(text)["models"]["image"] == DEFAULT_MODELS["image"]


def test_estimate_rejects_1080p(project):
    with pytest.raises(ProjectError, match="runs Omni at 360p or 720p"):
        estimate_video(load_config(project), 6, "1080p")


def _happywan(project, model="alibaba/happywan"):
    (project / "story-shorts.toml").write_text(f'title = "T"\n[models]\nvideo = "{model}"\n', encoding="utf-8")
    return load_config(project)


def test_estimate_video_happywan(project):
    cfg = _happywan(project)
    assert estimate_video(cfg, 10, "480p") == pytest.approx(0.50)
    assert estimate_video(cfg, 10, "720p") == pytest.approx(1.00)
    assert estimate_video(_happywan(project, "alibaba/happywan-prime"), 10, "480p") == pytest.approx(0.68)
    assert estimate_video(load_config(project), 10, "720p") == pytest.approx(1.40)  # the prime film's 720p


def test_happywan_rejects_360p_and_omni_rejects_480p(project):
    with pytest.raises(ProjectError, match="Unsupported resolution '360p'. HappyWan runs at 480p or 720p here"):
        estimate_video(_happywan(project), 5, "360p")
    (project / "story-shorts.toml").write_text('title = "T"\n', encoding="utf-8")
    with pytest.raises(ProjectError, match="Unsupported resolution '480p'. story-shorts runs Omni at 360p or 720p"):
        estimate_video(load_config(project), 5, "480p")


def test_estimate_edit_on_a_happywan_film_uses_omni_edit_prices(project):
    assert estimate_edit(_happywan(project), 5, "360p") == pytest.approx(0.18)
    with pytest.raises(ProjectError, match="runs Omni at 360p or 720p"):
        estimate_edit(_happywan(project), 5, "480p")


def test_estimate_images(project):
    from story_shorts.project import DEFAULT_PRICES

    assert estimate_images(load_config(project), 3) == pytest.approx(3 * DEFAULT_PRICES["image"])


def test_format_estimate():
    s = format_estimate([("S01 360p 6s", 0.138), ("S02 720p 6s", 0.42)])
    assert s.splitlines()[0].startswith("Estimate") and "US$0.56" in s


def test_total_corrupt_line_raises(project):
    record(project, "shot", "a", 0.1)
    with open(project / ".story-shorts/spend.jsonl", "a", encoding="utf-8") as f:
        f.write('{"ts": "x", "usd": 0.\n')
    with pytest.raises(ProjectError, match="spend.jsonl line 2 is not valid JSON"):
        total(project)


def test_record_writes_lf_only(project):
    record(project, "shot", "a", 0.1)
    assert b"\r" not in (project / ".story-shorts/spend.jsonl").read_bytes()


def test_concurrent_processes_stay_valid(project):
    ctx = multiprocessing.get_context("spawn")
    procs = [ctx.Process(target=record_many, args=(str(project), 50)) for _ in range(2)]
    for p in procs:
        p.start()
    for p in procs:
        p.join(120)
        assert p.exitcode == 0
    lines = (project / ".story-shorts/spend.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 100
    for line in lines:
        json.loads(line)


@pytest.mark.skipif(sys.platform != "win32", reason="msvcrt is Windows-only")
def test_lock_error_other_than_deadlock_propagates_without_looping(project, monkeypatch):
    import msvcrt

    calls = []

    def boom(fd, mode, nbytes):
        calls.append(1)
        raise OSError(errno.EACCES, "denied")

    monkeypatch.setattr(msvcrt, "locking", boom)
    with pytest.raises(OSError) as ei:
        record(project, "shot", "a", 0.1)
    assert ei.value.errno == errno.EACCES
    assert len(calls) == 1


@pytest.mark.skipif(sys.platform != "win32", reason="msvcrt is Windows-only")
def test_lock_deadline_raises_project_error(project, monkeypatch):
    import msvcrt

    def busy(fd, mode, nbytes):
        raise OSError(errno.EDEADLOCK, "busy")

    monkeypatch.setattr(msvcrt, "locking", busy)
    monkeypatch.setattr(spend, "LOCK_TIMEOUT_S", 0)
    with pytest.raises(ProjectError, match="could not lock .story-shorts/spend.lock for 60 s"):
        record(project, "shot", "a", 0.1)


def test_record_merges_extra_fields_and_core_keys_win(project):
    record(project, "shot", "S01_T01_360p", 0.1, "d", extra={"task": "edit", "usd": 99, "wrong_shape": False})
    line = json.loads((project / ".story-shorts/spend.jsonl").read_text(encoding="utf-8").splitlines()[0])
    assert line["task"] == "edit" and line["wrong_shape"] is False
    assert line["usd"] == 0.1 and line["detail"] == "d"


def test_total_ignores_extra_fields(project):
    record(project, "shot", "a", 0.25, extra={"task": "edit", "prompt_words": 3})
    assert total(project) == pytest.approx(0.25)


def test_entries_skips_unreadable_lines_quietly(project):
    assert spend.entries(project) == []
    record(project, "shot", "a", 0.1)
    path = project / ".story-shorts/spend.jsonl"
    with path.open("a", encoding="utf-8") as f:
        f.write("\nnot json\n[1, 2]\n")
    record(project, "refs", "b", 0.2)
    assert [e["item"] for e in spend.entries(project)] == ["a", "b"]


# --- a grouped take ---

DURS = {"S02": 7, "S03": 5, "S04": 5}


def test_estimate_group_numbers_at_480p_and_720p(project):
    cfg = _happywan(project)
    est = spend.estimate_group(cfg, DURS, "480p")
    assert est.seconds == 17 and est.group_usd == pytest.approx(0.85)
    assert est.alone_usd == {"S02": pytest.approx(0.35), "S03": pytest.approx(0.25), "S04": pytest.approx(0.25)}
    assert spend.estimate_group(cfg, DURS, "720p").group_usd == pytest.approx(1.70)
    with pytest.raises(ProjectError, match="Unsupported resolution '360p'"):
        spend.estimate_group(cfg, DURS, "360p")


def test_group_estimate_lines_with_and_without_check(project):
    cfg = _happywan(project)
    assert spend.group_estimate_lines(cfg, "G01", DURS, "480p", 2, False) == [
        ("G01 480p 17s x2, 3 shots in one call", pytest.approx(1.70))]
    lines = spend.group_estimate_lines(cfg, "G01", DURS, "480p", 2, True)
    assert lines[1:] == [("G01 check-clip review x6", pytest.approx(0.06)), ("G01 group check review x2", pytest.approx(0.02))]


def test_retake_text_wording_and_it_is_not_in_the_total(project):
    cfg = _happywan(project)
    est = spend.estimate_group(cfg, DURS, "480p")
    assert spend.retake_text(est, "G01", DURS, "480p") == (
        "If a shot needs a retake: S02 alone US$0.35 (7 s); S03 alone US$0.25 (5 s); S04 alone US$0.25 (5 s); "
        "the whole group again US$0.85 (17 s).")
    out = spend.format_estimate(spend.group_estimate_lines(cfg, "G01", DURS, "480p", 1, False))
    assert "retake" not in out and "Total US$0.85" in out


def test_the_cap_counts_the_whole_group(project):
    import dataclasses

    cfg = dataclasses.replace(_happywan(project), cap_usd=0.80)
    est = spend.estimate_group(cfg, DURS, "480p")
    with pytest.raises(ProjectError, match="the budget cap is US\\$0.80 and this call would pass it"):
        with spend.reserve(project, cfg, est.group_usd, "G01"):
            pass
    with spend.reserve(project, cfg, est.alone_usd["S02"], "S02"):  # one shot alone fits
        pass


def test_estimate_edit_reads_the_restyle_records_prices_and_a_toml_override_wins(project, monkeypatch):
    import dataclasses

    from story_shorts import model_table

    rec = dataclasses.replace(model_table.OMNI, family="Zed", resolutions=("540p",), test_res="540p", keeper_res="540p",
                              price_slug="zed_", edit_prices={"540p": 0.7})
    monkeypatch.setitem(model_table.VIDEO_MODELS, "acme/zed", rec)
    (project / "story-shorts.toml").write_text('title = "T"\n[models]\nvideo = "acme/zed"\n', encoding="utf-8")
    cfg = load_config(project)
    assert estimate_edit(cfg, 5, "540p") == pytest.approx(3.5)
    with pytest.raises(ProjectError, match="Unsupported resolution '360p'"):
        estimate_edit(cfg, 5, "360p")
    (project / "story-shorts.toml").write_text('title = "T"\n[models]\nvideo = "acme/zed"\n[prices]\nedit_zed_540p_per_s = 1.0\n',
                                               encoding="utf-8")
    assert estimate_edit(load_config(project), 5, "540p") == pytest.approx(5.0)


def test_fits_and_the_worst_case_check_follow_the_cap(project):
    import dataclasses

    tmp_path = project
    cfg = dataclasses.replace(load_config(project), cap_usd=1.0)
    spend.record(tmp_path, "shot", "S01_T01_360p", 0.6)
    assert spend.fits(tmp_path, cfg, 0.4) and not spend.fits(tmp_path, cfg, 0.5)
    spend.check_worst_case(tmp_path, cfg, 0.4, 1)
    with pytest.raises(ProjectError, match="worst case.*US\\$0.50.*Nothing was paid"):
        spend.check_worst_case(tmp_path, cfg, 0.5, 1)
    spend.check_worst_case(tmp_path, cfg, 0.5, 0)  # no reruns: the per-call reservation guards it
    assert spend.fits(tmp_path, dataclasses.replace(cfg, cap_usd=None), 99)
