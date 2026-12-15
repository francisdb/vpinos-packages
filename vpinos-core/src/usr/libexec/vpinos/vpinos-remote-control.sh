#!/bin/sh
# Turns VPinOS Remote (vpinos-remote.service, the phone remote on port
# 7777) on or off -- called via `sudo` from vpinos-menu's
# Setup/Configuration > VPinOS > "Remote Control" option.
#
#   vpinos-remote-control.sh on|off|status
#
# On enables the unit and starts it now, so it also starts at every boot
# from then on; off disables and stops it. The enable is the symlink
# systemd keeps in /etc, so it lasts wherever settings do: an installed
# system, or a live USB that saves its settings. On a plain live session
# it lasts until the reboot, like every other setting there.
#
# root-only: enabling and starting a system unit needs root -- see
# /etc/sudoers.d/vpinos-core, scoped to this one script, same
# narrow-scope reasoning as every other rule there. status needs no root
# (the menus call it directly to show the current value).
set -e

UNIT=vpinos-remote.service

case "$1" in
    on)
        systemctl enable --now "$UNIT"
        ;;
    off)
        systemctl disable --now "$UNIT"
        ;;
    status)
        if systemctl is-enabled -q "$UNIT" 2>/dev/null; then
            echo on
        else
            echo off
        fi
        ;;
    *)
        echo "usage: vpinos-remote-control.sh on|off|status" >&2
        exit 1
        ;;
esac
