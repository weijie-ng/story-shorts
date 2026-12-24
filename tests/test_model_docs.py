"""The docs show the model table's figures between markers; none is typed by hand."""
import re

import pytest

from story_shorts import init, model_docs, model_table
from story_shorts.project import DEFAULT_MODELS, DEFAULT_PRICES, load_config, tomllib


def test_every_block_in_the_docs_equals_its_rendering():
    for path in model_docs.doc_files():
        assert model_docs.stale(path) == [], f"{path}: run `python -m story_shorts.model_docs --write`"


def test_every_block_named_in_a_doc_has_a_renderer_and_every_renderer_is_used():
    used = set()
    for path in model_docs.doc_files():
        text = path.read_text(encoding="utf-8")
        for name, arg, *_ in model_docs.blocks_in(text):
            model_docs.render(name, arg)  # raises on an unknown block or a bad model name
            used.add(name)
    assert set(model_docs.BLOCKS) == used, "a renderer no doc uses, or a doc block with no renderer"


def test_an_unknown_block_or_model_is_refused():
    with pytest.raises(model_docs.DocError, match="unknown block"):
        model_docs.render("nope")
    with pytest.raises(model_docs.DocError, match="not a video model"):
        model_docs.render("gen-price", "no/such")


def test_rewrite_sets_a_block_and_leaves_the_text_around_it():
    text = "a <!-- models:begin review-call -->US$9.99<!-- models:end review-call --> b\r\n"
    assert model_docs.rewrite(text) == "a <!-- models:begin review-call -->US$0.01<!-- models:end review-call --> b\n"


@pytest.mark.parametrize("name", list(model_table.VIDEO_MODELS))
def test_the_models_table_shows_every_limit_and_price_of_a_video_record(name):
    rec = model_table.VIDEO_MODELS[name]
    rows = [r for r in model_docs.render("video-models-table").splitlines() if r.startswith(f"| `{name}`")]
    assert len(rows) == 1, "a video record with no row in the models table"
    row = rows[0]
    for shown in (rec.backend, f"{rec.min_s} to {rec.max_s} s", f"{rec.min_s} to {rec.max_two_frames_s} s",
                  str(rec.max_images), rec.test_res, rec.keeper_res, *sorted(rec.roles)):
        assert shown in row, (name, shown)
    for prices in (rec.prices, rec.edit_prices):
        for res, usd in prices.items():
            assert f"US${model_docs.money(usd)} at {res}" in row, (name, res)
    assert set(rec.prices) == set(rec.resolutions), "a resolution the record lists has no price"
    assert bool(rec.edit_prices) == bool(rec.roles & {"restyle", "driver"}), "a model that edits needs edit prices, only it"


@pytest.mark.parametrize("name", list(model_table.IMAGE_MODELS))
def test_the_models_table_shows_every_size_and_limit_of_an_image_record(name):
    rec = model_table.IMAGE_MODELS[name]
    rows = [r for r in model_docs.render("image-models-table").splitlines() if r.startswith(f"| `{name}`")]
    assert len(rows) == 1
    for size, usd in rec.sizes.items():
        assert f"{size} US${model_docs.money(usd)}" in rows[0], (name, size)
    assert (str(rec.max_refs) if rec.max_refs else "not known") in rows[0] and all(a in rows[0] for a in rec.aspects)
    assert rec.sizes or "the flat [prices] image" in rows[0]
    assert all(f"{a}x{b}" in rows[0] for by in rec.sizes_px.values() for sz in by.values() for a, b in sz)


def test_a_price_is_written_with_a_cent_and_no_trailing_zero():
    assert [model_docs.money(v) for v in (0.1, 0.0532, 0.00025, 0.07, 6.6)] == ["0.10", "0.0532", "0.00025", "0.07", "6.60"]


def test_a_doc_outside_the_markers_types_no_price_the_table_holds():
    figures = {model_docs.money(usd) for rec in model_table.VIDEO_MODELS.values()
               for usd in (*rec.prices.values(), *rec.edit_prices.values())}
    figures |= {model_docs.money(usd) for rec in model_table.IMAGE_MODELS.values() for usd in rec.sizes.values()}
    figures |= {model_docs.money(v) for v, _ in model_table.OTHER_PRICES.values()}
    for path in model_docs.doc_files():
        text = model_docs._norm(path.read_text(encoding="utf-8"))
        for _, _, _, start, end in reversed(list(model_docs.blocks_in(text))):
            text = text[:start] + text[end:]  # what is left is typed by hand
        found = {f for f in re.findall(r"US\$(\d+\.\d+)", text) if f in figures}
        assert not found, f"{path.name} types {sorted(found)} by hand: wrap it in a models block"


# Lines whose figures look like a record's limit and are not:
_NOT_A_RECORD_LIMIT = ("| Edits, Flow |", 'AI Studio page: "up to 6 reference images', "In Flow: ",
                       "| Setup: who they are")  # a vendor's page, the Flow app, the story's beat lengths


def test_a_doc_outside_the_markers_types_no_limit_a_record_holds():
    """Clip lengths and image counts are written as 'N to M s', 'N-M s', 'above N s', 'runs to N s' and 'up to N'."""
    recs = list(model_table.VIDEO_MODELS.values())
    pairs = {(r.min_s, r.max_s) for r in recs} | {(r.min_s, r.max_two_frames_s) for r in recs}
    seconds = {r.max_s for r in recs} | {r.max_two_frames_s for r in recs}
    counts = {r.max_images for r in recs} | {r.max_refs for r in model_table.IMAGE_MODELS.values() if r.max_refs}
    found = []
    for path in model_docs.doc_files():
        text = model_docs._norm(path.read_text(encoding="utf-8"))
        for _, _, _, start, end in reversed(list(model_docs.blocks_in(text))):
            text = text[:start] + text[end:]
        for line in text.splitlines():
            if any(q in line for q in _NOT_A_RECORD_LIMIT):
                continue
            for m in re.finditer(r"(\d+)(?: to |\s?[-\u2013]\s?)(\d+) ?s\b", line):
                if (int(m[1]), int(m[2])) in pairs:
                    found.append((path.name, m[0]))
            for m in re.finditer(r"(?:above|over|than|runs to|up to|under|within|past) (\d+) ?s\b", line):
                if int(m[1]) in seconds:
                    found.append((path.name, m[0]))
            for m in re.finditer(r"up to (\d+)\b", line):
                if int(m[1]) in counts:
                    found.append((path.name, m[0]))
    assert not found, f"typed by hand, wrap each in a models block: {found}"


def test_the_default_prices_are_the_ones_films_have_always_had():
    assert DEFAULT_PRICES == {
        "video_360p_per_s": 0.023, "video_720p_per_s": 0.07, "edit_360p_per_s": 0.036, "edit_720p_per_s": 0.11,
        "video_happywan_480p_per_s": 0.05, "video_happywan_720p_per_s": 0.10,
        "video_happywan_prime_480p_per_s": 0.068, "video_happywan_prime_720p_per_s": 0.14,
        "edit_happywan_480p_per_s": 0.10, "edit_happywan_720p_per_s": 0.20,
        "edit_happywan_prime_480p_per_s": 0.1088, "edit_happywan_prime_720p_per_s": 0.224,
        "image": 0.07, "review_call": 0.01, "omni_in_per_token": 1.5e-6, "omni_out_per_token": 12e-6,
        "omni_think_per_token": 9e-6, "tts_per_s": 0.00025, "music_call": 0.10}


def test_every_listed_resolution_has_a_default_price_key():
    for rec in model_table.VIDEO_MODELS.values():
        for res in rec.resolutions:
            assert model_table.video_price_key(rec, res) in DEFAULT_PRICES
        for res in rec.edit_prices:
            assert model_table.video_price_key(rec, res, edit=True) in DEFAULT_PRICES


def test_the_template_toml_prices_are_the_defaults():
    text = (model_docs.REPO / "plugins/story-shorts/src/story_shorts/templates/project/story-shorts.toml").read_text(encoding="utf-8")
    prices = tomllib.loads(text.replace("{{title}}", '"T"').replace("{{slug}}", "t"))["prices"]
    assert prices == DEFAULT_PRICES


def test_init_writes_the_generated_prices_without_the_markers(tmp_path):
    init.init_project(tmp_path / "film", title="My Film")
    toml = tmp_path / "film" / "story-shorts.toml"
    assert toml.exists()
    text = toml.read_text(encoding="utf-8")
    assert "models:begin" not in text and "models:end" not in text
    assert load_config(tmp_path / "film").prices == DEFAULT_PRICES


def test_a_film_prices_still_win_over_the_records(tmp_path):
    (tmp_path / "story-shorts.toml").write_text('title = "T"\n[prices]\nvideo_720p_per_s = 0.5\n', encoding="utf-8")
    prices = load_config(tmp_path).prices
    assert prices["video_720p_per_s"] == 0.5 and prices["video_360p_per_s"] == 0.023


def test_the_default_models_each_have_a_record():
    assert DEFAULT_MODELS["image"] in model_table.IMAGE_MODELS
    assert DEFAULT_MODELS["video"] in model_table.VIDEO_MODELS
