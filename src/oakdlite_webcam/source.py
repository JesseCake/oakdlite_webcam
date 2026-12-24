"""Sources of aligned colour + depth frames: the OAK-D Lite, or a synthetic scene."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass

import numpy as np

DEPTH_SIZE = (640, 480)
COLOR_SIZE = (1280, 960)  # same 4:3 field of view as the depth map


@dataclass(frozen=True)
class Frame:
    color: np.ndarray  # H x W x 3, uint8, RGB
    depth: np.ndarray  # H x W, uint16, millimetres, aligned to colour; 0 = no data
    intrinsics: tuple[float, float, float, float]  # fx, fy, cx, cy in depth pixels


class FrameSource:
    """Runs `_run` on a thread and keeps only the newest frame."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._frame: Frame | None = None
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._guarded_run, daemon=True)
        self._times: list[float] = []
        self.error: str | None = None

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread.is_alive():
            self._thread.join(timeout=10)

    def take(self) -> Frame | None:
        """Return the newest frame, or None if it was already taken."""
        with self._lock:
            frame, self._frame = self._frame, None
            return frame

    @property
    def fps(self) -> float:
        with self._lock:
            times = list(self._times)
        if len(times) < 2 or time.monotonic() - times[-1] > 1.0:
            return 0.0
        return (len(times) - 1) / (times[-1] - times[0])

    def _publish(self, frame: Frame) -> None:
        with self._lock:
            self._frame = frame
            self._times = [*self._times[-30:], time.monotonic()]

    def _guarded_run(self) -> None:
        try:
            self._run()
        except Exception as exc:  # surfaced in the UI by the main thread
            self.error = f"{type(exc).__name__}: {exc}"

    def _run(self) -> None:
        raise NotImplementedError


class OakSource(FrameSource):
    def __init__(self, fps: float = 30.0) -> None:
        super().__init__()
        self._fps = fps

    def _run(self) -> None:
        from datetime import timedelta

        import cv2
        import depthai as dai

        with dai.Pipeline() as pipeline:
            camera = pipeline.create(dai.node.Camera).build(
                dai.CameraBoardSocket.CAM_A, sensorFps=self._fps
            )
            left = pipeline.create(dai.node.Camera).build(
                dai.CameraBoardSocket.CAM_B, sensorFps=self._fps
            )
            right = pipeline.create(dai.node.Camera).build(
                dai.CameraBoardSocket.CAM_C, sensorFps=self._fps
            )

            stereo = pipeline.create(dai.node.StereoDepth)
            stereo.setDefaultProfilePreset(dai.node.StereoDepth.PresetMode.DEFAULT)
            stereo.setLeftRightCheck(True)
            stereo.setSubpixel(True)
            # The preset halves the depth resolution and smooths it, which flattens
            # faces. Keep only the median filter: it has its own hardware, while the
            # others cannot reach 30 fps at full resolution.
            config = stereo.initialConfig
            config.setMedianFilter(dai.StereoDepthConfig.MedianFilter.KERNEL_7x7)
            config.postProcessing.decimationFilter.decimationFactor = 1
            config.postProcessing.spatialFilter.enable = False
            config.postProcessing.temporalFilter.enable = False
            config.postProcessing.speckleFilter.enable = False
            stereo.setOutputSize(*DEPTH_SIZE)
            left.requestOutput(DEPTH_SIZE, fps=self._fps).link(stereo.left)
            right.requestOutput(DEPTH_SIZE, fps=self._fps).link(stereo.right)
            stereo.setDepthAlign(dai.CameraBoardSocket.CAM_A)

            # MJPEG keeps the full-size colour image within USB 2 bandwidth.
            encoder = pipeline.create(dai.node.VideoEncoder).build(
                camera.requestOutput(
                    COLOR_SIZE,
                    type=dai.ImgFrame.Type.NV12,
                    fps=self._fps,
                    enableUndistortion=True,
                ),
                frameRate=self._fps,
                profile=dai.VideoEncoderProperties.Profile.MJPEG,
                quality=90,
            )

            sync = pipeline.create(dai.node.Sync)
            sync.setSyncThreshold(timedelta(milliseconds=500 / self._fps))
            encoder.bitstream.link(sync.inputs["color"])
            stereo.depth.link(sync.inputs["depth"])
            queue = sync.out.createOutputQueue(maxSize=2, blocking=False)

            calibration = pipeline.getDefaultDevice().readCalibration()
            k = calibration.getCameraIntrinsics(dai.CameraBoardSocket.CAM_A, *DEPTH_SIZE)
            intrinsics = (k[0][0], k[1][1], k[0][2], k[1][2])

            pipeline.start()
            while not self._stop.is_set():
                if not pipeline.isRunning():
                    raise RuntimeError("the OAK device stopped responding")
                group = queue.tryGet()
                if group is None:
                    time.sleep(0.002)
                    continue
                color = cv2.imdecode(group["color"].getData(), cv2.IMREAD_COLOR)
                if color is None:
                    continue
                self._publish(
                    Frame(
                        cv2.cvtColor(color, cv2.COLOR_BGR2RGB),
                        group["depth"].getFrame(),
                        intrinsics,
                    )
                )


class DemoSource(FrameSource):
    """A moving ball in front of a wall, for running without the sensor."""

    def _run(self) -> None:
        start = time.monotonic()
        while not self._stop.wait(1 / 30):
            self._publish(demo_frame(time.monotonic() - start))


def demo_frame(t: float) -> Frame:
    w, h = DEPTH_SIZE
    fx = fy = 460.0
    cx, cy = w / 2, h / 2
    u, v = np.meshgrid(np.arange(w), np.arange(h))
    x, y = (u - cx) / fx, (v - cy) / fy

    depth = np.full((h, w), 2000.0)
    checks = ((u // 40 + v // 40) % 2).astype(bool)
    color = np.where(checks[..., None], (70, 90, 120), (40, 50, 70)).astype(np.uint8)

    # Intersect each pixel's ray with a 0.25 m sphere about 1 m away.
    centre = np.array([0.3 * np.sin(t), 0.0, 1.0])
    a = x * x + y * y + 1
    b = x * centre[0] + y * centre[1] + centre[2]
    disc = b * b - a * (centre @ centre - 0.25**2)
    hit = disc > 0
    z = (b - np.sqrt(np.maximum(disc, 0))) / a
    depth[hit] = z[hit] * 1000
    shade = np.clip((1.05 - z) / 0.3, 0.2, 1)
    color[hit] = (shade[..., None] * (255, 140, 50))[hit].astype(np.uint8)
    return Frame(color, depth.astype(np.uint16), (fx, fy, cx, cy))
