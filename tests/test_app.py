import subprocess

import moderngl
import numpy as np
import pytest

from oakdlite_webcam.app import fit
from oakdlite_webcam.desktop import load_settings, save_settings, settings_path
from oakdlite_webcam.renderer import Renderer, Style
from oakdlite_webcam.source import Frame, demo_frame
from oakdlite_webcam.view import OrbitView
from oakdlite_webcam.webcam import find_device, setup_error

SIZE = (640, 360)


@pytest.fixture(scope="module")
def ctx():
    try:
        return moderngl.create_standalone_context(require=330, backend="egl")
    except Exception as exc:
        pytest.skip(f"no OpenGL: {exc}")


def make_frame():
    """A red patch right of centre and a blue patch above centre, at 1 m."""
    depth = np.zeros((480, 640), np.uint16)
    color = np.zeros((480, 640, 3), np.uint8)
    depth[220:260, 420:460] = 1000
    color[220:260, 420:460] = (255, 0, 0)
    depth[100:140, 300:340] = 1000
    color[100:140, 300:340] = (0, 0, 255)
    return Frame(color, depth, (500.0, 500.0, 320.0, 240.0))


def draw(ctx, view, frame=None, **style):
    renderer = Renderer(ctx, SIZE)
    renderer.upload(frame or make_frame())
    style = {"background": (0, 0, 0), "hologram": False, **style}
    renderer.render(view, Style(**style))
    return renderer.read()


def centre(mask):
    ys, xs = np.nonzero(mask)
    return xs.mean(), ys.mean()


def view():
    return OrbitView(tan_half_width=320 / 500)


def test_default_view_matches_sensor_image(ctx):
    image = draw(ctx, view())
    # Same width, so pixels map 1:1; the 4:3 image loses 60 rows top and bottom.
    assert centre(image[..., 0] > 200) == pytest.approx((439.5, 179.5), abs=1.5)
    assert centre(image[..., 2] > 200) == pytest.approx((319.5, 59.5), abs=1.5)


def test_surface_has_no_gaps(ctx):
    image = draw(ctx, view())
    red = image[..., 0] > 200
    ys, xs = np.nonzero(red)
    assert red[ys.min() + 2 : ys.max() - 1, xs.min() + 2 : xs.max() - 1].all()


def test_depth_range_hides_points(ctx):
    assert not draw(ctx, view(), max_depth=0.9).any()
    assert not draw(ctx, view(), min_depth=1.1).any()


def test_pan_follows_mouse(ctx):
    v = view()
    before = centre(draw(ctx, v)[..., 0] > 200)
    v.pan(0.1, 0.05, SIZE[0] / SIZE[1])
    after = centre(draw(ctx, v)[..., 0] > 200)
    assert after[0] - before[0] == pytest.approx(36, abs=1.5)
    assert after[1] - before[1] == pytest.approx(18, abs=1.5)


def test_orbit_keeps_target_centred_and_zoom_magnifies(ctx):
    v = view()
    v.orbit(0.2, 0.1)
    eye = v.view_matrix() @ np.append(v.target, 1)
    assert eye[:3] == pytest.approx([0, 0, -1])
    v.reset()
    near = (draw(ctx, v)[..., 2] > 200).sum()
    v.zoom(3)
    assert (draw(ctx, v)[..., 2] > 200).sum() > near * 1.3
    v.reset()
    assert v.view_matrix() == pytest.approx(np.eye(4))


def test_upside_down_rotates_half_a_turn(ctx):
    v = view()
    v.upside_down = True
    image = draw(ctx, v)
    assert centre(image[..., 0] > 200) == pytest.approx((200, 180), abs=1.5)
    assert centre(image[..., 2] > 200) == pytest.approx((320, 300), abs=1.5)


def test_show_scales_the_image_upright(ctx):
    renderer = Renderer(ctx, SIZE)
    renderer.upload(make_frame())
    renderer.render(view(), Style(background=(0, 0, 0), hologram=False))
    half = ctx.simple_framebuffer((320, 180))
    half.use()
    renderer.show()
    image = np.frombuffer(half.read(alignment=1), np.uint8).reshape(180, 320, 3)[::-1]
    assert ctx.error == "GL_NO_ERROR"
    assert centre(image[..., 2] > 200) == pytest.approx((160, 30), abs=1.5)


def test_demo_scene_renders(ctx):
    image = draw(ctx, OrbitView(tan_half_width=320 / 460), demo_frame(0.0))
    r, _, b = image[180, 320].astype(int)
    assert r > b + 50  # the orange ball


def test_fit():
    assert fit((1280, 720), 16 / 9) == (0, 0, 1280, 720)
    assert fit((1000, 1000), 2) == (0, 250, 1000, 500)
    assert fit((1000, 100), 2) == (400, 0, 200, 100)


def test_only_our_loopback_device_is_used(tmp_path):
    for name, label in [("video0", "Intel MIPI Camera"), ("video20", "OAK-D Point Cloud")]:
        (tmp_path / name).mkdir()
        (tmp_path / name / "name").write_text(label + "\n")
    assert find_device(tmp_path) == "/dev/video20"
    (tmp_path / "video20" / "name").write_text("Other\n")
    assert find_device(tmp_path) is None


@pytest.mark.parametrize(
    "command, expected",
    [
        ("exit 0", None),
        ("exit 126", "Webcam setup was cancelled"),
        ("echo one >&2; echo two >&2; exit 1", "Webcam setup failed: two"),
    ],
)
def test_setup_error(command, expected):
    process = subprocess.Popen(["sh", "-c", command], stderr=subprocess.PIPE, text=True)
    process.wait()
    assert setup_error(process) == expected


def test_settings_round_trip_and_survive_corruption(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert load_settings() == (Style(), False)
    style = Style(point_scale=2.5, background=(0.1, 0.2, 0.3))
    save_settings(style, True)
    assert load_settings() == (style, True)
    settings_path().write_text("{broken")
    assert load_settings() == (Style(), False)


def test_settings_from_an_older_version_are_kept(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    settings_path().parent.mkdir()
    settings_path().write_text('{"style": {"point_scale": 3.0}, "upside_down": true}')
    assert load_settings() == (Style(point_scale=3.0), True)


def test_hologram_is_tinted_and_see_through(ctx):
    depth = np.full((480, 640), 1000, np.uint16)
    frame = Frame(np.full((480, 640, 3), 128, np.uint8), depth, (500.0, 500.0, 320.0, 240.0))
    style = {"hologram": True, "tint": (0.0, 0.5, 1.0), "scan_lines": 0, "glitch": 0}
    r, g, b = draw(ctx, view(), frame, **style)[180, 320].astype(int)
    assert b > g > r
    larger = draw(ctx, view(), frame, point_scale=3.0, **style)[180, 320].astype(int)
    assert larger == pytest.approx((r, g, b), abs=40)  # size does not blow out the light


def test_hologram_brightness_does_not_depend_on_point_size(ctx):
    depth = np.full((480, 640), 1000, np.uint16)
    frame = Frame(np.full((480, 640, 3), 60, np.uint8), depth, (500.0, 500.0, 320.0, 240.0))
    close = view()
    close.zoom(10)  # points are about 3 pixels apart
    means = [
        draw(ctx, close, frame, hologram=True, scan_lines=0, glitch=0, point_scale=s)[
            60:300, 100:540
        ].mean()
        for s in (0.6, 1.0, 2.0)
    ]
    assert max(means) < 1.3 * min(means)


def test_sparse_hologram_keeps_its_tint(ctx):
    depth = np.full((480, 640), 1000, np.uint16)
    frame = Frame(np.full((480, 640, 3), 110, np.uint8), depth, (500.0, 500.0, 320.0, 240.0))
    close = view()
    close.zoom(10)
    image = draw(ctx, close, frame, hologram=True, scan_lines=0, glitch=0, point_scale=0.3)
    r, _, b = image.reshape(-1, 3).max(axis=0).astype(int)
    assert b > 1.5 * r


def test_tint_amount_blends_from_real_colour_to_tint(ctx):
    depth = np.full((480, 640), 1000, np.uint16)
    color = np.full((480, 640, 3), (120, 40, 20), np.uint8)
    frame = Frame(color, depth, (500.0, 500.0, 320.0, 240.0))
    style = {"hologram": True, "tint": (0.0, 0.5, 1.0), "scan_lines": 0, "glitch": 0}
    none, half, full = (
        draw(ctx, view(), frame, tint_amount=t, **style)[180, 320].astype(int)
        for t in (0.0, 0.5, 1.0)
    )
    assert none[0] > 2 * none[2]  # still red
    assert full[2] > 2 * full[0]  # all blue
    assert none[0] > half[0] > full[0] and none[2] < half[2] < full[2]
