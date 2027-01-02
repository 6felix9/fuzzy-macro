"""Leaving the Stump Snail fight and coming back: a full backpack walks home to convert, because a reset loses
the pollen, and a death goes back to the field."""
from itertools import count
from types import SimpleNamespace

import pytest

import modules.macro.mobs as mobs


class Snail(mobs.MobMixin):
    """The real trip home with the game, input and travel replaced. hive is where Make Honey shows:
    the sweep key it is found on, "whirligig", or None for nowhere."""

    def __init__(self, hive, slot=4, result=True, stopAfter=None):
        self.hive, self.result, self.stopAfter = hive, result, stopAfter
        self.events, self.at, self.hiveSlotTiles = [], None, 9.75
        self.setdat = {"sprinkler_slot": 1, "convert_balloon": "always", "stump_snail_convert": True,
                       "stump_snail_amulet": "keep", f"hotbar{slot}_item": "whirligig"}
        self.logger = SimpleNamespace(webhook=lambda *args, **kwargs: None)
        self.hourlyReport = SimpleNamespace(addHourlyStat=lambda *args: None)
        self.keyboard = SimpleNamespace(
            keyDown=self._sweep, keyUp=lambda key: self.events.append(f"up {key}"), walk=lambda key, seconds: None,
            tileWalk=lambda key, tiles: self.events.append(f"step {key}"), tileWait=lambda tiles, until: until(),
            releaseMovement=lambda: None)

    def _sweep(self, key):
        self.at = key
        self.events.append(f"sweep {key}")

    def note(self, event):
        self.events.append(event)
        return True

    def stopped(self):
        return self.stopAfter in self.events

    def _tryConvert(self, forced_convert_balloon=None):
        if self.at != self.hive:
            return None
        self.events.append("convert")
        return self.result

    def useItem(self, name):
        self.at = name
        return self.note(name)

    def isBesideEImage(self, name):
        return self.at == self.hive

    def reset(self, convert=True):
        return self.note("reset" if convert else "reset without converting")

    def faceDirection(self, field, direction):
        self.note(f"face {direction}")

    def runPath(self, path):
        self.note(path)

    def checkPauseAndWait(self):
        return False

    def raiseIfInterrupted(self):
        pass

    def set_task_status(self, *args, **kwargs):
        pass

    clear_task_status = set_task_status


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr(mobs, "time", SimpleNamespace(time=count().__next__, sleep=lambda seconds: None))
    monkeypatch.setattr(mobs, "is_stopped", lambda: False)


HOME = ["face south", "field_to_hive/stump", "sweep a", "up a"]
RIGHT = ["step w", "sweep d", "up d"]


@pytest.mark.parametrize("hive, slot, events", [
    ("a", 4, [*HOME, "convert"]),
    ("d", 4, [*HOME, *RIGHT, "convert"]),
    ("whirligig", 4, [*HOME, *RIGHT, "whirligig", "convert", "reset without converting"]),
    (None, 4, [*HOME, *RIGHT, "whirligig", "reset"]),
    (None, 1, [*HOME, *RIGHT, "reset"]),  # the sprinkler's slot is never a Whirligig
], ids=["left", "right", "whirligig", "nowhere", "no whirligig"])
def test_the_trip_home_resets_only_when_nothing_else_worked(hive, slot, events):
    snail = Snail(hive, slot)
    snail.convertFromStump()
    assert snail.events == events


def test_a_conversion_that_already_recovered_is_not_reset_again():
    snail = Snail("a", result=False)
    snail.convertFromStump()
    assert snail.events == [*HOME, "convert"]


@pytest.mark.parametrize("stopAfter", ["face south", "up a", "up d", "whirligig"])
def test_a_stop_ends_the_trip(monkeypatch, stopAfter):
    snail = Snail(None, stopAfter=stopAfter)
    monkeypatch.setattr(mobs, "is_stopped", snail.stopped)
    snail.convertFromStump()
    assert "reset" not in snail.events
    assert stopAfter == "whirligig" or "whirligig" not in snail.events


def test_ai_gather_goes_back_to_the_sprinkler_first():
    from modules.misc import ai_gather_common
    snail = Snail("a")
    walked = []
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(ai_gather_common, "tile_walk", lambda keyboard, key, tiles: walked.append((key, tiles, list(snail.events))))
        snail.convertFromStump({"gather_end_offset": (3.0, 0.0)})
    assert walked == [("a", 3.0, [])]
    assert snail.events == [*HOME, "convert"]


TRIP = ["cannon", "to stump", "sprinkler"]


def fight(monkeypatch, bags=(), popups=(), deaths=(), **options):
    """Run the real fight. Each look at the bag, the amulet popup or the died message takes the next value."""
    snail = Snail("a", **options)
    bags, popups, deaths = list(bags), list(popups), list(deaths)
    snail.getBackpack = lambda: bags.pop(0) if bags else 0
    snail.keepOldCheck = lambda: popups.pop(0)
    snail.blueTextImageSearch = lambda text: deaths.pop(0) if deaths else None
    snail.notePlayerDied = lambda: snail.note("died")
    snail.walksToField = lambda field: False
    snail.cannon = lambda: snail.note("cannon")
    snail.goToField = lambda field: snail.note(f"to {field}")
    snail.placeSprinkler = lambda: snail.note("sprinkler")
    snail.saveTiming = lambda name: snail.note("killed")
    snail._answerAmulet = lambda *args: None
    monkeypatch.setattr(mobs, "mouse", SimpleNamespace(click=lambda: None, mouseUp=lambda: None))
    monkeypatch.setattr(mobs, "is_stopped", snail.stopped)
    snail.stumpSnail()
    return snail.events


def test_a_full_bag_in_the_fight_walks_home_and_returns_to_the_snail(monkeypatch):
    events = fight(monkeypatch, bags=[100], popups=[None, None, (1, 1)])
    assert events == [*TRIP, *HOME, "convert", *TRIP, "killed"]


SEEN = (0.9, (1, 1))


def test_a_death_returns_to_the_snail_each_time(monkeypatch):
    events = fight(monkeypatch, popups=[None, None, (1, 1)], deaths=[SEEN] * 4)
    back = ["died", "reset without converting", *TRIP]
    assert events == [*TRIP, *back, *back, "killed"]


def test_one_close_match_is_not_a_death(monkeypatch):
    events = fight(monkeypatch, popups=[None, None, (1, 1)], deaths=[SEEN, None])
    assert events == [*TRIP, "killed"]


def test_a_kill_goes_before_a_death(monkeypatch):
    assert fight(monkeypatch, popups=[(1, 1)], deaths=[SEEN] * 2) == [*TRIP, "killed"]


def test_a_stop_while_returning_from_a_death_ends_the_fight(monkeypatch):
    events = fight(monkeypatch, popups=[None], deaths=[SEEN] * 2, stopAfter="reset without converting")
    assert events == [*TRIP, "died", "reset without converting"]
