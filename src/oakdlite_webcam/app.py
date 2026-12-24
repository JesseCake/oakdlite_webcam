"""The viewer window and command line."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time

from .desktop import APP_ID, install_launcher, load_settings, save_settings
from .renderer import Renderer, Style
from .source import DemoSource, FrameSource, OakSource
from .view import OrbitView
from .webcam import Webcam, find_device, setup_error, start_setup

OUTPUT_SIZE = (1280, 720)
OUTPUT_FPS = 30


def fit(window: tuple[int, int], aspect: float) -> tuple[int, int, int, int]:
    """The largest centred x, y, width, height with this aspect ratio."""
    w, h = window
    if w > h * aspect:
        fw, fh = round(h * aspect), h
    else:
        fw, fh = w, round(w / aspect)
    return (w - fw) // 2, (h - fh) // 2, max(fw, 1), max(fh, 1)


class App:
    def __init__(self, source: FrameSource, webcam_on: bool = False,
                 device: str | None = None, upside_down: bool = False,
                 style: Style | None = None) -> None:
        # XWayland gives normal window borders on GNOME; native GLFW Wayland may not.
        if os.environ.get("DISPLAY"):
            os.environ.setdefault("PYGLFW_LIBRARY_VARIANT", "x11")
            os.environ.setdefault("PYOPENGL_PLATFORM", "glx")
        import glfw
        import moderngl
        from imgui_bundle import imgui
        from imgui_bundle.python_backends.glfw_backend import GlfwRenderer

        self.glfw, self.imgui = glfw, imgui
        if not glfw.init():
            raise RuntimeError("Could not open a display")
        glfw.window_hint(glfw.CONTEXT_VERSION_MAJOR, 3)
        glfw.window_hint(glfw.CONTEXT_VERSION_MINOR, 3)
        glfw.window_hint(glfw.OPENGL_PROFILE, glfw.OPENGL_CORE_PROFILE)
        # Lets the desktop match the window to its launcher.
        glfw.window_hint_string(glfw.X11_CLASS_NAME, APP_ID)
        glfw.window_hint_string(glfw.X11_INSTANCE_NAME, APP_ID)
        self.window = glfw.create_window(*OUTPUT_SIZE, "OAK-D Lite point cloud", None, None)
        if not self.window:
            glfw.terminate()
            raise RuntimeError("Could not create an OpenGL 3.3 window")
        glfw.make_context_current(self.window)
        glfw.swap_interval(1)

        self.ctx = moderngl.create_context()
        self.renderer = Renderer(self.ctx, OUTPUT_SIZE)
        imgui.create_context()
        imgui.get_io().set_ini_filename("")
        self.ui = GlfwRenderer(self.window)

        self.source = source
        self.view = OrbitView(upside_down=upside_down)
        self.style = style or Style()
        self.device = device
        self.webcam: Webcam | None = None
        self.webcam_error: str | None = None
        self.setup: subprocess.Popen | None = None
        self.next_send = 0.0
        self.started = time.monotonic()
        self.have_frame = False
        if webcam_on:
            self.toggle_webcam()

    def toggle_webcam(self) -> None:
        self.webcam_error = None
        if self.webcam:
            self.webcam.close()
            self.webcam = None
            return
        if self.setup:
            return
        if self.device is None and find_device() is None:
            self.setup = start_setup()
            return
        self.open_webcam()

    def check_setup(self) -> None:
        if self.setup is None or self.setup.poll() is None:
            return
        self.webcam_error = setup_error(self.setup)
        self.setup = None
        if self.webcam_error is None:
            self.open_webcam()

    def open_webcam(self) -> None:
        try:
            self.webcam = Webcam(OUTPUT_SIZE, OUTPUT_FPS, self.device)
        except Exception as exc:
            self.webcam_error = str(exc)

    def handle_input(self, view_height: float) -> None:
        imgui = self.imgui
        io = imgui.get_io()
        if not io.want_capture_mouse:
            dx, dy = io.mouse_delta.x / view_height, io.mouse_delta.y / view_height
            if imgui.is_mouse_down(imgui.MouseButton_.left):
                self.view.orbit(dx, dy)
            elif imgui.is_mouse_down(imgui.MouseButton_.right) or imgui.is_mouse_down(
                imgui.MouseButton_.middle
            ):
                self.view.pan(dx, dy, OUTPUT_SIZE[0] / OUTPUT_SIZE[1])
            if io.mouse_wheel:
                self.view.zoom(io.mouse_wheel)
        if not io.want_text_input:
            if imgui.is_key_pressed(imgui.Key.r, False):
                self.view.reset()
            if imgui.is_key_pressed(imgui.Key.w, False):
                self.toggle_webcam()

    def draw_controls(self) -> None:
        imgui, style = self.imgui, self.style
        red = imgui.ImVec4(1, 0.45, 0.4, 1)
        imgui.set_next_window_pos(imgui.ImVec2(12, 12), imgui.Cond_.first_use_ever)
        imgui.begin("Controls", None, imgui.WindowFlags_.always_auto_resize)

        if self.source.error:
            imgui.text_colored(red, f"Sensor: {self.source.error}")
        elif not self.have_frame:
            imgui.text("Sensor: starting...")
        else:
            imgui.text(f"Sensor: {self.source.fps:.0f} fps")

        changed, _ = imgui.checkbox("Webcam (W)", self.webcam is not None)
        if changed:
            self.toggle_webcam()
        if self.webcam:
            imgui.text(f"Sending to {self.webcam.device}")
        if self.setup:
            imgui.text("Setting up: enter your password in the pop-up")
        if self.webcam_error:
            imgui.text_colored(red, self.webcam_error)

        imgui.separator()
        imgui.push_item_width(180)
        _, style.point_scale = imgui.slider_float("Point size", style.point_scale, 0.3, 5)
        _, style.min_depth = imgui.slider_float("Nearest (m)", style.min_depth, 0.0, 2.0)
        _, style.max_depth = imgui.slider_float("Farthest (m)", style.max_depth, 0.3, 10.0)
        _, style.edge_limit = imgui.slider_float("Edge tolerance", style.edge_limit, 0.005, 0.5)
        _, background = imgui.color_edit3("Background", list(style.background))
        style.background = tuple(background)
        imgui.separator()
        _, style.hologram = imgui.checkbox("Hologram", style.hologram)
        if style.hologram:
            _, tint = imgui.color_edit3("Tint", list(style.tint))
            style.tint = tuple(tint)
            _, style.tint_amount = imgui.slider_float("Tint amount", style.tint_amount, 0, 1)
            _, style.scan_lines = imgui.slider_float("Scan lines", style.scan_lines, 0, 1)
            _, style.glitch = imgui.slider_float("Glitch", style.glitch, 0, 1)
        _, style.sway = imgui.slider_float("Sway (degrees)", style.sway, 0, 30)
        imgui.pop_item_width()

        _, self.view.upside_down = imgui.checkbox(
            "Sensor is upside down", self.view.upside_down
        )
        if imgui.button("Reset view (R)"):
            self.view.reset()
        imgui.text_disabled("Left drag: orbit   Right drag: pan   Scroll: zoom")
        imgui.end()

    def step(self) -> None:
        glfw, imgui = self.glfw, self.imgui
        glfw.poll_events()
        self.ui.process_inputs()
        self.check_setup()

        frame = self.source.take()
        if frame:
            self.renderer.upload(frame)
            if not self.have_frame:
                self.view.tan_half_width = frame.depth.shape[1] / 2 / frame.intrinsics[0]
                self.have_frame = True

        window = glfw.get_framebuffer_size(self.window)
        logical_height = glfw.get_window_size(self.window)[1]
        x, y, w, h = fit(window, OUTPUT_SIZE[0] / OUTPUT_SIZE[1])

        imgui.new_frame()
        if window[1] > 0:
            self.handle_input(h * logical_height / window[1])
        self.draw_controls()
        imgui.render()

        self.renderer.render(self.view, self.style, time.monotonic() - self.started)
        self.send_to_webcam()

        screen = self.ctx.screen
        screen.use()
        screen.viewport = (0, 0, *window)
        screen.clear(0, 0, 0)
        if window[0] > 0 and window[1] > 0:
            screen.viewport = (x, y, w, h)
            self.renderer.show()
            screen.viewport = (0, 0, *window)
        self.ui.render(imgui.get_draw_data())
        glfw.swap_buffers(self.window)

    def send_to_webcam(self) -> None:
        now = time.monotonic()
        if not self.webcam or now < self.next_send:
            return
        self.next_send = max(self.next_send + 1 / OUTPUT_FPS, now)
        try:
            self.webcam.send(self.renderer.read())
        except Exception as exc:
            self.toggle_webcam()
            self.webcam_error = f"Webcam stopped: {exc}"

    def run(self, seconds: float | None = None) -> None:
        end = time.monotonic() + seconds if seconds else None
        while not self.glfw.window_should_close(self.window):
            self.step()
            if end and time.monotonic() > end:
                break

    def close(self) -> None:
        if self.webcam:
            self.webcam.close()
        self.ui.shutdown()
        self.glfw.terminate()


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="oakdlite-webcam",
        description="View an OAK-D Lite as a point cloud and use the view as a webcam.",
    )
    parser.add_argument("--webcam", action="store_true", help="start with the webcam on")
    parser.add_argument("--device", help="loopback device to use, such as /dev/video20")
    parser.add_argument("--demo", action="store_true", help="use a synthetic scene, no sensor")
    parser.add_argument(
        "--upside-down", action="store_true", help="the sensor is mounted upside down"
    )
    parser.add_argument("--fps", type=float, default=30, help="sensor frame rate (default 30)")
    parser.add_argument(
        "--install-launcher", action="store_true", help="add the app to your app menu and exit"
    )
    args = parser.parse_args()
    if args.install_launcher:
        print(f"Installed {install_launcher()}")
        return

    source = DemoSource() if args.demo else OakSource(args.fps)
    style, upside_down = load_settings()
    try:
        app = App(source, args.webcam, args.device, args.upside_down or upside_down, style)
    except RuntimeError as exc:
        sys.exit(str(exc))
    source.start()
    try:
        app.run()
    except KeyboardInterrupt:
        pass
    finally:
        save_settings(app.style, app.view.upside_down)
        app.close()  # first, as the sensor takes seconds to shut down
        source.stop()
