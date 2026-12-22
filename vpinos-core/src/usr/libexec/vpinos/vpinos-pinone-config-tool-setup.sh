#!/bin/sh
# Installs the PinOne Config Tool on demand -- called via `sudo` from
# vpinos-menu's Tools > DOF > PinOne Config Tool when it isn't installed
# yet. Not in the ISO and not a vpinos-core dependency, same as
# Pinscape-Cross: it's the configuration and firmware tool for a PinOne
# controller board, which only some cabinets have, and upstream only
# builds it for amd64 (vpinos-core is Architecture: all, so a hard Depends
# would be unsatisfiable on arm64).
# Comes from the VPinOS deb-repo: upstream's Linux AppImage, installed
# unchanged in /opt/pinone-config-tool by github.com/vpinos/deb-package-builder.
# The AppImage needs libfuse.so.2, so the package depends on libfuse2t64,
# which the image doesn't carry otherwise; apt pulls it in from Debian on
# this first install. USB access needs nothing more: 70-vpinos-usb-open.rules
# already opens USB serial ports and hidraw to plugdev. Needs internet; on
# the live USB it's lost on reboot, same as any other apt install into the
# overlay.
#
# root-only: apt needs root -- see /etc/sudoers.d/vpinos-core, scoped
# to this one script specifically, same narrow-scope reasoning as every
# other rule there.
#
# Usage: vpinos-pinone-config-tool-setup.sh install|status
set -e

log() {
    echo "$(date -Is): vpinos-pinone-config-tool-setup: $*" >>/var/log/vpinos-menu.log
}

case "$1" in
    status)
        if dpkg-query -W -f='${Status}' pinone-config-tool 2>/dev/null | grep -q 'install ok installed'; then
            echo installed
        else
            echo "not installed"
        fi
        ;;
    install)
        arch=$(dpkg --print-architecture)
        log "install started ($arch)"
        if [ "$arch" != amd64 ]; then
            log "not available for $arch"
            echo "The PinOne Config Tool is only available for amd64, not $arch."
            exit 1
        fi

        echo "Updating package lists..."
        apt-get update || {
            log "apt-get update failed"
            echo "apt-get update failed -- is the network up? (Setup/Configuration > VPinOS > Network Settings)"
            exit 1
        }

        echo "Installing the PinOne Config Tool..."
        DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends pinone-config-tool || {
            log "apt-get install failed"
            echo "Install failed -- see the output above."
            exit 1
        }

        log "install finished, pinone-config-tool $(dpkg-query -W -f='${Version}' pinone-config-tool 2>/dev/null)"
        echo "PinOne Config Tool installed."
        ;;
    *)
        echo "usage: vpinos-pinone-config-tool-setup.sh install|status" >&2
        exit 1
        ;;
esac
