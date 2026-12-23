"""Test tones for vpinos-rattle-test and vpinos-speaker-test: a sine, and a
player that sends it to one channel of a sound output while keys change it.

The samples go to pw-cat. Not to aplay: PipeWire's ALSA device ignores
its channel map, so on an output whose channels aren't in ALSA's own
order they come out of the wrong speakers.
"""
import array
import fcntl
import math
import os
import select
import signal
import subprocess
import sys
import tempfile
import termios
import tty

RATE = 48000
BLOCK = RATE // 100
BLOCK_SECONDS = BLOCK / RATE

START_DB, MIN_DB, MAX_DB, STEP_DB = -24, -48, -6, 3
FADE_IN_SECONDS, FADE_OUT_SECONDS = 1.0, 0.2

NAMES = {
    "MONO": "Mono", "FL": "Front Left", "FR": "Front Right",
    "FC": "Front Center", "LFE": "LFE (subwoofer)",
    "RL": "Rear Left", "RR": "Rear Right", "RC": "Rear Center",
    "SL": "Side Left", "SR": "Side Right",
}


def parse_output(argv):
    """node, channels, positions, channel names and description from the
    arguments vpinos-menu-actions gives; exits when they make no sense."""
    tool = os.path.basename(argv[0])
    if len(argv) != 5 or not argv[2].isdigit() or int(argv[2]) < 1:
        sys.exit(f"usage: {tool} <node.name> <channels> <positions> <description>")
    if not sys.stdin.isatty():
        sys.exit(f"{tool}: needs a terminal, for its keys")
    channels = int(argv[2])
    positions = [p for p in argv[3].split(",") if p]
    if len(positions) != channels or "UNK" in positions:
        positions = []
    names = [NAMES.get(p, p) for p in positions] or [f"Channel {n + 1}" for n in range(channels)]
    return argv[1], channels, positions, names, argv[4]


def parse_keys(data, keys):
    """The actions in what the terminal sent; unknown keys are skipped."""
    actions = []
    while data:
        key = next((k for k in keys if data.startswith(k)), None)
        if key:
            actions.append(keys[key])
        data = data[len(key) if key else 1:]
    return actions


class Wave:
    """A sine whose pitch and level can change while it plays. The phase
    carries on and the level ramps, so no change makes a click."""

    def __init__(self, db, fade_in=FADE_IN_SECONDS):
        self.fade_in = fade_in
        self.phase = 0.0
        self.fade = 0.0
        self.gain = 10 ** (db / 20)
        self.level = 0.0

    def block(self, hz, db, playing):
        """The next BLOCK samples of one channel, fading in or out."""
        if playing:
            self.fade = min(1.0, self.fade + BLOCK_SECONDS / self.fade_in)
        else:
            self.fade = max(0.0, self.fade - BLOCK_SECONDS / FADE_OUT_SECONDS)
        self.gain += (10 ** (db / 20) - self.gain) * 0.1
        start, self.level = self.level, self.gain * self.fade

        ramp = (self.level - start) / BLOCK
        return array.array("h", (round(32767 * (start + ramp * (i + 1)) * value)
                                 for i, value in enumerate(self.shape(hz))))

    def shape(self, hz):
        """The next BLOCK values at full level, -1 to 1."""
        turn = 2 * math.pi * hz / RATE
        values = [math.sin(self.phase + turn * (i + 1)) for i in range(BLOCK)]
        self.phase = (self.phase + turn * BLOCK) % (2 * math.pi)
        return values


def interleave(samples, channels, only):
    """One channel's samples as frames; only=None puts them on all."""
    frames = array.array("h", bytes(2 * len(samples) * channels))
    for ch in range(channels) if only is None else (only,):
        frames[ch::channels] = samples
    return frames


def show_line(status):
    print(f"\r  {status}\x1b[K", end="", flush=True)


def play(node, channels, positions, source, keys, show=show_line):
    """Plays source until it is finished; returns an error message, or ""
    when it went well. source has block() (the next BLOCK samples), only
    (the channel they are for, None for all), key(action), status() and
    finished(); keys maps what the terminal sends to its actions, and
    has to have a "quit". show gets the status whenever that or the size of
    the terminal changes."""
    cmd = ["pw-cat", "--playback", "--raw", "--target", node, "--format", "s16",
           "--rate", str(RATE), "--channels", str(channels), "--latency", "20ms"]
    if positions:
        cmd += ["--channel-map", ",".join(positions)]
    cmd.append("-")
    fd = sys.stdin.fileno()
    saved = termios.tcgetattr(fd)
    with tempfile.TemporaryFile() as errors:
        # Its own session: Ctrl+C is for the fade-out here, not for pw-cat.
        player = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=errors,
                                  bufsize=0, start_new_session=True)
        # A small pipe, or keys are heard late.
        fcntl.fcntl(player.stdin, fcntl.F_SETPIPE_SZ, 4096)
        shown = None
        # A handler, not KeyboardInterrupt: that could cut a write short in
        # the middle of a frame, and move the rest to the wrong channels.
        interrupt = signal.signal(signal.SIGINT, lambda *_: source.key("quit"))
        broken = False
        try:
            tty.setcbreak(fd, termios.TCSAFLUSH)
            while not source.finished():
                if select.select([fd], [], [], 0)[0]:
                    data = os.read(fd, 64)
                    # Nothing at all: the terminal is gone.
                    for action in parse_keys(data, keys) if data else ["quit"]:
                        source.key(action)
                frames = memoryview(interleave(source.block(), channels, source.only)).cast("B")
                while frames:
                    frames = frames[player.stdin.write(frames):]
                now = source.status(), os.get_terminal_size(fd)
                if now != shown:
                    shown = now
                    show(now[0])
        except BrokenPipeError:
            broken = True
        finally:
            signal.signal(signal.SIGINT, interrupt)
            termios.tcsetattr(fd, termios.TCSAFLUSH, saved)
            if show is show_line:
                print()
            player.stdin.close()
            try:
                rc = player.wait(timeout=5)
            except subprocess.TimeoutExpired:
                player.kill()
                rc = player.wait()
        errors.seek(0)
        said = errors.read().decode(errors="replace").strip()
    if rc != 0 or broken:
        return said or f"pw-cat exited {rc}"
    return ""
