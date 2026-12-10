"""The model table: one record per model; every consumer reads the record, never the name."""
import dataclasses

import pytest

from story_shorts import backends, model_table, video_models
from story_shorts.project import DEFAULT_MODELS, DEFAULT_PRICES, ProjectError


def test_every_record_names_a_registered_backend_and_a_key():
    for name, rec in {**model_table.VIDEO_MODELS, **model_table.IMAGE_MODELS}.items():
        assert rec.backend in backends.BACKENDS, name
        assert rec.key_env in (model_table.GEMINI_KEY, model_table.OPENROUTER_KEY), name


def test_every_default_model_has_a_record():
    assert model_table.has_video_record(DEFAULT_MODELS["video"])
    assert model_table.has_image_record(DEFAULT_MODELS["image"])


def test_every_listed_size_and_resolution_has_a_price():
    for name, rec in model_table.IMAGE_MODELS.items():
        # a record prices every size it prices; one with no prices at all must list pixel sizes (the flat price applies)
        assert rec.sizes or rec.sizes_px, name
        assert not rec.sizes or model_table.PRICE_SIZE in rec.sizes, name
        assert all(isinstance(p, float) and p > 0 for p in rec.sizes.values()), name
        assert bool(rec.aspects) == (rec.max_refs > 0), name  # both known or both left unknown
    for name, rec in model_table.VIDEO_MODELS.items():
        for res in rec.resolutions:
            assert f"video_{rec.price_slug}{res}_per_s" in DEFAULT_PRICES, (name, res)


def test_size_prices_are_the_old_2k_price_plus_the_extra():
    rec = model_table.image_model("gemini-nano-banana-3")
    old_extra = {"1K": -0.0168, "2K": 0.0, "4K": 0.0626, "8K": 0.2898}
    for size, extra in old_extra.items():
        assert rec.sizes[size] == pytest.approx(round(0.07 + extra, 4))


def test_a_name_with_no_video_record_is_read_as_omni():
    assert model_table.video_model("gemini-omni-9") is model_table.OMNI
    assert not model_table.has_video_record("gemini-omni-9")
    with pytest.raises(model_table.UnknownModel, match="use one of"):
        model_table.video_model("acme/other")
    with pytest.raises(ProjectError, match="use one of"):
        video_models.video_model("acme/other")


def test_a_name_with_no_image_record_gets_a_legacy_record():
    plain, vendor = model_table.image_model("gemini-nano-banana-9"), model_table.image_model("acme/img")
    assert plain.legacy and plain.backend == "gemini-images" and plain.max_refs == 0 and not plain.sizes
    assert vendor.legacy and vendor.backend == "openrouter-images" and vendor.key_env == model_table.OPENROUTER_KEY
    assert model_table.image_price("acme/img", "4K", 0.13) == 0.13


def test_the_backend_follows_the_record_not_a_slash(monkeypatch, project):
    odd = {"acme/img": dataclasses.replace(model_table.IMAGE_MODELS["gemini-nano-banana-3"]),
           "plain-img": dataclasses.replace(model_table.IMAGE_MODELS["gemini-nano-banana-3"],
                                            backend="openrouter-images", key_env=model_table.OPENROUTER_KEY)}
    monkeypatch.setattr(model_table, "IMAGE_MODELS", {**model_table.IMAGE_MODELS, **odd})
    monkeypatch.setenv("GEMINI_API_KEY", "g")
    monkeypatch.setenv("OPENROUTER_API_KEY", "o")
    from story_shorts.backends.gemini_images import GeminiImages
    from story_shorts.backends.openrouter import OpenRouterImages

    assert isinstance(backends.image_backend_for("acme/img", project), GeminiImages)
    assert isinstance(backends.image_backend_for("plain-img", project), OpenRouterImages)


def test_a_video_record_picks_its_backend_and_key(monkeypatch, film):
    from story_shorts.backends.omni_api import OmniAPI
    from story_shorts.backends.openrouter import OpenRouterVideo
    from story_shorts.project import load_config

    monkeypatch.setenv("GEMINI_API_KEY", "g")
    monkeypatch.setenv("OPENROUTER_API_KEY", "o")
    cfg = load_config(film)
    assert isinstance(backends.video_backend_for(cfg, film), OmniAPI)
    hw = dataclasses.replace(cfg, models={**cfg.models, "video": "alibaba/happywan"})
    assert isinstance(backends.video_backend_for(hw, film), OpenRouterVideo)


def test_the_keys_a_film_needs_come_from_its_records():
    assert model_table.keys_for({"image": "gemini-nano-banana-3", "video": "gemini-omni-1.2-flash"}) == ["GEMINI_API_KEY"]
    assert model_table.keys_for({"image": "google/x", "video": "alibaba/happywan"}) == ["OPENROUTER_API_KEY"]
    assert model_table.keys_for({"image": "gemini-nano-banana-3", "video": "alibaba/happywan"}) == [
        "GEMINI_API_KEY", "OPENROUTER_API_KEY"]


def test_image_price_by_size_and_with_a_film_override():
    name = "gemini-nano-banana-3"
    assert model_table.image_price(name, "4K", 0.07) == pytest.approx(0.1326)
    assert model_table.image_price(name, "512", 0.07) == 0.07  # no price for that size: the flat one
    assert model_table.image_price(name, "4K", 0.13) == pytest.approx(0.13 + 0.0626)  # a film's own 2K price keeps its steps
    assert model_table.image_price(name, "1K", 0.01) == 0.0


def test_every_pixel_list_lies_inside_what_its_record_declares():
    """sizes_px names only labels and aspects the record has a price and an aspect for, with a source; a new list cannot drift. A record with no prices or aspects (not known yet) has no label to check."""
    for name, rec in model_table.IMAGE_MODELS.items():
        assert rec.px_source, name
        for label, by_aspect in rec.sizes_px.items():
            assert not rec.sizes or label in rec.sizes, (name, label)  # a record may list pixels and no prices
            for aspect, sizes in by_aspect.items():
                assert (not rec.aspects or aspect in rec.aspects) and sizes and all(len(s) == 2 for s in sizes), (name, label, aspect)
    for name, rec in model_table.VIDEO_MODELS.items():
        assert rec.px_source, name
        for res, by_aspect in rec.sizes_px.items():
            assert res in rec.resolutions, (name, res)


def _second_image_record(monkeypatch):
    rec = model_table.ImageModel("gemini-images", model_table.GEMINI_KEY, "Acme", 4, ("9:16",),
                                 {"1K": 0.02, "2K": 0.04, "4K": 0.08})
    monkeypatch.setattr(model_table, "IMAGE_MODELS", {**model_table.IMAGE_MODELS, "acme-img": rec})


def test_a_second_image_records_own_prices_apply_to_a_film_that_changed_nothing(monkeypatch, film):
    """[prices] image is the default model's 2K price in every new film: on another record it is not an override."""
    from story_shorts import spend
    from story_shorts.project import load_config

    _second_image_record(monkeypatch)
    default = DEFAULT_PRICES["image"]
    assert [model_table.image_price("acme-img", s, default) for s in ("1K", "2K", "4K")] == [0.02, 0.04, 0.08]
    assert model_table.image_price("acme-img", "4K", 0.10) == pytest.approx(0.10 + 0.04)  # a film's own price keeps the record's steps
    cfg = load_config(film)
    assert [spend.estimate_image(cfg, "acme-img", s) for s in ("1K", "2K", "4K")] == [0.02, 0.04, 0.08]  # a job-level model
    cfg.models["image"] = "acme-img"
    assert spend.estimate_image(cfg, cfg.models["image"], "4K") == 0.08


def test_a_record_with_pixel_sizes_and_no_prices_uses_the_flat_price():
    rec = model_table.image_model("gemini-nano-banana-2.1")
    assert not rec.legacy and not rec.sizes and rec.sizes_px
    assert model_table.image_price("gemini-nano-banana-2.1", "2K", 0.07) == 0.07
    assert model_table.image_price("gemini-nano-banana-2.1", "4K", 0.13) == 0.13
