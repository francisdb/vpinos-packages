"""Tests for vpinos-config's VPX display ids: PlayfieldDisplay,
BackglassDisplay and ScoreViewDisplay from `wayland-info -i output`
(core 1.1.64). wayland_info_output.txt is a real Hyprland capture (three
monitors, wl_output v4). No GPU or Hyprland needed.

    cd vpinos-core && PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest discover -s tests
"""

import os
import shutil
import tempfile
import unittest
from unittest import mock

from test_config_prerendered_frames import load_tool

HERE = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(HERE, "wayland_info_output.txt")) as f:
    WAYLAND_INFO = f.read()

LG = "LG Electronics LG HDR 4K 0x00025EAC (DP-2) [0, 0]"
ANCOR = "Ancor Communications Inc VS278 G7LMQS077266 (DP-3) [3840, 0]"
HDMI = "Audio Processing Technology  Ltd HDMI  (HDMI-A-1) [5760, 0]"

# The three keys blank, as VPX writes them, and a Priority.PUP in two
# sections to show each key lands in its own section only.
VPX_INI = (
    "[Player]\nBGSet = 1\nPlayfieldDisplay = \n\n"
    "[Backglass]\nBackglassOutput = 1\nBackglassDisplay = \nPriority.PUP = \n\n"
    "[ScoreView]\nScoreViewOutput = 1\nScoreViewDisplay = \nPriority.PUP = 3\n"
)


def ini_value(content, section, key):
    current = None
    for line in content.splitlines():
        if line.startswith("["):
            current = line.strip("[]")
        elif current == section and line.split("=", 1)[0].strip() == key:
            return line.split("=", 1)[1].strip()
    return None


class ParseWaylandInfo(unittest.TestCase):
    def setUp(self):
        self.cfg = load_tool()

    def test_ids_are_the_sdl_name_and_logical_position(self):
        self.assertEqual(self.cfg.vpx_display_ids_from(WAYLAND_INFO),
                         {"DP-2": LG, "DP-3": ANCOR, "HDMI-A-1": HDMI})

    def test_wl_output_v4_uses_the_wl_output_description(self):
        text = WAYLAND_INFO.replace(
            "description: 'LG Electronics LG HDR 4K 0x00025EAC (DP-2)'", "description: 'xdg only'")
        self.assertEqual(self.cfg.vpx_display_ids_from(text)["DP-2"], LG)

    def test_older_wl_output_uses_the_xdg_output_description(self):
        text = WAYLAND_INFO.replace("version:  4, name: 112", "version:  3, name: 112").replace(
            "description: 'LG Electronics LG HDR 4K 0x00025EAC (DP-2)'", "description: 'xdg name'")
        self.assertEqual(self.cfg.vpx_display_ids_from(text)["DP-2"], "xdg name [0, 0]")

    def test_model_when_there_is_no_description(self):
        text = "\n".join(l for l in WAYLAND_INFO.splitlines() if "description:" not in l)
        self.assertEqual(self.cfg.vpx_display_ids_from(text)["DP-3"], "VS278 [3840, 0]")

    def test_no_monitors(self):
        self.assertEqual(self.cfg.vpx_display_ids_from("interface: 'wl_seat', version: 8, name: 3\n"), {})

    def test_read_fails_cleanly_without_wayland_info(self):
        with mock.patch.object(self.cfg.subprocess, "run", side_effect=FileNotFoundError):
            with self.assertRaisesRegex(RuntimeError, "not installed"):
                self.cfg.read_vpx_display_ids()


class SaveDisplayIds(unittest.TestCase):
    def setUp(self):
        self.cfg = load_tool()
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.cfg.VPX_INI_PATH = os.path.join(self.tmp, "VPinballX.ini")
        self.ids = self.cfg.vpx_display_ids_from(WAYLAND_INFO)

    def save(self, role_to_monitor, ini=VPX_INI):
        with open(self.cfg.VPX_INI_PATH, "w") as f:
            f.write(ini)
        values, missing = self.cfg.vpx_display_values(role_to_monitor, self.ids)
        self.cfg.save_vpx_display_ids(values)
        with open(self.cfg.VPX_INI_PATH) as f:
            return f.read(), missing

    def test_each_role_gets_its_monitor_in_its_own_section(self):
        content, missing = self.save({"Table": "DP-2", "Backglass": "DP-3", "DMD": "HDMI-A-1"})
        self.assertEqual(missing, [])
        self.assertEqual(ini_value(content, "Player", "PlayfieldDisplay"), LG)
        self.assertEqual(ini_value(content, "Backglass", "BackglassDisplay"), ANCOR)
        self.assertEqual(ini_value(content, "ScoreView", "ScoreViewDisplay"), HDMI)
        self.assertEqual(ini_value(content, "ScoreView", "Priority.PUP"), "3")

    def test_an_unassigned_role_is_blanked(self):
        old = VPX_INI.replace("BackglassDisplay = ", "BackglassDisplay = Old Screen [1, 2]")
        content, _ = self.save({"Table": "DP-2", "DMD": "HDMI-A-1"}, old)
        self.assertEqual(ini_value(content, "Backglass", "BackglassDisplay"), "")
        self.assertEqual(ini_value(content, "Player", "PlayfieldDisplay"), LG)

    def test_scoreview_follows_the_backglass_screen_without_a_dmd_screen(self):
        old = VPX_INI.replace("ScoreViewDisplay = ", "ScoreViewDisplay = Old Screen [1, 2]")
        content, missing = self.save({"Table": "DP-2", "Backglass": "DP-3"}, old)
        self.assertEqual(missing, [])
        self.assertEqual(ini_value(content, "ScoreView", "ScoreViewDisplay"), ANCOR)
        self.assertEqual(ini_value(content, "Backglass", "BackglassDisplay"), ANCOR)

    def test_table_only_blanks_scoreview(self):
        old = VPX_INI.replace("ScoreViewDisplay = ", "ScoreViewDisplay = Old Screen [1, 2]")
        content, _ = self.save({"Table": "DP-2"}, old)
        self.assertEqual(ini_value(content, "ScoreView", "ScoreViewDisplay"), "")

    def test_a_missing_backglass_monitor_is_reported_once(self):
        _, missing = self.save({"Table": "DP-2", "Backglass": "DP-9"})
        self.assertEqual(missing, ["DP-9"])

    def test_a_monitor_wayland_info_doesnt_list_is_kept_and_reported(self):
        old = VPX_INI.replace("BackglassDisplay = ", "BackglassDisplay = Kept [1, 2]")
        content, missing = self.save({"Table": "DP-2", "Backglass": "DP-9"}, old)
        self.assertEqual(missing, ["DP-9"])
        self.assertEqual(ini_value(content, "Backglass", "BackglassDisplay"), "Kept [1, 2]")

    def test_missing_keys_are_added_to_their_section(self):
        content, _ = self.save({"Table": "DP-2", "DMD": "HDMI-A-1"},
                               "[Player]\nBGSet = 1\n\n[Backglass]\nBackglassOutput = 0\n\n[ScoreView]\nScoreViewOutput = 1\n")
        self.assertEqual(ini_value(content, "Player", "PlayfieldDisplay"), LG)
        self.assertEqual(ini_value(content, "Backglass", "BackglassDisplay"), "")
        self.assertEqual(ini_value(content, "ScoreView", "ScoreViewDisplay"), HDMI)


if __name__ == "__main__":
    unittest.main()
