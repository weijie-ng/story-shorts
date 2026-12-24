"""A phone stores a photo on its side and says in its EXIF tag how to turn it. Everything that reads a picture to cut
it, compose it or send it reads it turned, as the face check does (cv2 applies the tag, PIL does not on its own)."""
import base64
import io
import json
from types import SimpleNamespace

from PIL import Image, ImageDraw

import facekit
from facekit import A1, A2, person
from story_shorts import approvals, jobs, media
from story_shorts.backends import gemini_images, omni_api, openrouter
from story_shorts.jobs import run_jobs

FACE = (100, 330)  # the centre of the face in the 200 x 400 picture as it is shown, near its foot
BOX = [40, 270, 160, 390]  # around it; the stored picture is 200 high, so it has nothing there
PHOTO = "02_references/characters/ann/source/phone.jpg"


def _phone(path):
    """A 200 x 400 picture, stored as 400 x 200 with "turn it 90 degrees clockwise to show" (orientation 6)."""
    shown = Image.new("RGB", (200, 400))
    ImageDraw.Draw(shown).rectangle([FACE[0] - 40, FACE[1] - 40, FACE[0] + 39, FACE[1] + 39], fill=A1)
    exif = Image.Exif()
    exif[0x0112] = 6
    path.parent.mkdir(parents=True, exist_ok=True)
    shown.transpose(Image.Transpose.ROTATE_90).save(path, "JPEG", quality=95, exif=exif.tobytes())
    return path


def _shown(img, scale=1.0):
    """`img` is the picture the right way up: tall, with the face near its foot."""
    assert img.height > img.width
    got = img.convert("RGB").getpixel((round(FACE[0] * scale), round(FACE[1] * scale)))
    return all(abs(a - b) < 16 for a, b in zip(got, A1))


def test_a_crop_job_cuts_the_box_of_the_picture_as_shown_and_is_approved(film, monkeypatch):
    facekit.use(monkeypatch)
    person(film, "ann", A1, A2)
    _phone(film / PHOTO)
    out = "02_references/characters/ann/portrait.png"
    spec = {"jobs": [{"id": "ann_hero", "out": out, "crop": {"image": PHOTO, "box": BOX}}]}
    (film / "02_references" / "refs.json").write_text(json.dumps(spec), encoding="utf-8")
    monkeypatch.chdir(film)
    run_jobs(film, "02_references/refs.json")
    with Image.open(film / out) as crop:
        assert crop.getpixel((60, 60)) != (0, 0, 0)  # the face, not the ground beside it
    assert "likeness: pass" in approvals.approve(film, out)


def test_a_composed_sheet_and_an_unchanged_edit_read_the_picture_as_shown(tmp_path):
    _phone(tmp_path / "phone.jpg")
    sheet = jobs._build_local(tmp_path, {"id": "s", "out": "s.png", "compose": ["phone.jpg"], "height": 400})
    assert _shown(sheet)
    with media.open_upright(tmp_path / "phone.jpg") as same:
        assert jobs._edit_difference(tmp_path / "phone.jpg", same) < jobs.UNCHANGED_BELOW


def test_what_a_backend_sends_is_turned(tmp_path, monkeypatch):
    src = _phone(tmp_path / "phone.jpg")

    def opened(data):
        return Image.open(io.BytesIO(data))

    assert _shown(opened(base64.b64decode(omni_api._image_item(src)["data"])))
    assert _shown(opened(base64.b64decode(openrouter._data_url(src, 1536).split(",", 1)[1])))

    sent = []
    monkeypatch.setattr(openrouter, "openrouter_image",
                        lambda model, refs, *a: (sent.extend(im.copy() for im in refs), (b"x", 0.0))[1])
    openrouter.OpenRouterImages("k").generate("acme/img", [src], "p", "9:16", "2K")
    assert _shown(sent[0])


def test_the_gemini_image_call_sends_a_turned_photo_upright_as_a_jpeg(tmp_path):
    src = _phone(tmp_path / "phone.jpg")
    plain = tmp_path / "plain.png"
    Image.new("RGB", (8, 8)).save(plain)
    sent = []

    def generate_content(model, contents, config):
        sent.extend(contents)
        part = SimpleNamespace(inline_data=SimpleNamespace(data=b"img"), thought=False, text=None)
        return SimpleNamespace(candidates=[SimpleNamespace(content=SimpleNamespace(parts=[part]))])

    backend = gemini_images.GeminiImages("k")
    backend._client = SimpleNamespace(models=SimpleNamespace(generate_content=generate_content))
    backend.generate("gemini-3-pro-image-preview", [src, plain], "p", "9:16", "2K")
    turned, untouched, prompt = sent
    assert turned.inline_data.mime_type == "image/jpeg"
    assert _shown(Image.open(io.BytesIO(turned.inline_data.data)))
    assert untouched.format == "PNG" and prompt == "p"  # a picture with nothing to turn goes as before
