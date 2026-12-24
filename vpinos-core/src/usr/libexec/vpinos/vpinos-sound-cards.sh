#!/bin/sh
# Setup/Configuration > VPinOS > Sound Cards: picks the default sound
# card and each card's speaker setup (its PipeWire profile: stereo,
# 7.1...), and switches whole sound cards off and on, such as a graphics card's HDMI audio nobody plays
# through. A disabled card is gone for PipeWire and so for everything
# that plays sound (VPinball, VPinFE): no device, no output to pick.
#
#   vpinos-sound-cards.sh list               state (default, fallback, on or
#                                            off), name, description, speaker
#                                            setup (empty: none) and number of
#                                            setups it has (0: it can't play)
#                                            per card, in ALSA card order
#   vpinos-sound-cards.sh disable <name>     switch a card off
#   vpinos-sound-cards.sh enable <name>      switch it back on
#   vpinos-sound-cards.sh setups <name>      its speaker setups: * for the
#                                            current one, connected (yes or no),
#                                            profile, description
#   vpinos-sound-cards.sh setup <name> <profile>
#                                            pick its speaker setup
#   vpinos-sound-cards.sh default <name> [<profile>]
#                                            make it the default, switching it
#                                            on first if it is off, with that
#                                            speaker setup. Exit 4: it has none
#                                            yet and there are several to pick
#                                            from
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
# The default card is the one whose output (sink) was chosen as
# PipeWire's default. WirePlumber saves that choice by name, so it holds
# after a reboot. It is only ever moved to another card: the default
# card can't be switched off. While the chosen output isn't there (its
# card is unplugged), or when none was ever chosen, WirePlumber picks
# another one itself: that card's state is fallback, and it can be made
# the default or switched off like any other.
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

# A property of a PipeWire object: prop <key> <id>.
prop() {
    wpctl inspect "$2" 2>/dev/null | awk -v key="$1" '
        { line = $0; sub(/^[ *]*/, "", line) }
        index(line, key " = ") == 1 {
            sub(/^[^=]*= *"?/, "", line); sub(/"$/, "", line)
            print line
            exit
        }
    '
}

# The name of the card a sink plays to; none for a sink without a card,
# such as a virtual or network one.
card_of_sink() {
    device=$(prop device.id "$1")
    [ -z "$device" ] || prop device.name "$device"
}

# default or fallback, and the name of the card that is PipeWire's
# default now: default when its output is the one that was chosen.
current_default() {
    card=$(card_of_sink @DEFAULT_AUDIO_SINK@)
    [ -n "$card" ] || return 0
    chosen=$(wpctl status 2>/dev/null | awk '
        /Default Configured Devices:/ { configured=1; next }
        configured && $2 == "Audio/Sink" { print $3; exit }
    ')
    if [ "$(prop node.name @DEFAULT_AUDIO_SINK@)" = "$chosen" ]; then
        printf 'default\t%s\n' "$card"
    else
        printf 'fallback\t%s\n' "$card"
    fi
}

is_default() {
    [ "$(current_default)" = "$(printf 'default\t%s' "$1")" ]
}

# id<TAB>node.name of each sink of a card. A card has none on a profile
# without outputs.
sinks_of_card() {
    wpctl status 2>/dev/null | awk '
        /^Audio/ { audio=1; next }
        audio && /^[^ ]/ { audio=0 }
        audio && /Sinks:/ { sinks=1; next }
        audio && /(Devices|Sources|Filters|Streams):/ { sinks=0 }
        audio && sinks && match($0, /[0-9]+\./) { print substr($0, RSTART, RLENGTH-1) }
    ' | while read -r id; do
        if [ "$(card_of_sink "$id")" = "$1" ]; then
            printf '%s\t%s\n' "$id" "$(prop node.name "$id")"
        fi
    done
}

# The profiles with an output of every card that is on: card, * for the
# active one, connected (yes or no), profile, description. A card
# without any has one line, with just its name.
card_setups() {
    LC_ALL=C pactl list cards 2>/dev/null | awk '
        function flush(    i) {
            if (card != "" && n == 0) print card
            for (i = 1; i <= n; i++)
                printf "%s\t%s\t%s\t%s\t%s\n", card, (name[i] == active ? "*" : ""), connected[i], name[i], desc[i]
            card = active = ""; n = profiles = 0
        }
        /^Card #/               { flush(); next }
        /^\tName: /             { card = substr($0, 8); next }
        /^\tProfiles:/          { profiles = 1; next }
        /^\tActive Profile: /   { active = substr($0, 18); profiles = 0; next }
        /^\t[^\t]/              { profiles = 0; next }
        profiles && match($0, / \(sinks: [1-9][0-9]*, /) {
            line = substr($0, 3, RSTART - 3)
            i = index(line, ": ")
            n++
            name[n] = substr(line, 1, i - 1)
            desc[n] = substr(line, i + 2)
            connected[n] = ($0 ~ /available: no\)/ ? "no" : "yes")
        }
        END { flush() }
    '
}

setups_of_card() {
    card_setups | awk -F '\t' -v OFS='\t' -v card="$1" '$1 == card && NF > 1 { print $2, $3, $4, $5 }'
}

# Switches a card to a profile, and leaves the id of the sink that
# gives it in $sink: set_profile <name> <profile>. pactl, not wpctl:
# WirePlumber only remembers a profile set through pactl (see
# apply_audio in vpinos-config).
set_profile() {
    before=$(sinks_of_card "$1")
    if ! setups_of_card "$1" | awk -F '\t' -v p="$2" '$1 == "*" && $3 == p { found=1 } END { exit !found }'; then
        pactl set-card-profile "$1" "$2" || return 1
        # The new sink replaces the old one a moment later.
        i=0
        while [ $i -lt 20 ]; do
            now=$(sinks_of_card "$1")
            [ -n "$now" ] && [ "$now" != "$before" ] && break
            sleep 0.25
            i=$((i + 1))
        done
    fi
    sink=$(sinks_of_card "$1" | head -n 1 | cut -f1)
    [ -n "$sink" ]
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
        current=$(current_default)
        setups=$(card_setups)
        {
            enabled_cards | sed 's/^/on\t/'
            disabled_cards | sed 's/^/off\t/'
        } | awk -F '\t' -v OFS='\t' -v numbers="$numbers" -v current="$current" -v setups="$setups" '
            BEGIN {
                split(current, cur, "\t")
                n = split(numbers, lines, "\n")
                for (i = 1; i <= n; i++) { split(lines[i], f, "\t"); num[f[2]] = f[1] }
                n = split(setups, lines, "\n")
                for (i = 1; i <= n; i++) {
                    fields = split(lines[i], f, "\t")
                    count[f[1]] += (fields > 1)
                    if (f[2] == "*") {
                        # Short, as the row is: what it plays, without
                        # what it records.
                        sub(/ Output.*/, "", f[5]); sub(/ Duplex$/, "", f[5])
                        setup[f[1]] = f[5]
                    }
                }
            }
            $1 == "on" && $2 == cur[2] { $1 = cur[1] }
            { printf "%s\t%s\t%s\t%s\n", ($2 in num ? num[$2] : 9999), $0, setup[$2], count[$2] }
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
        if is_default "$name"; then
            echo "$desc is the default sound card, so it stays on. Make another card the default first."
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
    setups)
        setups_of_card "${2:?usage: vpinos-sound-cards.sh setups <name>}"
        ;;
    setup)
        name=${2:?usage: vpinos-sound-cards.sh setup <name> <profile>}
        profile=${3:?usage: vpinos-sound-cards.sh setup <name> <profile>}
        desc=$(description_of "$name")
        setup=$(setups_of_card "$name" | awk -F '\t' -v p="$profile" '$3 == p { print $4; exit }')
        if [ -z "$setup" ]; then
            echo "${desc:-$name} has no speaker setup $profile."
            exit 1
        fi
        # The default is an output by name, which comes from the
        # profile: the card's new output has to be made it again.
        was_default=
        is_default "$name" && was_default=1
        if ! set_profile "$name" "$profile" || { [ -n "$was_default" ] && ! wpctl set-default "$sink"; }; then
            log "setting $desc ($name) to $setup failed"
            echo "Setting $desc to $setup failed."
            exit 1
        fi
        log "set $desc ($name) to $setup"
        echo "$desc is set to $setup."
        ;;
    default)
        name=${2:?usage: vpinos-sound-cards.sh default <name> [<profile>]}
        profile=$3
        desc=$(description_of "$name")
        if [ -z "$desc" ]; then
            echo "There is no sound card $name."
            exit 1
        fi
        if [ -z "$profile" ] && is_default "$name"; then
            echo "$desc is already the default."
            exit 0
        fi
        switched_on=
        tries=1
        if disabled_cards | cut -f1 | grep -qxF "$name"; then
            "$0" enable "$name" >/dev/null || exit 1
            switched_on=1
            # Its output shows up a moment after the card.
            tries=20
        fi
        sink=
        if [ -z "$profile" ]; then
            while :; do
                sink=$(sinks_of_card "$name" | head -n 1 | cut -f1)
                tries=$((tries - 1))
                [ -z "$sink" ] && [ "$tries" -gt 0 ] || break
                sleep 0.25
            done
            if [ -z "$sink" ]; then
                setups=$(setups_of_card "$name")
                case "$(printf '%s' "$setups" | grep -c .)" in
                    0)
                        echo "$desc ${switched_on:+is on, but }can't play sound, so it can't be the default."
                        exit 3
                        ;;
                    1) profile=$(printf '%s' "$setups" | cut -f3) ;;
                    *)
                        echo "$desc ${switched_on:+is on, but }has no speaker setup yet. Pick one first."
                        exit 4
                        ;;
                esac
            fi
        fi
        if { [ -n "$profile" ] && ! set_profile "$name" "$profile"; } || ! wpctl set-default "$sink"; then
            log "making $desc ($name) the default failed"
            echo "Making $desc the default failed."
            exit 1
        fi
        log "made $desc ($name) the default${profile:+, on $profile}"
        echo "$desc is ${switched_on:+on, and }the default."
        ;;
    *)
        echo "usage: vpinos-sound-cards.sh list|disable <name>|enable <name>|setups <name>|setup <name> <profile>|default <name> [<profile>]" >&2
        exit 2
        ;;
esac
