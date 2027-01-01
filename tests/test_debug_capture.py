import os
import threading
import time
from types import SimpleNamespace

from PIL import Image
import pytest

from modules.logging import terminal_log
from modules.misc import debug_capture

NOW = time.mktime((2027, 1, 2, 3, 4, 5, 0, 0, -1)) + 0.25
STAMP = "2027-01-02_03-04-05-250"


@pytest.fixture(autouse=True)
def savesAtOnce(monkeypatch, tmp_path):
    """Save on the calling thread, with a log of this test's own."""
    class Thread:
        def __init__(self, target, args, daemon):
            assert daemon
            self.start = lambda: target(*args)

    monkeypatch.setattr(debug_capture, "threading", SimpleNamespace(Thread=Thread))
    monkeypatch.setenv(terminal_log.PATH_VARIABLE, str(tmp_path / "terminal.log"))
    (tmp_path / "terminal.log").write_text("".join(f"line {n}\n" for n in range(80)), encoding="utf-8")


@pytest.fixture
def errors(monkeypatch):
    messages = []
    monkeypatch.setattr(debug_capture.terminal, "exception", lambda message, source=None: messages.append(message))
    return messages


def image():
    return Image.new("RGB", (8, 6), (10, 200, 30))


def makeCapture(elapsed=200, backpack=lambda: 10, screenshot=image, **kwargs):
    return debug_capture.GatherCapture("pine tree", lambda: "e_lol", "10m 00s", lambda: elapsed, backpack, screenshot, **kwargs)


def names(folder):
    return sorted(os.listdir(folder)) if folder.exists() else []


def reasons(folder):
    return [name[len(STAMP) + 1:-len("_pine_tree.txt")] for name in names(folder) if name.endswith(".txt")]


def test_names_are_safe_and_do_not_collide(debugFolder):
    for _ in range(2):
        debug_capture.save_capture("no_honey", "../Pine Tree/", image(), [], NOW)
    base = f"{STAMP}_no_honey_pine_tree"
    assert names(debugFolder) == sorted([base + ".png", base + ".txt", base + "-2.png", base + "-2.txt"])
    with Image.open(debugFolder / (base + ".png")) as saved:
        assert saved.size == (8, 6) and saved.getpixel((0, 0)) == (10, 200, 30)


def test_the_text_holds_the_details_and_the_end_of_the_log(debugFolder):
    makeCapture(elapsed=185.7).capture("low_backpack", readings=[0, 5])
    text = next(debugFolder.glob("*.txt")).read_text(encoding="utf-8")
    for line in ("Reason: low_backpack", "Field: pine tree", "Pattern: e_lol", "Backpack: 0%, 5%", "Gathered for: 3m 05s",
                 "Time limit: 10m 00s", "line 30", "line 79"):
        assert line in text.splitlines()
    assert text.startswith("Time: 20") and "line 29\n" not in text


def test_links_and_tokens_are_left_out(tmp_path):
    (tmp_path / "terminal.log").write_text(
        "joining https://www.roblox.com/share?code=abc123&type=Server now\nroblox://placeId=1&linkCode=777\n"
        "token=hunter2 and MTIzNDU2Nzg5MDEyMzQ1Njc4OTA here\n[12:00:01] INFO  macro  Walking back to hive: Pine Tree\n", encoding="utf-8")
    assert debug_capture.log_tail().splitlines() == [
        "joining [link] now", "[link]", "token=[hidden] and [hidden] here", "[12:00:01] INFO  macro  Walking back to hive: Pine Tree"]


def test_a_link_cut_off_by_the_read_limit_is_left_out(tmp_path, monkeypatch):
    (tmp_path / "terminal.log").write_text("https://example.com/private\nlast\n", encoding="utf-8")
    monkeypatch.setattr(debug_capture, "LOG_BYTES", 15)
    assert debug_capture.log_tail() == "last"


def test_only_old_captures_are_deleted(debugFolder, monkeypatch):
    monkeypatch.setattr(debug_capture, "KEEP", 3)
    debugFolder.mkdir()
    others = ["notes.txt", "2020-01-01.png", f"{STAMP}_something_pine_tree.png", f"my {STAMP}_no_honey_rose.png", f"{STAMP}_no_honey_rose.png.bak"]
    for name in others + ["2020-01-01_00-00-00-000_no_honey_rose.png.tmp"]:
        (debugFolder / name).write_text("x", encoding="utf-8")
    for second in range(5):
        debug_capture.save_capture("no_honey", "rose", image(), [], NOW + second)
    kept = [f"2027-01-02_03-04-0{5 + second}-250_no_honey_rose.{kind}" for second in (2, 3, 4) for kind in ("png", "txt")]
    assert names(debugFolder) == sorted(others + kept)


def test_failures_are_swallowed(debugFolder, monkeypatch, errors):
    def fail(*args, **kwargs):
        raise OSError("broken")

    makeCapture(screenshot=fail, backpack=fail).capture("no_honey")
    text = next(debugFolder.glob("*.txt")).read_text(encoding="utf-8")
    assert "Screenshot: could not be taken" in text and "Backpack: could not be read" in text
    assert not list(debugFolder.glob("*.png"))

    makeCapture().capture("time_limit", SimpleNamespace(save=fail))
    assert "Screenshot: could not be saved" in next(debugFolder.glob("*time_limit*.txt")).read_text(encoding="utf-8")
    assert not list(debugFolder.glob("*.tmp"))

    makeCapture(backpack=fail).checkLowBackpack()
    for name in ("prune", "log_tail", "folder"):
        with monkeypatch.context() as patch:
            patch.setattr(debug_capture, name, fail)
            makeCapture().capture("no_honey")
    with monkeypatch.context() as patch:
        patch.setattr(debug_capture, "threading", SimpleNamespace(Thread=fail))
        makeCapture().capture("no_honey")
    broken = makeCapture()
    broken.elapsed = fail
    broken.stopClock()
    broken.checkLowBackpack()
    broken.capture("no_honey")
    assert len(errors) >= 9


def test_a_missing_log_is_no_problem(tmp_path, monkeypatch, errors):
    (tmp_path / "terminal.log").unlink()
    assert "FileNotFoundError" in debug_capture.log_tail() and errors
    monkeypatch.delenv(terminal_log.PATH_VARIABLE)
    assert "no terminal log" in debug_capture.log_tail()


@pytest.mark.parametrize("readings, low", [([24], [24]), ([25], None), ([0, 0], [0, 0]), ([0, 10], [0, 10]), ([0, 25], None)])
def test_a_backpack_that_reads_as_empty_is_read_again(readings, low):
    left, waits = list(readings), []
    assert debug_capture.low_backpack_readings(lambda: left.pop(0), waits.append) == low
    assert not left and waits == ([debug_capture.REREAD_SECONDS] if readings[0] == 0 else [])


def test_the_backpack_is_checked_once_after_three_minutes(debugFolder):
    clock, reads = [0], []
    capture = makeCapture(backpack=lambda: reads.append(1) or 10)
    capture.elapsed = lambda: clock[0]
    for clock[0] in (10, 179.9):
        capture.checkLowBackpack()
    assert not reads and not names(debugFolder)
    for clock[0] in (180, 200, 400):
        capture.checkLowBackpack()
    assert len(reads) == 1 and reasons(debugFolder) == ["low_backpack"]


def test_gathers_that_are_not_for_pollen_are_left_out(debugFolder):
    capture = makeCapture(ordinary=False)
    capture.checkLowBackpack()
    capture.timeLimitReached()
    assert not names(debugFolder)


def test_the_walk_home_does_not_count_as_gathering(debugFolder):
    clock = [60]
    capture = makeCapture()
    capture.elapsed = lambda: clock[0]
    capture.stopClock()
    clock[0] = 90
    capture.hiveNotFound(image())
    assert sorted(reasons(debugFolder)) == ["hive_not_found", "hive_not_found_at_reset"]
    assert all("Gathered for: 1m 00s" in path.read_text(encoding="utf-8") for path in debugFolder.glob("*.txt"))


# The real gather() and walkToHive() with everything around them faked

def gatherOnce(monkeypatch, seconds, backpack, **fieldSetting):
    """Run gather() until it ends, with each pattern cycle taking so many seconds. Returns captures and resets in order."""
    pytest.importorskip("mss")
    from modules.macro import gather
    from test_hotbar import _gatherHost
    host, events, clock = _gatherHost(monkeypatch, []), [], [0]
    host.stumpTapDue.return_value = host.stingerHuntDue.return_value = host.isBalloonEveryDue.return_value = False
    host.blueTextImageSearch = lambda name: False
    host.setdat["inactive_honey_reset"] = False
    host.getBackpack = lambda: backpack
    host.reset.side_effect = lambda **kwargs: events.append("reset") or True
    host.tapGatherFactor.return_value = 1
    monkeypatch.setattr(gather, "mssScreenshot", lambda *args, **kwargs: image())
    monkeypatch.setattr(debug_capture, "save_capture", lambda reason, *args: events.append(reason))
    monkeypatch.setattr(debug_capture, "REREAD_SECONDS", 0)
    monkeypatch.setattr(gather.GatherSession, "elapsed", lambda self: clock[0])

    def run_cycle(*args, **kwargs):
        clock[0] += seconds
        return "e_lol"

    monkeypatch.setattr(gather.GatherSession, "run_cycle", run_cycle)
    return host, lambda: gather.GatherMixin.gather(host, "pine tree", {"skip_travel": True, **fieldSetting}) or events


@pytest.mark.parametrize("mins, backpack, expected", [
    (10, 0, ["low_backpack", "time_limit", "reset"]),
    (10, 25, ["time_limit", "reset"]),
    (2, 10, ["time_limit", "reset"]),
    (10, 100, ["reset"]),
])
def test_an_ordinary_gather_is_captured_before_going_home(monkeypatch, mins, backpack, expected):
    _, run = gatherOnce(monkeypatch, 50, backpack, mins=mins)
    assert run() == expected


def test_a_token_hunt_is_not_captured(monkeypatch):
    _, run = gatherOnce(monkeypatch, 50, 10, mins=10, fuzzy_ai_allow_tokens=["Honey Token"])
    assert run() == ["reset"]


def test_an_inactive_honey_reset_is_captured_first(monkeypatch):
    host, run = gatherOnce(monkeypatch, 1, 50, mins=10)
    host.setdat.update(inactive_honey_reset=True, inactive_honey_timeout=0.01)
    host.isInactiveHoneyResetPaused.return_value = False
    host.isActiveHoney.return_value = False
    from modules.macro import gather
    cycle = gather.GatherSession.run_cycle
    monkeypatch.setattr(gather.GatherSession, "run_cycle", lambda self, *args, **kwargs: time.sleep(0.1) or cycle(self))
    assert run() == ["no_honey", "reset"]


@pytest.mark.parametrize("hiveSide, expected", [("a", []), ("d", []), (None, ["walk end", "now", "reset"])])
@pytest.mark.parametrize("convertAtHive", [True, False])
def test_a_missed_hive_is_captured_before_the_reset(monkeypatch, tmp_path, hiveSide, expected, convertAtHive):
    pytest.importorskip("mss")
    from test_missed_hive_sweep import walk_home
    walk, _, saved = walk_home(monkeypatch, tmp_path, hiveSide)
    owner, events = walk.__globals__["self"], []
    owner.keyboard.walk = lambda key, seconds: None
    owner.convert = lambda **kwargs: hiveSide is not None
    owner.reset = lambda **kwargs: events.append("reset") or True
    capture = makeCapture()
    capture.capture = lambda reason, walkEnd=None: events.append("walk end" if walkEnd else "now")
    walk.__globals__["debugCapture"] = capture
    walk(convertAtHive=convertAtHive)
    assert events == expected
    assert bool(saved) is (hiveSide != "a")  # the overwritten file is still there


def test_the_image_is_written_on_another_thread(monkeypatch, debugFolder):
    monkeypatch.setattr(debug_capture, "threading", threading)
    writers, done = [], threading.Event()
    monkeypatch.setattr(debug_capture, "save_capture", lambda *args: writers.append(threading.current_thread()) or done.set())
    makeCapture().capture("no_honey")
    assert done.wait(5) and writers[0] is not threading.current_thread() and writers[0].daemon
