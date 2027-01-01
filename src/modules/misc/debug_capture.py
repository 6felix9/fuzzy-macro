"""Keeps a screenshot and a few details of gathers that went wrong, in src/data/user/debug.

Nothing in here may stop the macro: every failure is logged and swallowed. The screenshot is taken on the calling
thread, so it shows the moment it is for. Writing it happens on another one.
"""
import os
import re
import threading
import time

from modules.logging import terminal, terminal_log
import modules.misc.settingsManager as settingsManager

KEEP = 100  # captures, each a .png and a .txt
LOG_LINES = 50
LOG_BYTES = 64 * 1024  # read from the end of the log for those lines
LOW_BACKPACK_SECONDS = 3 * 60
LOW_BACKPACK_PERCENT = 25
REREAD_SECONDS = 0.3

REASONS = ("hive_not_found", "hive_not_found_at_reset", "no_honey", "low_backpack", "time_limit")
# Only files with these names are ever deleted. .tmp: one the process was closed while writing.
CAPTURE_NAME = re.compile(
    r"(\d{4}-\d\d-\d\d_\d\d-\d\d-\d\d-\d{3}_(?:" + "|".join(REASONS) + r")_[a-z0-9_]+(?:-\d+)?)\.(?:png|txt)(?:\.tmp)?")
LINK = re.compile(r"\b\w[\w+.-]*://\S+")
NAMED_SECRET = re.compile(r"(\b\w*(?:token|secret|password|webhook)[\"']?\s*[=:]\s*)\S+", re.I)
TOKEN = re.compile(r"\b(?=[\w-]*\d)(?=[\w-]*[A-Za-z])[\w-]{24,}")

_lock = threading.Lock()  # one capture is written at a time


def folder():
    return settingsManager.getUserDataPath("debug")


def redact(text):
    text = terminal.redact(LINK.sub("[link]", text))
    return TOKEN.sub("[hidden]", NAMED_SECRET.sub(r"\1[hidden]", text))


def log_tail():
    """The newest lines of this session's terminal log, without links and tokens."""
    try:
        with open(os.environ[terminal_log.PATH_VARIABLE], "rb") as f:
            start = max(0, f.seek(0, os.SEEK_END) - LOG_BYTES)
            f.seek(start)
            lines = f.read().decode("utf-8", "replace").splitlines()
        if start:
            lines = lines[1:]  # the first one is cut off, so a link in it might not be recognized
        return redact("\n".join(lines[-LOG_LINES:]))
    except KeyError:
        return "(this session has no terminal log)"
    except Exception as error:
        terminal.exception("Could not read the log for a debug capture")
        return f"(could not read the terminal log: {type(error).__name__})"


def prune(directory):
    """Delete all but the newest captures. Their names start with the time, so they sort by age."""
    captures = {}
    for name in os.listdir(directory):
        match = CAPTURE_NAME.fullmatch(name)
        if match:
            captures.setdefault(match.group(1), []).append(name)
    for capture in sorted(captures)[:-KEEP]:
        for name in captures[capture]:
            try:
                os.remove(os.path.join(directory, name))
            except OSError:
                terminal.exception("Could not delete an old debug capture")


def _write(path, save):
    """Write with save(file), so that a file with the final name is always complete."""
    try:
        with open(path + ".tmp", "wb") as f:
            save(f)
        os.replace(path + ".tmp", path)
    except BaseException:
        try:
            os.remove(path + ".tmp")
        except OSError:
            pass
        raise


def save_capture(reason, field, image, details, now):
    """Write one capture and delete the oldest ones. Returns its path without the extension, or None."""
    try:
        with _lock:
            directory = folder()
            os.makedirs(directory, exist_ok=True)
            stamp = time.strftime("%Y-%m-%d_%H-%M-%S", time.localtime(now))
            safeField = re.sub(r"[^a-z0-9]+", "_", str(field).lower()).strip("_")[:40] or "unknown"
            base = path = os.path.join(directory, f"{stamp}-{int(now * 1000) % 1000:03d}_{reason}_{safeField}")
            number = 1
            while os.path.exists(path + ".png") or os.path.exists(path + ".txt"):
                number += 1
                path = f"{base}-{number}"
            screenshot = "could not be taken"
            if image is not None:
                try:
                    _write(path + ".png", lambda f: image.save(f, format="PNG"))
                    screenshot = os.path.basename(path) + ".png"
                except Exception:
                    terminal.exception("Could not save a debug screenshot")
                    screenshot = "could not be saved"
            lines = [f"Time: {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(now))}", f"Reason: {reason}", f"Field: {field}"]
            lines += [f"{name}: {value}" for name, value in details]
            lines += [f"Screenshot: {screenshot}", "", f"Last {LOG_LINES} lines of the terminal log:", log_tail(), ""]
            _write(path + ".txt", lambda f: f.write("\n".join(lines).encode("utf-8", "backslashreplace")))
            prune(directory)
            return path
    except Exception:
        terminal.exception("Could not save a debug capture")
        return None


def low_backpack_readings(read, wait=time.sleep):
    """The backpack readings if it is too empty, otherwise None. An unreadable one reads as 0, so that is read again."""
    readings = [read()]
    if readings[0] == 0:
        wait(REREAD_SECONDS)
        readings.append(read())
    return readings if readings[-1] < LOW_BACKPACK_PERCENT else None


class GatherCapture:
    """The captures of one gather. elapsed() leaves out pauses, and pattern() is the one running now."""

    def __init__(self, field, pattern, timeLimit, elapsed, backpack, screenshot, ordinary=True):
        self.field, self.pattern, self.timeLimit = field, pattern, timeLimit
        self.elapsed, self.backpack, self.screenshot = elapsed, backpack, screenshot
        self.ordinary = ordinary  # False where a low backpack or reaching the time limit is no fault
        self._lowBackpackChecked = False

    def stopClock(self):
        """The gather is over, so the walk home doesn't count."""
        try:
            gathered = self.elapsed()
            self.elapsed = lambda: gathered
        except Exception:
            terminal.exception("Could not read the gather time for debug captures")

    def capture(self, reason, image=None, readings=None):
        try:
            now = time.time()
            if image is None:
                try:
                    image = self.screenshot()
                except Exception:
                    terminal.exception("Could not take a debug screenshot")
            try:
                readings = ", ".join(f"{reading}%" for reading in readings or [self.backpack()])
            except Exception:
                terminal.exception("Could not read the backpack for a debug capture")
                readings = "could not be read"
            minutes, seconds = divmod(int(self.elapsed()), 60)
            details = [("Pattern", self.pattern()), ("Backpack", readings),
                       ("Gathered for", f"{minutes}m {seconds:02d}s"), ("Time limit", self.timeLimit)]
            threading.Thread(target=save_capture, args=(reason, self.field, image, details, now), daemon=True).start()
        except Exception:
            terminal.exception("Could not make a debug capture")

    def checkLowBackpack(self):
        """Called after every pattern cycle. Looks at the backpack once, when it should have filled up a bit."""
        try:
            if not self.ordinary or self._lowBackpackChecked or self.elapsed() < LOW_BACKPACK_SECONDS:
                return
            self._lowBackpackChecked = True
            readings = low_backpack_readings(self.backpack)
            if readings:
                self.capture("low_backpack", readings=readings)
        except Exception:
            terminal.exception("Could not check for a low backpack")

    def timeLimitReached(self):
        if self.ordinary:
            self.capture("time_limit")

    def hiveNotFound(self, walkEnd):
        """walkEnd: the screen where the walk home ended, if the hive was never seen from there."""
        if walkEnd is not None:
            self.capture("hive_not_found", walkEnd)
        self.capture("hive_not_found_at_reset")
