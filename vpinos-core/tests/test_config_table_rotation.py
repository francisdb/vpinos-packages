"""Tests for vpinos-config's Table Screen Rotation scope. No GPU or Hyprland needed.

    cd vpinos-core && PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest discover -s tests
"""

import importlib.machinery
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, "..", "src", "usr", "bin", "vpinos-config")
LAUNCH = os.path.join(HERE, "..", "src", "usr", "bin", "vpinos-launch")


def load_tool():
    sys.dont_write_bytecode = True
    loader = importlib.machinery.SourceFileLoader("vpinos_config_under_test", TOOL)
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


LINE = "monitor = DP-2, 3840x2160@120.00, auto, 1"


class TableRotationScope(unittest.TestCase):
    def setUp(self):
        self.cfg = load_tool()
        self.tmp = tempfile.mkdtemp()
        self.cfg.TABLE_ROTATION_CONF = os.path.join(self.tmp, "table-rotation.conf")
        self.cfg.VPINFE_JSON_PATH = os.path.join(self.tmp, "vpinfe.json")

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_default_scope_is_all(self):
        self.assertEqual(self.cfg.parse_table_rotation_scope(), "all")

    def test_rotation_saved_before_the_choice_existed_stays_others(self):
        self.cfg.save_table_rotation(LINE, 3)
        self.assertEqual(self.cfg.parse_table_rotation_scope(), "others")

    def test_all_reads_back_and_keeps_the_monitor_line(self):
        self.cfg.save_table_rotation(LINE, 3, "all")
        self.assertEqual(self.cfg.parse_table_rotation_scope(), "all")
        self.assertEqual(self.cfg.read_table_rotation_lines(), [LINE[len("monitor = "):] + ", transform, 3"])
        self.assertEqual(self.cfg.parse_table_rotation(), 3)

    def test_no_rotation_writes_no_scope(self):
        self.cfg.save_table_rotation(LINE, 0, "all")
        self.assertEqual(self.cfg.read_table_rotation_lines(), [])
        self.assertEqual(self.cfg.parse_table_rotation_scope(), "all")

    def test_vpinfe_playfield_set_to_portrait_without_rotation(self):
        data = {"settings": {"windows": {"playfield": {"screen_id": 1, "orientation": "landscape", "rotation": "270"}}}}
        with open(self.cfg.VPINFE_JSON_PATH, "w") as f:
            json.dump(data, f)
        self.cfg.save_vpinfe_portrait()
        with open(self.cfg.VPINFE_JSON_PATH) as f:
            self.assertEqual(
                json.load(f)["settings"]["windows"]["playfield"],
                {"screen_id": 1, "orientation": "portrait", "rotation": "0"},
            )

    def test_launcher_matches_the_saved_scope(self):
        # The same grep vpinos-launch runs for VPinball and VPinFE.
        pattern = "^[[:space:]]*apply_to[[:space:]]*=[[:space:]]*all[[:space:]]*$"
        with open(LAUNCH) as f:
            self.assertIn(pattern, f.read())
        for scope, expected in (("all", 0), ("others", 1)):
            self.cfg.save_table_rotation(LINE, 3, scope)
            rc = subprocess.run(["grep", "-qE", pattern, self.cfg.TABLE_ROTATION_CONF]).returncode
            self.assertEqual(rc, expected, scope)


if __name__ == "__main__":
    unittest.main()
