"""Tests for vpinos-config's monitor mode choice. No GPU or Hyprland needed.

    cd vpinos-core && PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest discover -s tests
"""

import importlib.machinery
import importlib.util
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, "..", "src", "usr", "bin", "vpinos-config")


def load_tool():
    sys.dont_write_bytecode = True
    loader = importlib.machinery.SourceFileLoader("vpinos_config_under_test", TOOL)
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


# A 4K panel whose EDID prefers 2560x1440@59.95 and offers 120Hz only at 4K.
MON = {
    "name": "DP-2",
    "width": 2560,
    "height": 1440,
    "refreshRate": 59.95100,
    "availableModes": [
        "2560x1440@59.95Hz",
        "3840x2160@120.00Hz",
        "3840x2160@60.00Hz",
        "1920x1080@60.00Hz",
        "1920x1080@59.94Hz",
        "1920x1080@60.00Hz",
    ],
}


class MonitorModes(unittest.TestCase):
    def setUp(self):
        self.cfg = load_tool()
        self.tmp = tempfile.mkdtemp()
        self.cfg.HYPRLAND_CONF = os.path.join(self.tmp, "hyprland.conf")

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_offers_every_resolution_largest_and_fastest_first(self):
        self.assertEqual(
            self.cfg.modes_for(MON),
            [
                "3840x2160@120.00",
                "3840x2160@60.00",
                "2560x1440@59.95",
                "1920x1080@60.00",
                "1920x1080@59.94",
            ],
        )

    def test_current_mode_matches_an_offered_mode(self):
        self.assertIn(self.cfg.current_mode_of(MON), self.cfg.modes_for(MON))

    def test_without_available_modes_offers_the_current_one(self):
        mon = {k: v for k, v in MON.items() if k != "availableModes"}
        self.assertEqual(self.cfg.modes_for(mon), ["2560x1440@59.95"])

    def test_saved_mode_line_reads_back(self):
        lines = self.cfg.build_monitor_mode_lines([MON], {"DP-2": "3840x2160@120.00"})
        self.assertEqual(lines, ["monitor = DP-2, 3840x2160@120.00, auto, 1"])
        with open(self.cfg.HYPRLAND_CONF, "w") as f:
            f.write(f"{self.cfg.MODE_BEGIN_MARKER}\n{lines[0]}\n{self.cfg.MODE_END_MARKER}\n")
        self.assertEqual(self.cfg.parse_existing_modes()["DP-2"]["mode"], "3840x2160@120.00")

    def test_preferred_reads_back(self):
        with open(self.cfg.HYPRLAND_CONF, "w") as f:
            f.write(
                f"{self.cfg.MODE_BEGIN_MARKER}\nmonitor = DP-2, preferred, auto, 1\n"
                f"{self.cfg.MODE_END_MARKER}\n"
            )
        self.assertEqual(self.cfg.parse_existing_modes()["DP-2"]["mode"], self.cfg.PREFERRED_RATE)


if __name__ == "__main__":
    unittest.main()
