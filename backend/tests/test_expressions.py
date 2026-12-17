from types import SimpleNamespace

from PIL import Image

from app.pipeline.generate import EXPRESSIONS, tile_grid
from app.pipeline.sheets import extra_negative, fill_missing, identity_text


def test_tile_grid_makes_a_clean_grid(tmp_path):
    cells = []
    for i, e in enumerate(EXPRESSIONS):
        p = tmp_path / f"{i}.png"
        Image.new("RGB", (1328, 752), (i * 30, 100, 150)).save(p)
        cells.append((e, p))
    out = tmp_path / "grid.png"
    tile_grid(cells, out)
    with Image.open(out) as im:
        assert im.size == (4 * 384 + 5 * 8, 2 * (480 + 40) + 3 * 8)


def test_old_stubble_suggestion_is_replaced():
    c = SimpleNamespace(key="Y18", sheet={"facial_hair": "light stubble on the jaw", "hair": "my own hair"})
    assert fill_missing([c])
    assert "clean-shaven" in c.sheet["facial_hair"]
    assert c.sheet["hair"] == "my own hair"  # the user's own text stays
    assert "stubble" in extra_negative([c])
    assert "youthful 18-year-old face" in identity_text(c.sheet)


def test_angles_lora_and_hidden_face():
    from app.pipeline.backends.workflows import QWEN_ANGLES_FILE, qwen_edit_graph
    from app.pipeline.sheets import SUGGESTED, hidden_face

    g, _ = qwen_edit_graph("<sks> back view eye-level shot wide shot. p", ["a.png"], 1328, 752, angles=True)
    assert g["angles"]["inputs"]["lora_name"] == QWEN_ANGLES_FILE.filename
    assert g["ksampler"]["inputs"]["model"] == ["angles", 0]
    assert "angles" not in qwen_edit_graph("p", ["a.png"], 1328, 752)[0]
    stranger = SimpleNamespace(key="STRANGER", sheet=SUGGESTED["STRANGER"])
    assert hidden_face(stranger.sheet) and not hidden_face(SUGGESTED["Y18"])
    assert "visible face" in extra_negative([stranger])
    assert identity_text(stranger.sheet).startswith("face completely hidden")


def test_framing_check_and_centred_crop(tmp_path):
    from PIL import ImageDraw

    from app.pipeline.generate import _framed, subject_box
    from app.pipeline.quality import Check

    def pic(name, box):
        im = Image.new("RGB", (768, 1344), (200, 202, 206))
        ImageDraw.Draw(im).rectangle(box, fill=(40, 30, 30))
        p = tmp_path / name
        im.save(p)
        return p

    good = pic("good.png", (300, 100, 470, 1250))
    edge = pic("edge.png", (600, 200, 767, 700))
    assert _framed(Check(), good).ok
    assert not _framed(Check(), edge).ok
    x0, _, x1, _ = subject_box(good)
    assert abs(x0 - 300) < 10 and abs(x1 - 470) < 10
