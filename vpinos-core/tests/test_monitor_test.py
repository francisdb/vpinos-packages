"""Tests for src/usr/libexec/vpinos/vpinos-monitor-test. No display.

    cd vpinos-core && PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest discover -s tests
"""

import importlib.machinery
import importlib.util
import os
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "../src/usr/libexec/vpinos/vpinos-monitor-test")
loader = importlib.machinery.SourceFileLoader("monitor_test", SCRIPT)
mt = importlib.util.module_from_spec(importlib.util.spec_from_loader("monitor_test", loader))
loader.exec_module(mt)

CONF = """\
# workspace = 1, monitor:HDMI-A-1
workspace = 1, monitor:DP-2, default:true
workspace = 2, monitor:DP-1
workspace = 3, monitor:DP-3
workspace = 7, monitor:DP-4
windowrule {
    workspace = 3 silent
}
"""


def monitor(**changes):
    return {"name": "DP-2", "description": "XXX DP", "width": 3840, "height": 2160,
            "refreshRate": 119.999, "transform": 0, **changes}


class RolesTest(unittest.TestCase):
    def test_reads_the_saved_roles_only(self):
        self.assertEqual(mt.parse_roles(CONF), {"DP-2": "Table", "DP-1": "Backglass", "DP-3": "DMD"})

    def test_nothing_saved_yet(self):
        self.assertEqual(mt.parse_roles(""), {})


class DescribeTest(unittest.TestCase):
    def test_names_role_connector_monitor_and_mode(self):
        self.assertEqual(mt.describe(monitor(), {"DP-2": "Table"}),
                         ["Table", "DP-2", "XXX DP", "3840 x 2160 at 120.00 Hz"])

    def test_rotation(self):
        for transform, text in ((1, "90"), (2, "180"), (3, "270"), (5, "90")):
            self.assertTrue(mt.describe(monitor(transform=transform), {})[3].endswith(f", rotated {text} degrees"))
        self.assertNotIn("rotated", mt.describe(monitor(transform=4), {})[3])

    def test_no_role_and_no_description(self):
        self.assertEqual(mt.describe(monitor(description=""), {})[:3], ["No role", "DP-2", "Unknown monitor"])


if __name__ == "__main__":
    unittest.main()
