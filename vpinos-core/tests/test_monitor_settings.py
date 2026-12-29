"""Tests for vpinos-monitor-settings and its root helper vpinos-monitor-ddc,
against simulated monitors and graphics cards. No display, no I2C.

    cd vpinos-core && PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest discover -s tests
"""

import importlib.machinery
import importlib.util
import os
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))


def load(name, script):
    loader = importlib.machinery.SourceFileLoader(name, os.path.join(HERE, "../src/usr/libexec/vpinos", script))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(name, loader))
    loader.exec_module(module)
    return module


ddc = load("monitor_ddc", "vpinos-monitor-ddc")
ui = load("monitor_settings", "vpinos-monitor-settings")

CAPS = b"(prot(monitor)type(lcd)UK550cmds(01 02 03)vcp(10 12 14(05 08 0B ) 16 18 1A 60( 11 0F)15(01 14 28))mccs_ver(2.1))"


def edid(serial=0):
    e = bytearray(128)
    e[:8] = b"\0\xff\xff\xff\xff\xff\xff\0"
    e[8:16] = b"\x1e\x6d\x07\x77" + serial.to_bytes(4, "little")
    e[54:72] = b"\0\0\0\xfc\0SIM\n         "
    return bytes(e)


class Sim:
    """A monitor. Each preset has its own red, green and blue, which only a
    user preset lets you change."""

    def __init__(self, preset=5, brightness=100, contrast=70, caps=CAPS, ignore=(), silent=(), serial=0):
        self.preset, self.both, self.caps = preset, {0x10: brightness, 0x12: contrast}, caps
        self.rgb = {5: [50, 50, 50], 8: [50, 50, 50], 11: [71, 72, 73]}
        self.ignore, self.silent, self.edid, self.writes, self.at = ignore, silent, edid(serial), [], 0x37

    def state(self):
        return self.preset, dict(self.both), {p: list(v) for p, v in self.rgb.items()}

    def address(self, a):
        self.at = a

    def write(self, message):
        if self.at == 0x50:
            return
        d = message[2:-1]
        if d[0] == 0x03:
            code, value = d[1], d[2] << 8 | d[3]
            self.writes.append((code, value))
            if code in self.ignore:
                return
            if code == 0x14:
                self.preset = value
            elif code in self.both:
                self.both[code] = value
            elif self.preset == 11:
                self.rgb[11][(code - 0x16) // 2] = value
        elif d[0] == 0x01:
            code = d[1]
            if code in self.silent:
                self.reply = []
                return
            value = (self.preset if code == 0x14 else self.both[code] if code in self.both
                     else self.rgb[self.preset][(code - 0x16) // 2])
            self.reply = [2, 0, code, 0, 0, 100, 0, value]
        else:
            offset = d[1] << 8 | d[2]
            self.reply = [0xE3, d[1], d[2]] + list(self.caps[offset:offset + 32])

    def read(self, n):
        if self.at == 0x50:
            return self.edid
        r = [0x6E, 0x80 | len(self.reply)] + self.reply
        check = 0x50
        for x in r:
            check ^= x
        return bytes(r + [check])[:n]


class Base(unittest.TestCase):
    def setUp(self):
        self.sims, self.saved = {}, {}
        for target, value in ((ddc.time, "sleep"), (ui, "log")):
            p = mock.patch.object(target, value, lambda *_: None)
            p.start()
            self.addCleanup(p.stop)
        for target, name, value in ((ddc, "Bus", lambda n: self.sims[n]), (ui, "helper", self.helper)):
            p = mock.patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)

    def helper(self, command, *args):
        try:
            if command == "list":
                return ddc.cmd_list()
            if command == "get":
                return {**ddc.cmd_get(*args)}
            return ddc.cmd_set(*args)
        except ddc.NoAnswer as e:
            raise ui.HelperError(str(e))

    def monitor(self, **changes):
        sim = self.sims["i2c-1"] = Sim(**changes)
        m = ui.Monitor({"bus": "i2c-1", "connector": "DP-1", "name": "SIM", "presets": ddc.presets(sim)}, "k", self.saved)
        m.read()
        return m, sim

    def card(self, outputs, names):
        """/sys of one graphics card. outputs: {connector: (EDID, linked bus)};
        names: {bus: name}."""
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        gpu = d.name + "/devices/gpu"
        for folder in ("class/drm", "class/i2c-dev", "devices/gpu/drm/card0"):
            os.makedirs(os.path.join(d.name, folder))
        os.symlink(gpu, gpu + "/drm/card0/device")
        os.symlink(gpu + "/drm/card0", d.name + "/class/drm/card0")
        for bus, name in names.items():
            os.makedirs("%s/%s" % (gpu, bus))
            os.makedirs("%s/class/i2c-dev/%s" % (d.name, bus))
            os.symlink("%s/%s" % (gpu, bus), "%s/class/i2c-dev/%s/device" % (d.name, bus))
            with open("%s/class/i2c-dev/%s/name" % (d.name, bus), "w") as f:
                f.write(name + "\n")
        for connector, (e, bus) in outputs.items():
            p = "%s/drm/card0/card0-%s" % (gpu, connector)
            os.makedirs(p + ("/" + bus if bus else ""))
            with open(p + "/status", "w") as f:
                f.write("connected\n")
            with open(p + "/edid", "wb") as f:
                f.write(e)
            os.symlink(p, "%s/class/drm/card0-%s" % (d.name, connector))
        p = mock.patch.object(ddc, "SYS", d.name)
        p.start()
        self.addCleanup(p.stop)

    def found(self):
        return {(m["bus"], m["connector"], m["port"]) for m in ddc.cmd_list()}


def nop():
    pass


class Keys(unittest.TestCase):
    def keys(self, *parts):
        r, w = os.pipe()
        self.addCleanup(os.close, r)
        parts = list(parts)
        os.write(w, parts.pop(0))

        def ready(*args):
            # Nothing more within 20 ms; the next part within 100 ms.
            if args[3] > 0.05 and parts:
                os.write(w, parts.pop(0))
            return real(*args[:3], 0)
        real, read = ui.select.select, os.read
        with mock.patch.object(ui.select, "select", lambda a, b, c, t: ready([r], b, c, t)), \
                mock.patch.object(ui.os, "read", lambda fd, n: read(r, n)):
            out = ui.read_keys()
        os.close(w)
        return [tuple(k) for k in out]

    def test_plain_and_arrows(self):
        self.assertEqual(self.keys(b"O"), [("o", 1)])
        self.assertEqual(self.keys(b"\x1b[C\x1b[C\x1bOC"), [("right", 3)])
        self.assertEqual(self.keys(b"\x1b[A\tq"), [("up", 1), ("\t", 1), ("q", 1)])

    def test_other_sequences_do_nothing(self):
        for b in (b"\x1bOP", b"\x1bOQ", b"\x1bOR", b"\x1bOH", b"\x1bOF", b"\x1b[H", b"\x1b[[A", b"\x1b[15~",
                  b"\x1b[5~", b"\x1b[1;2A", b"\x1bo", b"\x1bw", b"\x1b", b"\x1b\x1bOP"):
            self.assertEqual(self.keys(b), [], b)
        self.assertEqual(self.keys(b"\x1bOPw"), [("w", 1)])

    def test_sequence_in_parts(self):
        self.assertEqual(self.keys(b"\x1b", b"O", b"P"), [])
        self.assertEqual(self.keys(b"\x1b[", b"A"), [("up", 1)])


class Settings(Base):
    def test_restore_brings_everything_back(self):
        m, sim = self.monitor()
        before = sim.state()
        ui.step(m, 0x10, -5, nop)
        m.warm(nop)
        ui.step(m, 0x16, -4, nop)
        ui.step(m, 0x14, 1, nop)
        self.assertNotEqual(sim.state(), before)
        self.assertEqual(m.restore(nop), "Original values restored.")
        self.assertEqual(sim.state(), before)

    def test_low_value_never_raised_by_left(self):
        m, sim = self.monitor(contrast=0)
        ui.step(m, 0x12, -1, nop)
        self.assertEqual(sim.both[0x12], 0)
        ui.step(m, 0x12, 1, nop)
        self.assertEqual(sim.both[0x12], 2)

    def test_left_stops_at_five_percent(self):
        m, sim = self.monitor()
        ui.step(m, 0x10, -200, nop)
        self.assertEqual(sim.both[0x10], 5)

    def test_ignored_value(self):
        m, sim = self.monitor(ignore=(0x12, 0x14))
        self.assertIn(ui.IGNORED, ui.step(m, 0x12, -1, nop))
        self.assertIn(ui.IGNORED, m.warm(nop))
        self.assertEqual(sim.rgb[11], [71, 72, 73])

    def test_unreadable_preset_blocks_changes(self):
        m, sim = self.monitor(silent=(0x14,))
        ui.step(m, 0x10, -1, nop)
        m.warm(nop)
        self.assertEqual(sim.writes, [])

    def test_hint_on_screen(self):
        m, _ = self.monitor(ignore=(0x12,))
        keys = iter([[["down", 1]], [["left", 1]], [["q", 1]]])
        texts = []
        with mock.patch.object(ui, "read_keys", lambda: next(keys)), \
                mock.patch.object(ui, "draw", lambda _m, _i, _r, text: texts.append(text)):
            ui.run([m], nop)
        self.assertTrue(texts[-1].endswith(ui.IGNORED_HINT))


class Buses(Base):
    def test_linked(self):
        self.sims = {"i2c-3": Sim(), "i2c-4": Sim(serial=1), "i2c-9": Sim()}
        self.card({"DP-1": (edid(), "i2c-3"), "HDMI-A-1": (edid(1), "i2c-4")},
                  {"i2c-3": "AUX A/DDI A/PHY A", "i2c-4": "i915 gmbus dpb", "i2c-9": "i915 gmbus dpc"})
        self.assertEqual(self.found(), {("i2c-3", "DP-1", "DP-1"), ("i2c-4", "HDMI-A-1", "HDMI-A-1")})

    def test_nouveau_hdmi_has_no_link(self):
        self.sims = {"i2c-5": Sim(serial=1), "i2c-3": Sim(serial=2)}
        self.card({"DP-1": (edid(1), "i2c-5"), "HDMI-A-1": (edid(2), None)},
                  {"i2c-5": "nvkm-0000:01:00.0-aux-0005", "i2c-3": "nvkm-0000:01:00.0-bus-0003"})
        self.assertEqual(self.found(), {("i2c-5", "DP-1", "DP-1"), ("i2c-3", "HDMI-A-1", "i2c-3")})

    def test_nouveau_twins_and_second_path(self):
        self.sims = {"i2c-5": Sim(), "i2c-3": Sim()}
        names = {"i2c-5": "nvkm-0000:01:00.0-aux-0005", "i2c-3": "nvkm-0000:01:00.0-bus-0003"}
        self.card({"DP-1": (edid(), "i2c-5"), "HDMI-A-1": (edid(), None)}, names)
        self.assertEqual(self.found(), {("i2c-5", "DP-1", "DP-1"), ("i2c-3", "HDMI-A-1", "i2c-3")})
        # The DP monitor also answers on i2c-3; HDMI is something else.
        self.sims["i2c-3"] = Sim()
        self.card({"DP-1": (edid(), "i2c-5"), "HDMI-A-1": (edid(7), None)}, names)
        self.assertEqual(self.found(), {("i2c-5", "DP-1", "DP-1")})

    def test_nvidia_and_mainboard(self):
        self.sims = {"i2c-1": Sim(serial=1), "i2c-2": Sim(), "i2c-3": Sim()}
        self.card({"DP-1": (edid(1), None), "DP-2": (edid(), None), "DP-3": (edid(), None)},
                  {"i2c-0": "SMBus I801 adapter at efa0", "i2c-1": "NVIDIA i2c adapter 1 at 1:00.0",
                   "i2c-2": "NVIDIA i2c adapter 2 at 1:00.0", "i2c-3": "NVIDIA i2c adapter 3 at 1:00.0",
                   "i2c-4": "AMDGPU SMU 0"})
        self.assertEqual(self.found(), {("i2c-1", "DP-1", "i2c-1"), ("i2c-2", "", "i2c-2"), ("i2c-3", "", "i2c-3")})

    def test_refuses_everything_else(self):
        self.sims = {"i2c-3": Sim()}
        self.card({"DP-1": (edid(), "i2c-3")}, {"i2c-3": "AUX A", "i2c-0": "SMBus I801 adapter at efa0"})
        for args in (["set", "i2c-3", "96", "17"], ["set", "i2c-3", "214", "4"], ["set", "i2c-3", "4", "1"],
                     ["set", "i2c-0", "16", "50"], ["get", "../x"], ["set", "i2c-3", "16", "-1"], ["get"], []):
            with self.assertRaises(ValueError):
                ddc.main(args)
        self.assertEqual(self.sims["i2c-3"].writes, [])
        self.assertEqual(ddc.main(["set", "i2c-3", "16", "40"]), {"value": 40})


class Originals(Base):
    """Which saved values belong to which monitor."""

    def plug(self, linked, **outputs):
        names = {"i2c-1": "NVIDIA i2c adapter 1 at 1:00.0", "i2c-2": "NVIDIA i2c adapter 2 at 1:00.0"}
        self.sims = {bus: sim for bus, sim in outputs.values()}
        self.card({c.replace("_", "-"): (sim.edid, bus if linked else None) for c, (bus, sim) in outputs.items()},
                  {b: names[b] for b in self.sims})
        return {m.bus: m for m in ui.find_monitors(self.saved)[0]}

    def test_twin_switched_off(self):
        for linked in (True, False):
            self.saved, a, b = {}, Sim(brightness=100), Sim(brightness=90)
            m = self.plug(linked, DP_1=("i2c-1", a), DP_2=("i2c-2", b))
            ui.step(m["i2c-1"], 0x10, -30, nop)
            ui.step(m["i2c-2"], 0x10, -30, nop)
            self.plug(linked, DP_1=("i2c-1", a))["i2c-1"].restore(nop)
            self.plug(linked, DP_2=("i2c-2", b))["i2c-2"].restore(nop)
            self.assertEqual((a.both[0x10], b.both[0x10]), (100, 90), linked)

    def test_cable_moved(self):
        a = Sim()
        ui.step(self.plug(True, DP_1=("i2c-1", a))["i2c-1"], 0x10, -30, nop)
        self.plug(True, HDMI_A_1=("i2c-2", a))["i2c-2"].restore(nop)
        self.assertEqual(a.both[0x10], 100)

    def test_new_twin_keeps_its_own(self):
        a, b = Sim(), Sim(brightness=80)
        ui.step(self.plug(True, DP_1=("i2c-1", a))["i2c-1"], 0x10, -30, nop)
        m = self.plug(True, DP_1=("i2c-1", a), DP_2=("i2c-2", b))
        m["i2c-2"].restore(nop)
        m["i2c-1"].restore(nop)
        self.assertEqual((a.both[0x10], b.both[0x10]), (100, 80))

    def test_files_of_older_versions(self):
        key = "SIM-" + edid()[8:16].hex()
        old = {"16": 100, "18": 70, "20": 5, "22": 50, "24": 50, "26": 50}
        for entry in ({"original": dict(old)}, {"preset": 5, "presets": {"5": dict(old)}}):
            self.saved, a = {key: entry}, Sim(brightness=40)
            self.plug(True, DP_1=("i2c-1", a))["i2c-1"].restore(nop)
            self.assertEqual(a.both[0x10], 100)


if __name__ == "__main__":
    unittest.main()
