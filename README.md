# oakdlite-webcam

Turn a Luxonis OAK-D Lite depth camera into a live 3D point cloud, with a sci-fi hologram
effect if you like, and use whatever view you choose as a webcam in video calls.

- Orbit, pan and zoom around the live point cloud.
- Send that view, without the controls, to a virtual webcam at 1280×720, 30 fps.
- Hologram effect with adjustable tint, scan lines, glitches and sway.
- Hide the background by distance.
- App-menu launcher, and settings that are remembered.

## Requirements

| | |
| --- | --- |
| **Sensor** | Luxonis OAK-D Lite. Other OAK cameras are untested. |
| **System** | Linux. The virtual webcam uses the Linux-only `v4l2loopback` driver, so Windows and macOS are not supported. |
| **Graphics** | OpenGL 3.3 or newer. Integrated graphics are enough. |
| **Python** | 3.10 or newer |
| **Tools** | [uv](https://docs.astral.sh/uv/getting-started/installation/), which installs everything else |
| **USB** | USB 2 is enough for 30 fps |

Developed and tested on Ubuntu 22.04 (64-bit Intel, kernel 6.8, GNOME on Wayland) with
Intel integrated graphics, Python 3.10 and v4l2loopback 0.12.7. Other distributions
should work, but have not been tried. The commands below are for Ubuntu and Debian.

## Install

### 1. Allow access to the sensor

Linux needs a rule before normal users can open the camera. Skip this if you already use
the OAK with other software.

    echo 'SUBSYSTEM=="usb", ATTRS{idVendor}=="03e7", MODE="0666"' | sudo tee /etc/udev/rules.d/80-movidius.rules
    sudo udevadm control --reload-rules && sudo udevadm trigger

Then unplug the sensor and plug it back in.

### 2. Check for the virtual webcam driver

    modinfo v4l2loopback

If that reports "not found", install it:

    sudo apt install v4l2loopback-dkms

With Secure Boot on, the installer may ask you to set a password and confirm it on the
next restart, so that the driver is allowed to load.

### 3. Install the app

From this folder:

    uv sync

On Python 3.10, which this folder selects, one dependency (`imgui-bundle`) is compiled
during installation. That takes a few minutes and needs a C++ compiler
(`sudo apt install build-essential`). To skip the compiling, switch to Python 3.12 first:

    uv python pin 3.12
    uv sync

### 4. Add it to your app menu

    uv run oakdlite-webcam --install-launcher

Do this again if you move the folder, after running `uv sync` there.

### 5. Create the webcam

Close video apps and browsers, then open **OAK-D Point Cloud** from your app menu. The
first time, a pop-up asks you to authenticate so that it can create the virtual webcam.
This happens once: the webcam comes back at every boot.

<details>
<summary>What the setup changes</summary>

It runs [`setup-webcam.sh`](src/oakdlite_webcam/setup-webcam.sh) as root, which:

- writes `/etc/modprobe.d/zz-oakdlite-webcam.conf` and
  `/etc/modules-load.d/oakdlite-webcam.conf`;
- reloads the `v4l2loopback` driver, creating a camera called "OAK-D Point Cloud" at
  `/dev/video20`.

On some laptops the built-in camera also uses this driver, through `v4l2-relayd`. The
script keeps that camera and restarts its service, so it drops out for a few seconds. Any
other `v4l2loopback` options you have set up yourself, such as for OBS, may be overridden.

</details>

## Use

1. Open **OAK-D Point Cloud** from your app menu. The picture appears after about 5
   seconds, and the webcam is already on.
2. In your video app, choose **OAK-D Point Cloud** as the camera.

Start this app before the video app. Many apps only list the camera while it is sending.

| Input | Action |
| --- | --- |
| Left drag | Orbit |
| Right or middle drag | Pan |
| Scroll | Zoom |
| `R` | Reset the view |
| `W` | Webcam on or off |

### Controls panel

The panel is never sent to the webcam. Its settings are saved when you close the app, in
`~/.config/oakdlite-webcam/settings.json`. The viewing angle is not saved.

| Setting | What it does |
| --- | --- |
| Webcam | Starts or stops sending |
| Point size | Below 1 leaves gaps between points. Very small points look grey in webcam video. |
| Nearest, Farthest | Hides anything outside this range, in metres. Set "Farthest" to just behind you to remove the room. |
| Edge tolerance | Lower removes stray points around outlines; higher fills more in |
| Background | Colour behind the points |
| Hologram | Turns the effect on or off |
| Tint, Tint amount | The hologram's colour, and how much of it: 0 keeps your real colours, 1 is all tint |
| Scan lines, Glitch | Strength of each effect |
| Sway | Slowly swings the view from side to side, which makes the depth easy to see |
| Sensor is upside down | Turns the picture the right way up |

### Command line

    uv run oakdlite-webcam [options]

| Option | What it does |
| --- | --- |
| `--webcam` | Start with the webcam on. The app-menu launcher uses this. |
| `--upside-down` | The sensor is mounted upside down |
| `--demo` | Use a made-up scene, without the sensor |
| `--fps FPS` | Sensor frame rate (default 30) |
| `--device DEVICE` | Send to another loopback device, such as `/dev/video21` |
| `--install-launcher` | Add the app to your app menu and exit |

## Troubleshooting

**The camera is missing from my video app.** Check that "Webcam" is ticked, then restart
the video app or reload the page.

**"Webcam setup failed: A program is using a virtual camera".** Close video apps and
browsers, then turn the webcam on again.

**"The webcam is already on in another window".** Close the other copy of this app.

**A "Sensor" error appears in the panel.** Check the cable, and that no other program is
using the sensor. It takes about 5 seconds to shut down, so wait a moment after closing
the app. The app does not reconnect by itself: close and reopen it.

**There are holes in the picture.** The sensor finds depth by matching detail between two
cameras, so dark, shiny or blank surfaces leave gaps. More light helps most.

**It looks flat.** From straight ahead, a point cloud looks like a photo. Orbit a little,
or turn up "Sway".

## Uninstall

    src/oakdlite_webcam/setup-webcam.sh --remove
    rm ~/.local/share/applications/oakdlite-webcam.desktop
    rm -r ~/.config/oakdlite-webcam

Then delete this folder. If you added the sensor rule and no longer need it, also remove
`/etc/udev/rules.d/80-movidius.rules`.

## Development

    uv run pytest

The tests need neither the sensor nor the virtual webcam. Drawing tests are skipped if
OpenGL is unavailable.

| File in `src/oakdlite_webcam` | Purpose |
| --- | --- |
| `app.py` | Window, controls and command line |
| `source.py` | Reads colour and depth from the sensor, or the demo scene |
| `view.py` | Orbit camera |
| `renderer.py` | Draws the point cloud and hologram on the GPU |
| `webcam.py` | Sends frames to the virtual webcam |
| `setup-webcam.sh` | Creates or removes the virtual webcam |
| `desktop.py` | App-menu launcher and saved settings |

The sensor sends 640×480 depth aligned to 1280×960 colour. Each frame is uploaded to the
GPU, drawn into a 1280×720 image, then shown in the window and copied to the webcam.

## Licence

[MIT](LICENSE)
