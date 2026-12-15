"""Tests for vpinos-config's MaxPrerenderedFrames default (2 on AMD/NVK,
once). No GPU or Hyprland needed.

    cd vpinos-core && PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest discover -s tests
"""

import importlib.machinery
import importlib.util
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, "..", "src", "usr", "bin", "vpinos-config")


def load_tool():
    sys.dont_write_bytecode = True
    loader = importlib.machinery.SourceFileLoader("vpinos_config_under_test", TOOL)
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


INI = "[Player]\nSyncMode = 3\nMaxPrerenderedFrames = {}\nMaxFramerate = -1\n"


class MaxPrerenderedFramesDefault(unittest.TestCase):
    def setUp(self):
        self.cfg = load_tool()
        self.tmp = tempfile.mkdtemp()
        self.ini = os.path.join(self.tmp, "VPinballX.ini")
        self.stamp = os.path.join(self.tmp, "state", "vpinos", "max-prerendered-frames-set")
        self.cfg.VPX_INI_PATH = self.ini
        self.cfg.MAX_PRERENDERED_FRAMES_STAMP = self.stamp
        self.drivers = {"amdgpu"}
        patcher = mock.patch.object(self.cfg, "gpu_kernel_drivers", lambda: set(self.drivers))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(shutil.rmtree, self.tmp)

    def write_ini(self, value):
        with open(self.ini, "w") as f:
            f.write(INI.format(value))

    def ini_value(self):
        with open(self.ini) as f:
            for line in f:
                if line.startswith("MaxPrerenderedFrames"):
                    return line.split("=", 1)[1].strip()
        return None

    def save(self, value):
        self.cfg.save_vpinball_settings("Desktop", {}, max_prerendered_frames=value)

    def test_blank_on_amd_shows_2_and_save_writes_it(self):
        self.write_ini("")
        self.assertEqual(self.cfg.parse_existing_max_prerendered_frames(), "2")
        self.save(self.cfg.parse_existing_max_prerendered_frames())
        self.assertEqual(self.ini_value(), "2")
        self.assertTrue(os.path.exists(self.stamp))

    def test_blank_on_nvk(self):
        self.drivers = {"nouveau"}
        self.write_ini("")
        self.assertEqual(self.cfg.parse_existing_max_prerendered_frames(), "2")

    def test_missing_key_counts_as_blank(self):
        with open(self.ini, "w") as f:
            f.write("[Player]\nSyncMode = 3\n")
        self.assertEqual(self.cfg.parse_existing_max_prerendered_frames(), "2")

    def test_existing_value_is_kept(self):
        for value in ("1", "3"):
            self.write_ini(value)
            self.assertEqual(self.cfg.parse_existing_max_prerendered_frames(), value)

    def test_other_drivers_keep_1(self):
        for drivers in ({"nvidia"}, {"i915"}, {"xe"}, set(), {"amdgpu", "nvidia"}):
            self.drivers = drivers
            self.write_ini("")
            self.assertEqual(self.cfg.parse_existing_max_prerendered_frames(), "1", drivers)

    def test_never_again_after_a_save(self):
        self.write_ini("")
        self.save("1")                       # the user picked 1
        self.assertEqual(self.ini_value(), "1")
        self.write_ini("")                   # blanked by hand later
        self.assertEqual(self.cfg.parse_existing_max_prerendered_frames(), "1")

    def test_no_ini_yet(self):
        self.assertEqual(self.cfg.parse_existing_max_prerendered_frames(), "2")

    def test_stamp_failure_does_not_fail_save(self):
        self.cfg.MAX_PRERENDERED_FRAMES_STAMP = "/proc/nope/stamp"
        self.write_ini("")
        self.save("2")
        self.assertEqual(self.ini_value(), "2")


class GpuKernelDrivers(unittest.TestCase):
    def test_reads_cards_not_connectors(self):
        cfg = load_tool()
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        drm = os.path.join(tmp, "drm")
        drv = os.path.join(tmp, "drivers")
        for name in ("amdgpu", "i915", "nvidia"):
            os.makedirs(os.path.join(drv, name))
        for card, name in (("card0", "i915"), ("card1", "amdgpu")):
            os.makedirs(os.path.join(drm, card, "device"))
            os.symlink(os.path.join(drv, name), os.path.join(drm, card, "device", "driver"))
        os.makedirs(os.path.join(drm, "card1-DP-1", "device"))
        os.symlink(os.path.join(drv, "nvidia"), os.path.join(drm, "card1-DP-1", "device", "driver"))
        real_glob = cfg.glob.glob
        with mock.patch.object(cfg.glob, "glob",
                               lambda pat: real_glob(pat.replace("/sys/class/drm", drm))):
            self.assertEqual(cfg.gpu_kernel_drivers(), {"amdgpu", "i915"})


if __name__ == "__main__":
    unittest.main()
