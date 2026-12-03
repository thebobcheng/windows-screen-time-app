"""YouTube passes and evening pacing rules, independent of Qt so they can be tested anywhere.

YouTube
  * Two 20-minute passes per day, reset at local midnight.
  * A pass runs on the clock once started: it keeps counting down even when
    YouTube is not in front, exactly as if you were watching.
  * Opening YouTube with no running pass shows a 15-minute block screen. Picking
    a pass ends the block early.

Evening pacing (local time)
  20:55-20:58  40 seconds of access, then a 20-second block, repeated
  20:58-21:00  free time
  21:00-21:03  a 3-minute block
  21:03-24:00  30 seconds of access, then a 3-minute block, repeated
"""
from __future__ import annotations

import datetime as dt
import math

PASS_COUNT = 2
PASS_SECONDS = 20 * 60
BLOCKOUT_SECONDS = 15 * 60
FINAL_WARNING_SECONDS = 60
STATE_SCHEME = '2x20'


def ensure_pass_state(usage: dict, date: str | None = None) -> dict:
    """Today's pass state; resets at midnight and when upgrading from the old 8x5 scheme."""
    date = date or dt.date.today().isoformat()
    state = usage.setdefault('youtube_passes', {})
    if state.get('date') != date or state.get('scheme') != STATE_SCHEME:
        state.clear()
        state.update({'date': date, 'scheme': STATE_SCHEME, 'used': [],
                      'active': None, 'active_until': None})
    return state


def available_passes(state: dict) -> list[int]:
    used = set(state.get('used', []))
    return [i for i in range(1, PASS_COUNT + 1) if i not in used]


def pass_remaining(state: dict, now: float) -> float:
    """Seconds left on the running pass (0 when none is running)."""
    if state.get('active') is None or state.get('active_until') is None:
        return 0.0
    return max(0.0, float(state['active_until']) - float(now))


def expire_pass(state: dict, now: float) -> bool:
    """End the running pass once its 20 minutes are up. Returns True when one just ended."""
    if state.get('active') is not None and pass_remaining(state, now) <= 0:
        state['active'] = None
        state['active_until'] = None
        return True
    return False


def grant_pass(state: dict, number: int, now: float) -> bool:
    """Start an unused pass. Only one pass can run at a time."""
    try:
        number = int(number)
    except (ValueError, TypeError):
        return False
    expire_pass(state, now)
    if number not in available_passes(state) or state.get('active') is not None:
        return False
    state['used'] = list(state.get('used', [])) + [number]
    state['active'] = number
    state['active_until'] = float(now) + PASS_SECONDS
    return True


def minutes_left(state: dict, now: float) -> str:
    secs = int(math.ceil(pass_remaining(state, now)))
    return f'{secs // 60}:{secs % 60:02d}'


# ------------------------------- evening pacing -------------------------------

PACING_START = dt.time(20, 55)      # 8:55 PM
_WARMUP_END = 3 * 60                # 8:58 PM
_FREE_END = 5 * 60                  # 9:00 PM
_FIRST_BLOCK_END = 8 * 60           # 9:03 PM
_WARMUP_ACCESS, _WARMUP_CYCLE = 40, 60
_LATE_ACCESS, _LATE_CYCLE = 30, 30 + 180


def _seconds_since_start(moment: dt.datetime) -> float:
    start = moment.replace(hour=PACING_START.hour, minute=PACING_START.minute, second=0, microsecond=0)
    return (moment - start).total_seconds()


def night_active(moment: dt.datetime) -> bool:
    """8:55 PM up to midnight, local time."""
    return _seconds_since_start(moment) >= 0


def night_schedule(moment: dt.datetime) -> dict | None:
    """Current evening phase, or None outside 8:55 PM-midnight.

    Returns {'phase': 'access' | 'free' | 'block', 'block': bool, 'remaining': int}
    where `remaining` is whole seconds until the phase changes.
    """
    t = _seconds_since_start(moment)
    if t < 0:
        return None
    midnight_in = 24 * 3600 - (moment.hour * 3600 + moment.minute * 60 + moment.second + moment.microsecond / 1e6)

    def phase(name: str, until: float) -> dict:
        remaining = max(1, int(math.ceil(min(until, midnight_in))))
        return {'phase': name, 'block': name == 'block', 'remaining': remaining}

    if t < _WARMUP_END:
        within = t % _WARMUP_CYCLE
        if within < _WARMUP_ACCESS:
            return phase('access', _WARMUP_ACCESS - within)
        return phase('block', _WARMUP_CYCLE - within)
    if t < _FREE_END:
        return phase('free', _FREE_END - t)
    if t < _FIRST_BLOCK_END:
        return phase('block', _FIRST_BLOCK_END - t)
    within = (t - _FIRST_BLOCK_END) % _LATE_CYCLE
    if within < _LATE_ACCESS:
        return phase('access', _LATE_ACCESS - within)
    return phase('block', _LATE_CYCLE - within)


def upcoming_night_events(moment: dt.datetime) -> list[tuple[str, float]]:
    """Seconds until the two announced evening moments (8:55 PM start, 9:00 PM block), if still ahead today."""
    t = _seconds_since_start(moment)
    events = [('Evening pacing starts in', -t), ('Screen block starts in', _FREE_END - t)]
    return [(label, secs) for label, secs in events if secs > 0]
