"""Desktop integration: the app-menu launcher and saved settings."""

from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, fields
from pathlib import Path

from .renderer import Style

APP_ID = "oakdlite-webcam"
ICON = Path(__file__).with_name("icon.svg")


def _xdg(variable: str, default: str) -> Path:
    return Path(os.environ.get(variable) or Path.home() / default)


def settings_path() -> Path:
    return _xdg("XDG_CONFIG_HOME", ".config") / APP_ID / "settings.json"


def load_settings() -> tuple[Style, bool]:
    """The saved style and upside-down flag, or defaults if missing or unreadable."""
    try:
        data = json.loads(settings_path().read_text())
        saved = data["style"]  # may predate newer settings, which keep their defaults
        style = Style(**{f.name: saved[f.name] for f in fields(Style) if f.name in saved})
        style.background, style.tint = tuple(style.background), tuple(style.tint)
        return style, bool(data["upside_down"])
    except (OSError, ValueError, KeyError, TypeError):
        return Style(), False


def save_settings(style: Style, upside_down: bool) -> None:
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"style": asdict(style), "upside_down": upside_down}, indent=2))


def install_launcher() -> Path:
    command = Path(sys.executable).with_name(APP_ID)
    path = _xdg("XDG_DATA_HOME", ".local/share") / "applications" / f"{APP_ID}.desktop"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"""[Desktop Entry]
Type=Application
Name=OAK-D Point Cloud
Comment=Use an OAK-D Lite point cloud as a webcam
Exec="{command}" --webcam
Icon={ICON}
Terminal=false
Categories=AudioVideo;Video;
Keywords=webcam;camera;depth;oak;
StartupWMClass={APP_ID}
""")
    return path
