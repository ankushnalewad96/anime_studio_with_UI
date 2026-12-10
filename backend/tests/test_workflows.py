from app.pipeline.backends.workflows import fill_custom, flux2_klein_graph, wan22_5b_graph


def _links_ok(g):
    for nid, node in g.items():
        for v in node["inputs"].values():
            if isinstance(v, list) and len(v) == 2 and isinstance(v[0], str):
                assert v[0] in g, f"{nid} links to missing node {v[0]}"


def test_flux2_graph_with_two_refs():
    g, out = flux2_klein_graph("a boy", ["a.png", "b.png"], 1536, 864)
    _links_ok(g)
    assert out == "save"
    assert g["guider"]["inputs"]["positive"] == ["refp1", 0]
    assert g["latent"]["inputs"]["width"] == 1536


def test_flux2_graph_without_refs():
    g, _ = flux2_klein_graph("a wall", [], 1530, 860)
    _links_ok(g)
    assert g["guider"]["inputs"]["positive"] == ["pos", 0]
    assert g["latent"]["inputs"]["width"] % 16 == 0


def test_wan_graph():
    g, out = wan22_5b_graph("he blinks", "x.png", 1280, 704, 120, 24)
    _links_ok(g)
    assert g["latent"]["inputs"]["length"] == 117  # snapped to 4n+1


def test_custom_placeholders():
    g = {"1": {"class_type": "KSampler", "inputs": {"seed": "{{SEED}}", "text": "x {{PROMPT}}"}},
         "2": {"class_type": "SaveImage", "inputs": {"images": ["1", 0]}}}
    filled, out = fill_custom(g, {"{{SEED}}": 5, "{{PROMPT}}": "hello"})
    assert filled["1"]["inputs"] == {"seed": 5, "text": "x hello"} and out == "2"


def test_flux2_low_vram_keeps_text_encoder_on_cpu():
    g, _ = flux2_klein_graph("a boy", ["a.png"], 1280, 720, low_vram=True)
    assert g["clip"]["inputs"]["device"] == "cpu"
    assert g["scale0"]["inputs"]["megapixels"] == 0.5


def test_camera_move_from_motion_prompt():
    from app.pipeline.assemble import camera_move

    assert camera_move("slow push-in toward him, lights flicker") == "push_in"
    assert camera_move("camera tracks backward as he walks") == "zoom_out"
    assert camera_move("camera pans left across the room") == "pan_left"
    assert camera_move("her hair sways slightly") == "push_in"


def test_unreachable_comfyui_gives_plain_message():
    import pytest

    from app.errors import UserFacingError
    from app.pipeline.backends.comfyui import ComfyClient

    with pytest.raises(UserFacingError) as e:
        ComfyClient("http://127.0.0.1:9").upload_image(__import__("pathlib").Path(__file__))
    assert "Test mode" in str(e.value)
