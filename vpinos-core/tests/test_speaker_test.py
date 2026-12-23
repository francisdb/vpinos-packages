"""Tests for src/usr/libexec/vpinos/vpinos-speaker-test. No sound.

    cd vpinos-core && PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest discover -s tests
"""

import importlib.machinery
import importlib.util
import math
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "../src/usr/libexec/vpinos"))
import vpinos_tones as tones  # noqa: E402

SCRIPT = os.path.join(HERE, "../src/usr/libexec/vpinos/vpinos-speaker-test")
loader = importlib.machinery.SourceFileLoader("speaker_test", SCRIPT)
st = importlib.util.module_from_spec(importlib.util.spec_from_loader("speaker_test", loader))
loader.exec_module(st)

NAMES = ["Front Left", "Front Right", "LFE"]


def run(tone, seconds):
    """What each channel gets."""
    out = [[] for _ in NAMES]
    for _ in range(round(seconds / tones.BLOCK_SECONDS)):
        samples = tone.block()
        for ch, played in enumerate(out):
            played.extend(samples if ch == tone.only else [0] * len(samples))
    return out


class SpeakerTest(unittest.TestCase):
    def test_plays_on_the_picked_speaker_only(self):
        tone = st.Tone(NAMES)
        run(tone, 1)
        for action, expected in (("next", 1), ("next", 2), ("next", 0), ("previous", 2)):
            tone.key(action)
            run(tone, 0.5)
            self.assertEqual([any(ch) for ch in run(tone, 0.5)], [n == expected for n in range(3)])

    def test_volume_stays_except_for_high(self):
        tone = st.Tone(NAMES)
        for _ in range(9):
            tone.key("louder")
        for action in ("next", "up", "down", "bass", "mid", "noise"):
            tone.key(action)
            run(tone, 1)
            self.assertEqual(tone.db, tones.MAX_DB, action)
        tone.key("high")
        self.assertEqual(tone.db, tones.START_DB)
        tone.key("quieter")
        tone.key("high")
        self.assertEqual(tone.db, tones.START_DB - tones.STEP_DB)

    def test_another_speaker_is_soon_as_loud(self):
        tone = st.Tone(NAMES)
        tone.key("mid")
        before = max(run(tone, 2)[0][-tones.RATE // 10:])
        tone.key("next")
        after = max(run(tone, 0.6)[1][-tones.RATE // 10:])
        self.assertAlmostEqual(after, before, delta=before * 0.02)

    def test_keys_pressed_during_a_change_all_count(self):
        tone = st.Tone(NAMES)
        run(tone, 1)
        for action in ("next", "next", "bass", "louder"):
            tone.key(action)
        run(tone, 1)
        self.assertEqual((tone.only, tone.hz, tone.db),
                         (2, st.TONES["bass"], tones.START_DB + tones.STEP_DB))

    def test_status_fits_one_line(self):
        tone = st.Tone(list(tones.NAMES.values()))
        for action in ("play", "pause", "quit"):
            if action != "play":
                tone.key(action)
            for tone.only, tone.noise in ((n, noise) for n in range(len(tone.names))
                                          for noise in (True, False)):
                for tone.hz, tone.db in ((st.LOW_HZ, tones.MIN_DB), (st.HIGH_HZ, tones.MAX_DB)):
                    self.assertLessEqual(len(tone.status()) + 2, 79, tone.status())

    def test_changes_make_no_clicks(self):
        tone = st.Tone(NAMES)
        tone.key("bass")
        run(tone, 1)
        out = run(tone, 1)
        for action in ("next", "louder", "up", "pause", "pause", "previous", "quit"):
            tone.key(action)
            for played, more in zip(out, run(tone, 1.5)):
                played.extend(more)
        for played in out:
            steepest = max(abs(b - a) for a, b in zip(played, played[1:]))
            self.assertLessEqual(steepest, max(map(abs, played)) * 2 * math.pi * 80 / tones.RATE + 2)

    def test_goes_silent_by_itself_and_comes_back(self):
        tone = st.Tone(NAMES)
        run(tone, st.HOLD_SECONDS + 1)
        self.assertFalse(any(tone.block()))
        tone.key("pause")
        self.assertTrue(any(run(tone, 1)[0]))

    def test_no_key_undoes_a_stop(self):
        for action in set(st.KEYS.values()):
            tone = st.Tone(NAMES)
            run(tone, 1)
            tone.key("quit")
            tone.key(action)
            run(tone, 0.5)
            self.assertTrue(tone.finished(), action)

    def test_starts_with_bursts_that_keep_to_the_level(self):
        tone = st.Tone(NAMES)
        run(tone, 2)
        played = run(tone, 1)[0]
        loudest = 32767 * 10 ** (tones.START_DB / 20)
        self.assertAlmostEqual(max(map(abs, played)), loudest, delta=loudest * 0.02)
        quiet = sum(not any(played[i:i + tones.BLOCK]) for i in range(0, len(played), tones.BLOCK))
        self.assertAlmostEqual(quiet, 60, delta=2)

    def test_up_and_down_go_from_noise_to_the_last_tone(self):
        tone = st.Tone(NAMES)
        heard = []
        for action in ("up", "up", "up", "up", "down", "noise", "down", "down", "mid", "up"):
            tone.key(action)
            run(tone, 0.5)
            heard.append("noise" if tone.noise else round(tone.hz))
        self.assertEqual(heard, [20, 25, 32, 40, 32, "noise", 32, 25, 500, 640])

    def drawn(self, tone, positions):
        """The screen's lines; fails when texts overlap or stick out."""
        lines = {}
        for row, column, text, _ in st.picture(tone, positions, "A sound card " * 9):
            self.assertLessEqual(column + len(text), st.SCREEN_WIDTH, text)
            line = lines.setdefault(row, {})
            for n, char in enumerate(text, column):
                self.assertNotIn(n, line, text)
                line[n] = char
        self.assertLess(max(lines), 24)
        return ["".join(lines.get(row, {}).get(n, " ") for n in range(st.SCREEN_WIDTH))
                for row in range(max(lines) + 1)]

    def test_picture_fits_and_shows_the_picked_speaker(self):
        surround = "FL FR RL RR FC LFE SL SR".split()
        for positions, names in ((surround, [tones.NAMES[p] for p in surround]),
                                 (["FL", "FR"], ["Front Left", "Front Right"]),
                                 (["MONO"], ["Mono"]),
                                 ([], [f"Channel {n + 1}" for n in range(16)])):
            tone = st.Tone(names)
            for tone.only in range(len(names)):
                for tone.noise, tone.hz, tone.db, tone.state in (
                        (True, st.LOW_HZ, tones.MIN_DB, "play"),
                        (False, st.LOW_HZ, tones.MIN_DB, "silent"),
                        (False, st.HIGH_HZ, tones.MAX_DB, "done")):
                    lines = self.drawn(tone, positions)
                    label = st.LABELS[positions[tone.only]] if positions[:1] == ["FL"] else names[tone.only]
                    picked = [line for line in lines if "[>" in line]
                    self.assertEqual(len(picked), 1)
                    self.assertIn(label.upper(), picked[0])

    def test_speakers_are_where_they_stand(self):
        rows = st.speaker_rows("FL FR RL RR FC LFE SL SR".split(), [""] * 8)
        self.assertEqual(rows, [[(0, "Front L"), (4, "Center"), (1, "Front R")],
                                [(6, "Side L"), (5, "LFE"), (7, "Side R")],
                                [(2, "Rear L"), None, (3, "Rear R")]])

    def test_pitch_stays_in_range(self):
        tone = st.Tone(NAMES)
        tone.key("mid")
        for action, limit in (("up", st.HIGH_HZ), ("down", st.LOW_HZ)):
            for _ in range(40):
                tone.key(action)
            run(tone, 0.5)
            self.assertEqual(tone.hz, limit)


if __name__ == "__main__":
    unittest.main()
