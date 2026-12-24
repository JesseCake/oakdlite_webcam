#!/bin/bash
# Adds an "OAK-D Point Cloud" virtual webcam as /dev/video20, now and at every boot.
# Any loopback device configured already (such as a laptop's built-in camera) is kept first.
# Asks for your password in a pop-up. Undo: setup-webcam.sh --remove
set -euo pipefail

LABEL="OAK-D Point Cloud"
NUMBER=20
CONF=/etc/modprobe.d/zz-oakdlite-webcam.conf
LOAD=/etc/modules-load.d/oakdlite-webcam.conf
RELAY=v4l2-relayd.service

if [[ $EUID -ne 0 ]]; then
    self=$(realpath "$0")
    if [[ -n ${DISPLAY:-}${WAYLAND_DISPLAY:-} ]] && command -v pkexec >/dev/null; then
        exec pkexec "$self" "$@"
    fi
    exec sudo "$self" "$@"
fi
modinfo v4l2loopback >/dev/null 2>&1 || {
    echo "v4l2loopback is missing. Install it: sudo apt install v4l2loopback-dkms" >&2
    exit 1
}

relay_was_active=false
if systemctl is-active --quiet "$RELAY"; then relay_was_active=true; fi
restore_relay() {
    if $relay_was_active; then systemctl start "$RELAY"; fi
}
trap restore_relay EXIT

if $relay_was_active; then systemctl stop "$RELAY"; fi
if [[ -d /sys/module/v4l2loopback ]] && ! modprobe -r v4l2loopback; then
    echo "A program is using a virtual camera. Close video apps and browsers, then retry." >&2
    exit 1
fi

if [[ ${1:-} == --remove ]]; then
    rm -f "$CONF" "$LOAD"
    if $relay_was_active; then modprobe v4l2loopback; fi
    echo "Removed the $LABEL webcam."
    exit 0
fi

if [[ -e /etc/modprobe.d/v4l2-relayd.conf ]]; then
    # Later options win, so this file (zz-) extends the one from v4l2-relayd.
    first=$(sed -n 's/.*card_label="\([^",]*\)".*/\1/p' /etc/modprobe.d/v4l2-relayd.conf | head -1)
    options="devices=2 video_nr=-1,$NUMBER exclusive_caps=1,1 card_label=\"${first:-Virtual Camera},$LABEL\""
else
    options="devices=1 video_nr=$NUMBER exclusive_caps=1 card_label=\"$LABEL\""
fi
echo "options v4l2loopback $options" > "$CONF"
echo v4l2loopback > "$LOAD"
modprobe v4l2loopback

echo "Virtual cameras:"
grep -H . /sys/devices/virtual/video4linux/*/name
grep -qx "$LABEL" /sys/devices/virtual/video4linux/*/name || {
    echo "The $LABEL device was not created." >&2
    exit 1
}
