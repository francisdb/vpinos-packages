"""Tests for where VPX's Score View window goes (core 1.1.70): the
dmd-vpinball-screen windowrule's workspace in hyprland.conf, and the
ScoreViewOutput VPinOS Configuration writes. Uses the shipped default
hyprland.conf. No GPU or Hyprland needed.

    cd vpinos-core && PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest discover -s tests
"""

import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

from test_config_prerendered_frames import load_tool

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_CONF = os.path.join(HERE, "..", "src", "usr", "share", "vpinos", "defaults",
                            "etc", "vpinos", "hyprland.conf")


def rule_workspace(content, name):
    m = re.search(rf"name = {re.escape(name)}\n(.*?)\}}", content, re.DOTALL)
    return re.search(r"workspace = (\d+)", m.group(1)).group(1)


class ScoreViewRule(unittest.TestCase):
    def setUp(self):
        self.cfg = load_tool()
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.conf = os.path.join(self.tmp, "hyprland.conf")
        shutil.copy(DEFAULT_CONF, self.conf)
        self.cfg.HYPRLAND_CONF = self.conf

    def read(self):
        with open(self.conf) as f:
            return f.read()

    def test_default_sends_it_to_the_dmd_workspace(self):
        self.assertEqual(rule_workspace(self.read(), "dmd-vpinball-screen"), "3")

    def test_table_and_backglass_send_it_to_the_backglass_screen(self):
        self.assertTrue(self.cfg.save_scoreview_rule({"Table", "Backglass"}))
        content = self.read()
        self.assertEqual(rule_workspace(content, "dmd-vpinball-screen"), "2")
        self.assertIn("workspace = 2 silent", content)
        # The other two rules are untouched.
        self.assertEqual(rule_workspace(content, "bg-vpinball-screen"), "2")
        self.assertEqual(rule_workspace(content, "table-vpinball-screen"), "1")

    def test_a_dmd_screen_brings_it_back(self):
        self.cfg.save_scoreview_rule({"Table", "Backglass"})
        self.assertTrue(self.cfg.save_scoreview_rule({"Table", "Backglass", "DMD"}))
        self.assertEqual(rule_workspace(self.read(), "dmd-vpinball-screen"), "3")

    def test_table_only_keeps_the_default(self):
        self.assertFalse(self.cfg.save_scoreview_rule({"Table"}))
        self.assertEqual(rule_workspace(self.read(), "dmd-vpinball-screen"), "3")

    def test_unchanged_is_not_written(self):
        self.cfg.save_scoreview_rule({"Table", "Backglass"})
        self.assertFalse(self.cfg.save_scoreview_rule({"Table", "Backglass"}))

    def test_a_removed_rule_is_left_alone(self):
        content = "workspace = 3, monitor:HDMI-A-1\n"
        self.assertEqual(self.cfg.set_scoreview_rule(content, 2), content)

    def test_sync_flag_reads_the_saved_roles(self):
        # What the postinst runs: roles from the workspace block.
        content = self.read().replace(
            "# BEGIN vpinos-workspace-monitors\n",
            "# BEGIN vpinos-workspace-monitors\n"
            "workspace = 1, monitor:DP-1, default:true\nworkspace = 2, monitor:HDMI-A-1\n")
        with open(self.conf, "w") as f:
            f.write(content)
        code = (
            "import sys; sys.path.insert(0, %r); sys.argv = ['vpinos-config', '--sync-scoreview-rule']\n"
            "from test_config_prerendered_frames import load_tool\n"
            "cfg = load_tool(); cfg.HYPRLAND_CONF = %r; cfg.main()\n" % (HERE, self.conf))
        out = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("workspace 2", out.stdout)
        self.assertEqual(rule_workspace(self.read(), "dmd-vpinball-screen"), "2")


class ScoreViewOutput(unittest.TestCase):
    def setUp(self):
        self.cfg = load_tool()

    def test_on_with_a_dmd_screen(self):
        self.assertEqual(self.cfg.scoreview_output_for({"Table", "DMD"}, set()), 1)

    def test_table_and_backglass_keep_vpx_s_own(self):
        self.assertIsNone(self.cfg.scoreview_output_for({"Table", "Backglass"}, {"Table", "Backglass"}))
        self.assertIsNone(self.cfg.scoreview_output_for({"Table", "Backglass"}, set()))

    def test_off_right_after_the_dmd_screen_is_removed(self):
        self.assertEqual(
            self.cfg.scoreview_output_for({"Table", "Backglass"}, {"Table", "Backglass", "DMD"}), 0)

    def test_off_with_one_screen(self):
        self.assertEqual(self.cfg.scoreview_output_for({"Table"}, set()), 0)


if __name__ == "__main__":
    unittest.main()
