"""Tests for src/usr/libexec/vpinos/vpinos-sound-cards.sh, with a fake
wpctl: no PipeWire.

    cd vpinos-core && PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest discover -s tests
"""

import os
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "../src/usr/libexec/vpinos/vpinos-sound-cards.sh")

# Three cards, 51 HDMI, 52 USB and 53 a microphone without outputs, and
# a virtual output, 70. A card in the rules file is gone, as with
# WirePlumber. $HOME/profile.<card> is a card's active profile, whose
# sink has its own id and name. The default sink's id is kept in
# $HOME/default, and the name of the chosen one in $HOME/chosen.
WPCTL = r"""#!/bin/sh
rules="$HOME/.config/wireplumber/wireplumber.conf.d/90-vpinos-disabled-cards.conf"
off() { grep -q "\"alsa_card.$1\"" "$rules" 2>/dev/null; }
sink() {
    off "$1" && return
    case "$1:$(cat "$HOME/profile.$1")" in
        hdmi:output:stereo) echo 61 ;;
        usb:output:stereo+input:mono) echo 64 ;;
        usb:output:surround-71) echo 62 ;;
    esac
}
case "$1" in
    status)
        echo "PipeWire 'pipewire-0'"
        echo "Audio"
        echo " |- Devices:"
        off hdmi || echo " |      51. HDMI Audio    [alsa]"
        off usb || echo " |      52. USB Sound    [alsa]"
        off mic || echo " |      53. Microphone    [alsa]"
        echo " |- Sinks:"
        for id in $(sink hdmi) $(sink usb); do echo " |      $id. Some Sink [vol: 0.80]"; done
        echo " |      70. Virtual [vol: 1.00]"
        echo " |- Sources:"
        echo " |      63. Microphone Mono [vol: 1.00]"
        echo "Video"
        echo "Settings"
        echo " |- Default Configured Devices:"
        [ -s "$HOME/chosen" ] && echo "         0. Audio/Sink    $(cat "$HOME/chosen")"
        echo "         1. Audio/Source  mic.mono"
        ;;
    inspect)
        id=$2
        [ "$id" = @DEFAULT_AUDIO_SINK@ ] && id=$(cat "$HOME/default")
        card() {
            echo "  * device.api = \"alsa\""
            echo "  * device.description = \"$2\""
            echo "  * device.name = \"alsa_card.$1\""
        }
        node() { echo "  * device.id = \"$1\""; echo "  * node.name = \"$2\""; }
        case "$id" in
            51) card hdmi "HDMI Audio" ;;
            52) card usb "USB Sound" ;;
            53) card mic Microphone ;;
            61) node 51 hdmi.stereo ;;
            62) node 52 usb.surround-71 ;;
            64) node 52 usb.stereo ;;
            70) echo '  * node.name = "virtual"' ;;
            *) exit 1 ;;
        esac
        ;;
    set-default)
        echo "$2" >"$HOME/default"
        "$0" inspect "$2" | sed -n 's/.*node.name = "\(.*\)"/\1/p' >"$HOME/chosen"
        ;;
esac
"""

PACTL = r"""#!/bin/sh
rules="$HOME/.config/wireplumber/wireplumber.conf.d/90-vpinos-disabled-cards.conf"
if [ "$1" = set-card-profile ]; then
    echo "$3" >"$HOME/profile.${2#alsa_card.}"
    # Its old sink is gone, so another one is the default for now.
    [ "$(wpctl inspect @DEFAULT_AUDIO_SINK@ | grep -c 'device.id = "52"')" = 1 ] && echo 70 >"$HOME/default"
    exit 0
fi
card() {
    grep -q "\"alsa_card.$1\"" "$rules" 2>/dev/null && return
    printf 'Card #5\n\tName: alsa_card.%s\n\tDriver: alsa\n\tProperties:\n\t\tdevice.api = "alsa"\n\tProfiles:\n' "$1"
    printf '\t\toff: Off (sinks: 0, sources: 0, priority: 0, available: yes)\n'
    cat
    printf '\tActive Profile: %s\n\tPorts:\n\t\tx: X (type: Mic, priority: 1)\n\n' "$(cat "$HOME/profile.$1")"
}
card hdmi <<END
		output:stereo: Digital Stereo (HDMI) Output (sinks: 1, sources: 0, priority: 1, available: no)
END
card usb <<END
		output:stereo+input:mono: Analog Stereo Output + Mono Input (sinks: 1, sources: 1, priority: 2, available: yes)
		output:surround-71: Analog Surround 7.1 Output (sinks: 1, sources: 0, priority: 1, available: yes)
		input:mono: Mono Input (sinks: 0, sources: 1, priority: 1, available: yes)
END
card mic <<END
		input:mono: Mono Input (sinks: 0, sources: 1, priority: 1, available: yes)
END
"""


class SoundCardsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = tmp.name
        self.bin = os.path.join(self.home, "bin")
        os.mkdir(self.bin)
        for name, text in {"wpctl": WPCTL, "pactl": PACTL, "systemctl": "#!/bin/sh\n", "udevadm": "#!/bin/sh\n",
                           "sleep": "#!/bin/sh\n"}.items():
            path = os.path.join(self.bin, name)
            with open(path, "w") as f:
                f.write(text)
            os.chmod(path, 0o755)
        self.set_default_sink(62)
        self.choose("usb.surround-71")
        self.set_profile("hdmi", "output:stereo")
        self.set_profile("usb", "output:surround-71")
        self.set_profile("mic", "input:mono")

    def set_profile(self, card, profile):
        with open(os.path.join(self.home, f"profile.{card}"), "w") as f:
            f.write(profile)

    def choose(self, node_name):
        with open(os.path.join(self.home, "chosen"), "w") as f:
            f.write(node_name)

    def set_default_sink(self, sink):
        with open(os.path.join(self.home, "default"), "w") as f:
            f.write(f"{sink}\n")

    def run_script(self, *args):
        env = {**os.environ, "HOME": self.home, "PATH": f"{self.bin}:{os.environ['PATH']}"}
        proc = subprocess.run(["sh", SCRIPT, *args], env=env, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, text=True, check=False)
        return proc.returncode, proc.stdout.rstrip("\n")

    def states(self):
        rows = [line.split("\t") for line in self.run_script("list")[1].splitlines()]
        return {row[1].removeprefix("alsa_card."): row[0] for row in rows}

    def setups(self):
        rows = [line.split("\t") for line in self.run_script("list")[1].splitlines()]
        return {row[1].removeprefix("alsa_card."): tuple(row[3:]) for row in rows}

    def test_lists_the_default_card(self):
        self.assertEqual(self.states(), {"hdmi": "on", "usb": "default", "mic": "on"})

    def test_no_card_is_the_default_when_a_virtual_output_is(self):
        self.set_default_sink(70)
        self.assertEqual(self.states(), {"hdmi": "on", "usb": "on", "mic": "on"})

    def test_default_moves_to_another_card(self):
        self.assertEqual(self.run_script("default", "alsa_card.hdmi"), (0, "HDMI Audio is the default."))
        self.assertEqual(self.states(), {"hdmi": "default", "usb": "on", "mic": "on"})

    def test_default_card_is_not_switched_off(self):
        code, text = self.run_script("disable", "alsa_card.usb")
        self.assertEqual(code, 3)
        self.assertIn("Make another card the default first", text)
        self.assertEqual(self.states()["usb"], "default")

    def test_other_cards_switch_off_and_on(self):
        self.assertEqual(self.run_script("disable", "alsa_card.hdmi"), (0, "HDMI Audio is off."))
        self.assertEqual(self.states(), {"hdmi": "off", "usb": "default", "mic": "on"})
        self.assertEqual(self.run_script("enable", "alsa_card.hdmi"), (0, "HDMI Audio is on."))
        self.assertEqual(self.states(), {"hdmi": "on", "usb": "default", "mic": "on"})

    def test_a_card_that_is_off_is_switched_on_first(self):
        self.run_script("disable", "alsa_card.hdmi")
        self.assertEqual(self.run_script("default", "alsa_card.hdmi"),
                         (0, "HDMI Audio is on, and the default."))
        self.assertEqual(self.states(), {"hdmi": "default", "usb": "on", "mic": "on"})

    def test_a_card_that_cannot_play_is_refused(self):
        code, text = self.run_script("default", "alsa_card.mic")
        self.assertEqual((code, text), (3, "Microphone can't play sound, so it can't be the default."))
        self.assertEqual(self.states()["usb"], "default")

    def test_lists_the_speaker_setups(self):
        self.assertEqual(self.setups(), {"hdmi": ("Digital Stereo (HDMI)", "1"),
                                         "usb": ("Analog Surround 7.1", "2"), "mic": ("", "0")})
        self.assertEqual(self.run_script("setups", "alsa_card.usb")[1].splitlines(),
                         ["\tyes\toutput:stereo+input:mono\tAnalog Stereo Output + Mono Input",
                          "*\tyes\toutput:surround-71\tAnalog Surround 7.1 Output"])
        self.assertEqual(self.run_script("setups", "alsa_card.hdmi")[1].split("\t")[1], "no")

    def test_the_default_card_stays_it_on_another_setup(self):
        self.assertEqual(self.run_script("setup", "alsa_card.usb", "output:stereo+input:mono"),
                         (0, "USB Sound is set to Analog Stereo Output + Mono Input."))
        self.assertEqual(self.states()["usb"], "default")
        self.assertEqual(self.setups()["usb"][0], "Analog Stereo")

    def test_a_setup_does_not_make_another_card_the_default(self):
        self.set_default_sink(61)
        self.choose("hdmi.stereo")
        self.run_script("setup", "alsa_card.usb", "output:stereo+input:mono")
        self.assertEqual(self.states(), {"hdmi": "default", "usb": "on", "mic": "on"})

    def test_a_setup_without_an_output_is_refused(self):
        self.assertEqual(self.run_script("setup", "alsa_card.usb", "input:mono")[0], 1)
        self.assertEqual(self.setups()["usb"][0], "Analog Surround 7.1")

    def test_default_takes_the_only_setup(self):
        self.set_profile("hdmi", "off")
        self.assertEqual(self.setups()["hdmi"], ("", "1"))
        self.assertEqual(self.run_script("default", "alsa_card.hdmi"), (0, "HDMI Audio is the default."))
        self.assertEqual(self.setups()["hdmi"][0], "Digital Stereo (HDMI)")

    def test_default_asks_for_a_setup_when_there_are_several(self):
        self.set_default_sink(61)
        self.choose("hdmi.stereo")
        self.set_profile("usb", "input:mono")
        self.assertEqual(self.run_script("default", "alsa_card.usb")[0], 4)
        self.assertEqual(self.states()["hdmi"], "default")
        self.assertEqual(self.run_script("default", "alsa_card.usb", "output:surround-71"),
                         (0, "USB Sound is the default."))
        self.assertEqual(self.states()["usb"], "default")

    def test_a_stand_in_can_be_made_the_default(self):
        self.set_default_sink(61)  # the chosen USB card is unplugged
        self.assertEqual(self.states()["hdmi"], "fallback")
        self.assertEqual(self.run_script("default", "alsa_card.hdmi"), (0, "HDMI Audio is the default."))
        self.assertEqual(self.states()["hdmi"], "default")

    def test_a_stand_in_can_be_switched_off(self):
        self.set_default_sink(61)
        self.assertEqual(self.run_script("disable", "alsa_card.hdmi"), (0, "HDMI Audio is off."))

    def test_the_automatic_pick_is_a_stand_in(self):
        self.choose("")
        self.assertEqual(self.states()["usb"], "fallback")

    def test_unknown_card(self):
        self.assertEqual(self.run_script("default", "alsa_card.gone")[0], 1)


if __name__ == "__main__":
    unittest.main()
