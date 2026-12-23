"""Tests for src/usr/libexec/vpinos/vpinos-rattle-test. No sound.

    cd vpinos-core && PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest discover -s tests
"""

import importlib.machinery
import importlib.util
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "../src/usr/libexec/vpinos"))
import vpinos_tones as tones  # noqa: E402

SCRIPT = os.path.join(HERE, "../src/usr/libexec/vpinos/vpinos-rattle-test")
loader = importlib.machinery.SourceFileLoader("rattle_test", SCRIPT)
rt = importlib.util.module_from_spec(importlib.util.spec_from_loader("rattle_test", loader))
loader.exec_module(rt)


def run(sweep, seconds):
    samples = []
    for _ in range(round(seconds / rt.BLOCK_SECONDS)):
        samples.extend(sweep.block())
    return samples


class SweepTest(unittest.TestCase):
    def test_sweeps_the_whole_range_in_time(self):
        sweep = rt.Sweep()
        run(sweep, rt.SWEEP_SECONDS - 1)
        self.assertEqual(sweep.state, "sweep")
        run(sweep, 2)
        self.assertTrue(sweep.finished())
        self.assertEqual(sweep.hz, rt.HIGH_HZ)

    def test_starts_quiet(self):
        peak = max(map(abs, run(rt.Sweep(), 5)))
        self.assertLessEqual(peak, 32767 * 10 ** (rt.START_DB / 20) + 1)

    def test_held_tone_goes_silent_and_comes_back(self):
        sweep = rt.Sweep()
        run(sweep, 5)
        sweep.key("hold")
        hz = sweep.hz
        run(sweep, rt.HOLD_SECONDS + 1)
        self.assertEqual(sweep.state, "silent")
        self.assertFalse(any(sweep.block()))
        sweep.key("hold")
        self.assertEqual((sweep.state, sweep.hz), ("hold", hz))
        sweep.key("continue")
        self.assertEqual(sweep.state, "sweep")

    def test_no_key_undoes_a_stop(self):
        for action in ("hold", "continue", "up", "down", "louder"):
            sweep = rt.Sweep()
            run(sweep, 3)
            sweep.key("quit")
            sweep.block()
            sweep.key(action)
            self.assertEqual(sweep.state, "done", action)
            run(sweep, 1)
            self.assertTrue(sweep.finished(), action)

    def test_volume_and_tone_stay_in_range(self):
        sweep = rt.Sweep()
        for _ in range(300):
            sweep.key("louder")
            sweep.key("up")
        self.assertEqual((sweep.db, sweep.hz), (rt.MAX_DB, rt.HIGH_HZ))
        for _ in range(300):
            sweep.key("quieter")
            sweep.key("down")
        self.assertEqual((sweep.db, sweep.hz), (rt.MIN_DB, rt.LOW_HZ))

    def test_keys_make_no_clicks(self):
        sweep = rt.Sweep()
        samples = run(sweep, 3)
        for key in ("hold", "louder", "up", "continue", "quit"):
            sweep.key(key)
            samples += run(sweep, 0.5)
        steps = max(abs(b - a) for a, b in zip(samples, samples[1:]))
        # The steepest a sine at the top of the range gets, at this level.
        self.assertLess(steps, max(map(abs, samples)) * 2 * 3.1416 * rt.HIGH_HZ / tones.RATE)


class HelpersTest(unittest.TestCase):
    def test_one_channel_or_all(self):
        self.assertEqual(list(tones.interleave(tones.array.array("h", [5, 6]), 3, 1)), [0, 5, 0, 0, 6, 0])
        self.assertEqual(list(tones.interleave(tones.array.array("h", [5, 6]), 2, None)), [5, 5, 6, 6])

    def test_unknown_keys_are_skipped(self):
        self.assertEqual(tones.parse_keys(b"x\x1b[C\x1b[A +q", rt.KEYS), ["up", "hold", "louder", "quit"])


if __name__ == "__main__":
    unittest.main()
