"""Orbit camera. World space is OpenGL style (y up, sensor looks along -z), in metres."""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

DEFAULT_DISTANCE = 1.0


@dataclass
class OrbitView:
    yaw: float = 0.0
    pitch: float = 0.0
    distance: float = DEFAULT_DISTANCE
    # The default puts the eye exactly at the sensor.
    target: np.ndarray = field(
        default_factory=lambda: np.array([0.0, 0.0, -DEFAULT_DISTANCE])
    )
    tan_half_width: float = 0.7  # horizontal field of view; set from the sensor's lens
    upside_down: bool = False  # the sensor is mounted upside down

    def reset(self) -> None:
        self.yaw = self.pitch = 0.0
        self.distance = DEFAULT_DISTANCE
        self.target = np.array([0.0, 0.0, -DEFAULT_DISTANCE])

    def rotation(self) -> np.ndarray:
        """Columns are the view's right, up and backward axes in world space."""
        cy, sy = math.cos(self.yaw), math.sin(self.yaw)
        cp, sp = math.cos(self.pitch), math.sin(self.pitch)
        yaw = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]])
        pitch = np.array([[1, 0, 0], [0, cp, -sp], [0, sp, cp]])
        return yaw @ pitch

    def orbit(self, dx: float, dy: float) -> None:
        """Rotate by a drag, given as fractions of the view's height."""
        limit = math.radians(89)
        self.yaw -= dx * math.pi
        self.pitch = min(limit, max(-limit, self.pitch - dy * math.pi))

    def pan(self, dx: float, dy: float, aspect: float) -> None:
        """Move so that the point at the target's depth follows the mouse."""
        height = 2 * self.distance * self.tan_half_width / aspect
        self.target = self.target + self.rotation() @ np.array(
            [-dx * height, dy * height, 0]
        )

    def zoom(self, steps: float) -> None:
        self.distance = min(20.0, max(0.05, self.distance * 0.9**steps))

    def view_matrix(self) -> np.ndarray:
        r = self.rotation()
        eye = self.target + r @ np.array([0, 0, self.distance])
        m = np.eye(4)
        m[:3, :3] = r.T
        m[:3, 3] = -r.T @ eye
        if self.upside_down:  # turn the cloud upright about the sensor's axis
            m = m @ np.diag([-1.0, -1.0, 1.0, 1.0])
        return m

    def projection_matrix(self, aspect: float, near=0.02, far=50.0) -> np.ndarray:
        sx = 1 / self.tan_half_width
        m = np.zeros((4, 4))
        m[0, 0], m[1, 1] = sx, sx * aspect
        m[2, 2] = (far + near) / (near - far)
        m[2, 3] = 2 * far * near / (near - far)
        m[3, 2] = -1
        return m
