#!/bin/sh
# Setup/Configuration > VPinOS > Sound Cards: switches whole sound
# cards off and on, such as a graphics card's HDMI audio nobody plays
# through. A disabled card is gone for PipeWire and so for everything
# that plays sound (VPinball, VPinFE): no device, no output to pick.
#
#   vpinos-sound-cards.sh list               state, name, description per card,
#                                            in ALSA card order
#   vpinos-sound-cards.sh disable <name>     switch a card off
#   vpinos-sound-cards.sh enable <name>      switch it back on
#
# <name> is the card's PipeWire device.name (alsa_card.pci-..., from
# list), which stays the same across reboots, unlike its id.
#
# A card is switched off by a WirePlumber rule (device.disabled) in the
# user's own WirePlumber config, one rule per card, so it stays off
# after a reboot, and a profile WirePlumber would pick at boot can't
# bring it back. The description is kept in a comment above each rule,
# for list to show a card PipeWire no longer reports. WirePlumber reads
# its rules when it starts, so a change restarts it; whatever is
# playing stops for a moment.
#
# Runs as the menu's own user (no root): the config and WirePlumber
# are both per user.

CONF_DIR="$HOME/.config/wireplumber/wireplumber.conf.d"
CONF="$CONF_DIR/90-vpinos-disabled-cards.conf"

log() {
    echo "$(date -Is): sound-cards: $*" >>/var/log/vpinos-menu.log
}

# name<TAB>description of each disabled card, from the rules file.
disabled_cards() {
    [ -f "$CONF" ] || return 0
    awk '
        /^  # / { desc = substr($0, 5); next }
        match($0, /device\.name = "[^"]*"/) {
            name = substr($0, RSTART + 15, RLENGTH - 16)
            printf "%s\t%s\n", name, desc
            desc = ""
        }
    ' "$CONF"
}

# name<TAB>description of each card PipeWire has now (ALSA only: the
# others aren't sound cards).
enabled_cards() {
    wpctl status 2>/dev/null | awk '
        /^Audio/ { audio=1; next }
        audio && /^[^ ]/ { audio=0 }
        audio && /Devices:/ { devices=1; next }
        audio && /(Sinks|Sources|Filters|Streams):/ { devices=0 }
        audio && devices && match($0, /[0-9]+\./) { print substr($0, RSTART, RLENGTH-1) }
    ' | while read -r id; do
        wpctl inspect "$id" | awk '
            function val(s) { sub(/^[^=]*= *"?/, "", s); sub(/"$/, "", s); return s }
            $0 ~ / device\.name = /        { name = val($0) }
            $0 ~ / device\.description = / { desc = val($0) }
            $0 ~ / device\.api = /         { api = val($0) }
            END { if (name != "" && api == "alsa") printf "%s\t%s\n", name, desc }
        '
    done
}

# Writes the rules file from name<TAB>description lines on stdin; none
# removes it.
write_rules() {
    rules=$(cat)
    if [ -z "$rules" ]; then
        rm -f "$CONF"
        return
    fi
    mkdir -p "$CONF_DIR"
    {
        echo "# Written by VPinOS (Setup/Configuration > VPinOS > Sound Cards):"
        echo "# the sound cards switched off there. Change them in the menu."
        echo "monitor.alsa.rules = ["
        printf '%s\n' "$rules" | while IFS="$(printf '\t')" read -r name desc; do
            echo "  # $desc"
            echo "  { matches = [ { device.name = \"$name\" } ]"
            echo "    actions = { update-props = { device.disabled = true } } }"
        done
        echo "]"
    } >"$CONF.tmp" && mv "$CONF.tmp" "$CONF"
}

restart_wireplumber() {
    systemctl --user restart wireplumber
    # The enabled cards are back once WirePlumber has started on them;
    # wait for that, so the menu shows the new state.
    i=0
    while [ $i -lt 20 ]; do
        wpctl status >/dev/null 2>&1 && break
        sleep 0.25
        i=$((i + 1))
    done
    sleep 1
}

description_of() {
    { enabled_cards; disabled_cards; } | awk -F '\t' -v n="$1" '$1 == n { print $2; exit }'
}

# number<TAB>name of every ALSA card, on or off: the name is the one
# WirePlumber gives the card (alsa_card. + udev's ID_ID, else ID_PATH,
# with anything but letters, digits, _ - . made _).
alsa_card_numbers() {
    for dir in /sys/class/sound/card[0-9]*; do
        [ -e "$dir" ] || continue
        udevadm info --query=property --path="$dir" 2>/dev/null | awk -v n="${dir##*card}" '
            /^ID_ID=/   { id = substr($0, 7) }
            /^ID_PATH=/ { path = substr($0, 9) }
            END {
                bus = id != "" ? id : path
                if (bus == "") exit
                gsub(/[^A-Za-z0-9_.-]/, "_", bus)
                printf "%s\talsa_card.%s\n", n, bus
            }
        '
    done
}

case "$1" in
    list)
        # In ALSA card order, which is the order PipeWire creates them
        # in: its ids, and so wpctl's order, change with every
        # WirePlumber restart, and a card switched off isn't in it at
        # all, while a card must keep its row when it is switched. A
        # card without an ALSA number goes last.
        numbers=$(alsa_card_numbers)
        {
            enabled_cards | sed 's/^/on\t/'
            disabled_cards | sed 's/^/off\t/'
        } | awk -F '\t' -v numbers="$numbers" '
            BEGIN {
                n = split(numbers, lines, "\n")
                for (i = 1; i <= n; i++) { split(lines[i], f, "\t"); num[f[2]] = f[1] }
            }
            { printf "%s\t%s\n", ($2 in num ? num[$2] : 9999), $0 }
        ' | sort -t "$(printf '\t')" -k1,1n -k3,3 | cut -f2-
        ;;
    disable)
        name=${2:?usage: vpinos-sound-cards.sh disable <name>}
        desc=$(description_of "$name")
        if [ -z "$desc" ]; then
            echo "There is no sound card $name."
            exit 1
        fi
        if disabled_cards | cut -f1 | grep -qxF "$name"; then
            echo "$desc is already off."
            exit 0
        fi
        if [ "$(enabled_cards | grep -c .)" -le 1 ]; then
            echo "$desc is the only sound card left on, so it stays on."
            exit 3
        fi
        { disabled_cards; printf '%s\t%s\n' "$name" "$desc"; } | write_rules
        restart_wireplumber
        log "switched off $desc ($name)"
        echo "$desc is off."
        ;;
    enable)
        name=${2:?usage: vpinos-sound-cards.sh enable <name>}
        desc=$(description_of "$name")
        if ! disabled_cards | cut -f1 | grep -qxF "$name"; then
            echo "${desc:-$name} is already on."
            exit 0
        fi
        disabled_cards | awk -F '\t' -v n="$name" '$1 != n' | write_rules
        restart_wireplumber
        log "switched on $desc ($name)"
        echo "$desc is on."
        ;;
    *)
        echo "usage: vpinos-sound-cards.sh list|disable <name>|enable <name>" >&2
        exit 2
        ;;
esac
