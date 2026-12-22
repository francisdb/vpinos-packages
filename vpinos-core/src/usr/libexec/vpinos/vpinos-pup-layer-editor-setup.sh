#!/bin/sh
# Installs the PuP Layer Editor on demand -- called via `sudo` from
# vpinos-menu's Tools > VPX > PuP Layer Editor when it isn't installed yet.
# Not in the ISO and not a vpinos-core dependency, same as vpxtool: a
# table-maintenance tool only some cabinet builders want. It's one Python
# file (~20 KB); its dependencies (python3-tk, ffmpeg) are already
# vpinos-core's. Comes from the VPinOS deb-repo (upstream's
# pup_layer_editor.py at a pinned commit, packaged by
# github.com/vpinos/deb-package-builder). Needs internet; on the live USB
# it's lost on reboot, same as any other apt install into the overlay.
#
# root-only: apt needs root -- see /etc/sudoers.d/vpinos-core, scoped to
# this one script specifically, same narrow-scope reasoning as every other
# rule there.
#
# Usage: vpinos-pup-layer-editor-setup.sh install|status
set -e

log() {
    echo "$(date -Is): vpinos-pup-layer-editor-setup: $*" >>/var/log/vpinos-menu.log
}

case "$1" in
    status)
        if dpkg-query -W -f='${Status}' pup-layer-editor 2>/dev/null | grep -q 'install ok installed'; then
            echo installed
        else
            echo "not installed"
        fi
        ;;
    install)
        log "install started"

        echo "Updating package lists..."
        apt-get update || {
            log "apt-get update failed"
            echo "apt-get update failed -- is the network up? (Setup/Configuration > VPinOS > Network Settings)"
            exit 1
        }

        echo "Installing the PuP Layer Editor..."
        DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends pup-layer-editor || {
            log "apt-get install failed"
            echo "Install failed -- see the output above."
            exit 1
        }

        log "install finished, pup-layer-editor $(dpkg-query -W -f='${Version}' pup-layer-editor 2>/dev/null)"
        echo "PuP Layer Editor installed."
        ;;
    *)
        echo "usage: vpinos-pup-layer-editor-setup.sh install|status" >&2
        exit 1
        ;;
esac
