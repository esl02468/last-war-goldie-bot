"""Deterministic Last War server clock and Arms Race / VS chest timing.

Server time is fixed at UTC-2. US Eastern time follows the US daylight-saving
rules in effect since 2007. No network, game input, or timezone package is needed.
Run: python event_schedule.py
"""
import argparse
import json
import math
from datetime import date, datetime, time, timedelta, timezone, tzinfo

UTC = timezone.utc
SERVER_TZ = timezone(timedelta(hours=-2), "UTC-2")
SLOT_HOURS = (0, 4, 8, 12, 16, 20)
VS_SCORING_DELAY = timedelta(minutes=5)


def _nth_sunday(year, month, n):
    first = date(year, month, 1)
    return first + timedelta(days=(6 - first.weekday()) % 7 + 7 * (n - 1))


def _transitions(year):
    return (datetime.combine(_nth_sunday(year, 3, 2), time(2)),
            datetime.combine(_nth_sunday(year, 11, 1), time(2)))


class Eastern(tzinfo):
    """US Eastern time without depending on the Windows timezone database."""

    def dst(self, dt):
        if dt is None:
            return timedelta(0)
        local = dt.replace(tzinfo=None)
        start, end = _transitions(local.year)
        hour = timedelta(hours=1)
        if local < start:
            summer = False
        elif local < start + hour:  # nonexistent spring hour
            summer = bool(dt.fold)
        elif local < end - hour:
            summer = True
        elif local < end:  # repeated autumn hour
            summer = not dt.fold
        else:
            summer = False
        return hour if summer else timedelta(0)

    def utcoffset(self, dt):
        return None if dt is None else timedelta(hours=-5) + self.dst(dt)

    def tzname(self, dt):
        return "EDT" if self.dst(dt) else "EST"

    def fromutc(self, dt):
        utc = dt.replace(tzinfo=None)
        start, end = _transitions(utc.year)
        start_utc = start + timedelta(hours=5)
        end_utc = end + timedelta(hours=4)
        if start_utc <= utc < end_utc:
            return (utc - timedelta(hours=4)).replace(tzinfo=self, fold=0)
        fold = int(end_utc <= utc < end_utc + timedelta(hours=1))
        return (utc - timedelta(hours=5)).replace(tzinfo=self, fold=fold)

    def __repr__(self):
        return "Eastern()"

    def __eq__(self, other):
        return isinstance(other, Eastern)

    def __hash__(self):
        return hash("Eastern")


ET = Eastern()


def _instant(value=None, assume=UTC):
    if value is None:
        return datetime.now(UTC)
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return datetime.fromtimestamp(value, UTC)
    if not isinstance(value, datetime):
        raise TypeError("expected a datetime or Unix timestamp")
    if value.tzinfo is None or value.utcoffset() is None:
        value = value.replace(tzinfo=assume)
    return value.astimezone(UTC)


def to_server(value=None):
    """Convert an aware datetime or Unix timestamp to server time."""
    return _instant(value).astimezone(SERVER_TZ)


def to_local(value=None):
    """Convert an aware datetime or Unix timestamp to US Eastern time."""
    return _instant(value).astimezone(ET)


def local_to_server(value):
    """Naive input is US Eastern wall time; fold selects the repeated autumn hour."""
    if isinstance(value, datetime) and (value.tzinfo is None or value.utcoffset() is None):
        start, _ = _transitions(value.year)
        if start <= value < start + timedelta(hours=1):
            raise ValueError("that Eastern time does not exist because daylight saving starts")
    return _instant(value, ET).astimezone(SERVER_TZ)


def server_to_local(value):
    """Naive input is Last War server wall time."""
    return _instant(value, SERVER_TZ).astimezone(ET)


def _number(cfg, key, default, minimum=0, maximum=240 * 60, allow_zero=False):
    raw = cfg.get(key, default)
    if isinstance(raw, bool):
        raise ValueError(f"{key} must be a number")
    value = float(raw)
    if not math.isfinite(value) or value > maximum or value < minimum or (value == 0 and not allow_zero):
        raise ValueError(f"{key} is out of range")
    return value


def options(cfg):
    mode = cfg.get("chest_schedule_mode", "periodic")
    if mode not in ("periodic", "end_of_period"):
        raise ValueError("chest_schedule_mode must be periodic or end_of_period")
    return {
        "mode": mode,
        "slot": timedelta(minutes=_number(cfg, "chest_before_slot_end_minutes", 15, maximum=240)),
        "reset": timedelta(minutes=_number(cfg, "chest_before_reset_minutes", 30, maximum=240)),
        "urgent": _number(cfg, "chest_urgent_interval_seconds", 60, maximum=86400),
        "normal": _number(cfg, "chores_interval_seconds", 180, maximum=86400, allow_zero=True),
    }


def snapshot(now=None):
    utc = _instant(now)
    server = utc.astimezone(SERVER_TZ)
    day = server.date()
    midnight = datetime.combine(day, time(0), SERVER_TZ)
    index = server.hour // 4
    start = midnight + timedelta(hours=SLOT_HOURS[index])
    end = start + timedelta(hours=4)
    reset = midnight + timedelta(days=1)
    return {
        "utc": utc,
        "server": server,
        "local": utc.astimezone(ET),
        "day_start": midnight,
        "next_reset": reset,
        "slot_index": index,
        "slot_start": start,
        "slot_end": end,
        "vs_scoring_start": midnight + VS_SCORING_DELAY,
    }


def chest_decision(cfg, queues_busy, now=None, last_check=None):
    """Return whether to check for claimable chests now. Never clicks."""
    if cfg.get("collect_event_chests", False) is not True:
        return {"action": "wait", "reason": "chest collection is off"}
    arms = bool(cfg.get("collect_arms_race_chests", True))
    vs = bool(cfg.get("collect_vs_chests", True))
    if not arms and not vs:
        return {"action": "wait", "reason": "no chest events selected"}
    snap = snapshot(now)
    utc = snap["utc"]
    try:
        opt = options(cfg)
    except (TypeError, ValueError, OverflowError) as e:
        return {"action": "wait", "reason": f"invalid chest schedule: {e}", "error": True}

    until_slot = snap["slot_end"] - utc
    until_reset = snap["next_reset"] - utc
    windows = []
    if vs and until_reset <= opt["reset"]:
        windows.append(("before daily reset", snap["next_reset"] - opt["reset"]))
    if arms and until_slot <= opt["slot"]:
        windows.append(("before Arms Race slot ends", snap["slot_end"] - opt["slot"]))
    # If only Arms Race is selected, still treat the last slot's reset as urgent
    # using the pre-reset window.
    if arms and not vs and snap["slot_end"] == snap["next_reset"] and until_reset <= opt["reset"]:
        windows.insert(0, ("before daily reset", snap["next_reset"] - opt["reset"]))

    def result(action, reason, urgent=False):
        return {"action": action, "reason": reason, "urgent": urgent}

    if not queues_busy and (cfg.get("chores_when_queues_busy", True)
                            or cfg.get("chest_collect_when_queues_busy", True)):
        return result("wait", "Goldie farming has priority", bool(windows))

    last = None if last_check is None else _instant(last_check)
    if last is not None and last > utc:
        last = None  # clock moved backwards; allow a fresh check

    if windows:
        reason = windows[0][0]
        window_start = max(w[1] for w in windows)
        if last is None or last < window_start:
            return result("collect", reason, True)
        interval = min(opt["urgent"], opt["normal"])
        if (utc - last).total_seconds() >= interval:
            return result("collect", reason, True)
        return result("wait", "already checked recently before the deadline", True)

    if opt["mode"] == "end_of_period":
        return result("wait", "waiting for the configured end-of-period window")

    # The reported five-minute delay concerns VS scoring. Defer only a VS-only
    # routine check; Arms Race checks are otherwise independent.
    if vs and not arms and utc < snap["vs_scoring_start"]:
        return result("wait", "waiting for the reported five-minute VS scoring delay")

    period_start = snap["slot_start"] if arms else snap["vs_scoring_start"]
    if last is None:
        return result("collect", "first chest check")
    if last < period_start:
        return result("collect", "new Arms Race slot" if arms else "new VS day")
    if (utc - last).total_seconds() >= opt["normal"]:
        return result("collect", "periodic chest check")
    return result("wait", "waiting for the next periodic chest check")


def _pair(dt):
    return {"server": dt.astimezone(SERVER_TZ).isoformat(), "local": dt.astimezone(ET).isoformat()}


def report(cfg=None, now=None):
    cfg = {} if cfg is None else cfg
    s = snapshot(now)
    start = s["day_start"]
    return {
        "server_time": s["server"].isoformat(),
        "local_time": s["local"].strftime("%Y-%m-%d %H:%M:%S %Z"),
        "local_time_iso": s["local"].isoformat(),
        "arms_race_slot": s["slot_index"] + 1,
        "slot_start": _pair(s["slot_start"]),
        "slot_end": _pair(s["slot_end"]),
        "next_daily_reset": _pair(s["next_reset"]),
        "vs_scoring_start": _pair(s["vs_scoring_start"]),
        "server_day_slots": [
            {"slot": i + 1, **_pair(start + timedelta(hours=h))}
            for i, h in enumerate(SLOT_HOURS)
        ],
        "collection_while_queues_busy": chest_decision(cfg, True, s["utc"]),
        "phase_theme": "Check the game; themes vary and are not hardcoded.",
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="Show server time, Eastern time, and Arms Race schedule. Does not click.")
    parser.add_argument("--at", help="ISO 8601 time with UTC offset, for example 2027-01-01T20:19:00-05:00")
    parser.add_argument("--config", help="read a JSON config file (optional)")
    parser.add_argument("--json", action="store_true", help="print JSON")
    args = parser.parse_args(argv)
    try:
        now = None
        if args.at:
            now = datetime.fromisoformat(args.at.replace("Z", "+00:00"))
            if now.tzinfo is None:
                raise ValueError("--at needs a UTC offset")
        cfg = {}
        if args.config:
            with open(args.config, encoding="utf-8-sig") as f:
                cfg = json.load(f)
        r = report(cfg, now)
    except (OSError, ValueError, TypeError, AttributeError) as e:
        parser.error(str(e))
    if args.json:
        print(json.dumps(r, indent=2))
        return 0

    def fmt(iso):
        return to_local(datetime.fromisoformat(iso)).strftime("%a %b %d, %I:%M %p %Z")

    print(f"Server time: {r['server_time']}")
    print(f"Eastern time: {r['local_time']}")
    print(f"Arms Race slot {r['arms_race_slot']} of 6 ends {fmt(r['slot_end']['local'])}")
    print(f"Next daily reset / new VS day: {fmt(r['next_daily_reset']['local'])}")
    print("Arms Race slots for the current server day:")
    for item in r["server_day_slots"]:
        h = SLOT_HOURS[item["slot"] - 1]
        print(f"  {h:02d}:00-{h + 4:02d}:00 server -> starts {fmt(item['local'])}")
    d = r["collection_while_queues_busy"]
    print(f"Chest decision with busy march queues: {d['action']} ({d['reason']})")
    print(r["phase_theme"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
