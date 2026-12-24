"""Output to a v4l2loopback virtual webcam."""

from __future__ import annotations

import errno
import fcntl
import os
import struct
import subprocess
from pathlib import Path

import numpy as np

CARD_LABEL = "OAK-D Point Cloud"
VIDIOC_STREAMON = 0x40045612
V4L2_BUF_TYPE_VIDEO_OUTPUT = 2
SETUP_SCRIPT = Path(__file__).with_name("setup-webcam.sh")


def find_device(sysfs: Path = Path("/sys/devices/virtual/video4linux")) -> str | None:
    """Find our loopback device by its label.

    Never fall back to another loopback device: on some laptops the built-in
    camera is itself delivered through one.
    """
    for name in sorted(sysfs.glob("*/name")):
        if name.read_text().strip() == CARD_LABEL:
            return f"/dev/{name.parent.name}"
    return None


def start_setup() -> subprocess.Popen:
    """Create the device. The script asks for the password in a pop-up."""
    return subprocess.Popen(
        [str(SETUP_SCRIPT)], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True
    )


def setup_error(process: subprocess.Popen) -> str | None:
    """Why a finished setup failed, or None if it worked."""
    if process.returncode == 0:
        return None
    if process.returncode == 126:  # pkexec: the pop-up was dismissed
        return "Webcam setup was cancelled"
    lines = process.stderr.read().strip().splitlines()
    return f"Webcam setup failed: {lines[-1] if lines else process.returncode}"


def claim(device: str) -> int:
    """Open the device and register as its sender; closing the result frees it.

    pyvirtualcam only uses write(), which v4l2loopback 0.12 does not count as a
    sender. Without this, the device never becomes available again after one use.
    """
    fd = os.open(device, os.O_RDWR)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        fcntl.ioctl(
            fd, VIDIOC_STREAMON, struct.pack("i", V4L2_BUF_TYPE_VIDEO_OUTPUT)
        )
    except BlockingIOError:
        os.close(fd)
        raise RuntimeError("The webcam is already on in another window") from None
    except OSError as exc:
        # An idle device has no picture format yet and answers EINVAL, but only
        # after recording us as its sender, which is all this needs.
        if exc.errno != errno.EINVAL:
            os.close(fd)
            raise
    return fd


class Webcam:
    def __init__(self, size: tuple[int, int], fps: int, device: str | None = None) -> None:
        import pyvirtualcam

        device = device or find_device()
        if device is None:
            raise RuntimeError(f'No "{CARD_LABEL}" device')
        os.close(claim(device))  # frees a device left stuck by an earlier sender
        self._cam = pyvirtualcam.Camera(*size, fps, device=device, backend="v4l2loopback")
        try:
            self._claim = claim(device)
        except Exception:
            self._cam.close()
            raise
        self.device = device

    def send(self, image: np.ndarray) -> None:
        self._cam.send(image)

    def close(self) -> None:
        self._cam.close()
        os.close(self._claim)
