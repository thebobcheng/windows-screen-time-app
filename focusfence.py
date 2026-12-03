#!/usr/bin/env python3
"""FocusFence: screen-time tracking, blocking and breaks for Windows 10 and 11.

What it does
  * Tracks active screen time per app and per website, pausing when you are
    idle, the screen is locked, or the computer sleeps.
  * Enforces daily limits, scheduled blocks, focus lockdowns and shared time
    budgets for apps and websites, with a typed override challenge.
  * Schedules short and long breaks from active use, with a pre-warning, one
    postpone and a full-screen break that always closes on its own.
  * Gives YouTube two 20-minute passes a day and paces use from 8:55 PM.
  * Shows a large countdown in the final minute before any break or block.
  * Works with the bundled Chrome/Edge extension for exact, tab-only blocking.

How this file is organised
  1. Settings, usage storage and pure rule/timer logic (no Qt needed)
  2. Overlays and popups (break screens, override challenge, YouTube passes)
  3. Monitor: the once-per-second tracking and enforcement engine
  4. The main window, built up in layers: FocusFenceWindow (pages and
     settings) -> Pixel -> Studio -> Arcade -> Nocturne (the current look;
     colours, fonts and palettes live in focusfence_theme.py)
  5. Command-line entry points

Usage
  python focusfence.py            open the window
  python focusfence.py --help     list every command (diagnose, safe-mode, ...)
"""
from __future__ import annotations

import argparse
import secrets
import shutil
import copy
import ctypes
import datetime as dt
import hashlib
import json
import math
import os
import platform
import random
import re
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from focusfence_visuals import brand_profile, coalesce_history, ASSETS as BRAND_ICON_ASSETS
from focusfence_youtube import (YouTubeVisitGate, youtube_page_open, youtube_is_watched, is_youtube_url,
                                should_count_while_idle)
from focusfence_allowance import (ensure_pass_state, available_passes, grant_pass, expire_pass,
                                 pass_remaining, minutes_left, night_schedule, upcoming_night_events,
                                 PASS_COUNT, BLOCKOUT_SECONDS, FINAL_WARNING_SECONDS)
from focusfence_theme import (THEME_PALETTES, FONT_STYLES, CORNER_STYLES, upgrade_theme, resolve_palette,
                              set_active as set_active_palette, active as active_palette, rgba, mix,
                              fonts as theme_fonts, first_family, glow_enabled,
                              appearance as theme_appearance)
from focusfence_features import (BrowserBridge, generate_bridge_token, hostname_from_url,
    find_site_rule, append_timeline, budget_for_target, budget_usage_seconds, make_backup, restore_backup)

APP_NAME = "FocusFence"
APP_VERSION = "8.0"
CONFIG_DIR = Path(os.environ.get("APPDATA", str(Path.home() / "AppData" / "Roaming"))) / "FocusFence"
CONFIG_PATH = CONFIG_DIR / "config.json"
USAGE_PATH = CONFIG_DIR / "usage.json"
PID_PATH = CONFIG_DIR / "focusfence_background.pid"
LOG_PATH = CONFIG_DIR / "focusfence.log"
COMMAND_PATH = CONFIG_DIR / "focusfence_command.json"
GUI_ACTIVE_PATH = CONFIG_DIR / "gui_active.json"
APP_DIR = Path(__file__).resolve().parent
ASSETS_DIR = APP_DIR / "assets"

IS_WINDOWS = platform.system().lower() == "windows"

# Optional Windows-only imports. They are loaded lazily so --help still works elsewhere.
try:
    import psutil  # type: ignore
except Exception:
    psutil = None

try:
    import win32gui  # type: ignore
    import win32process  # type: ignore
    import win32con  # type: ignore
    import win32api  # type: ignore
except Exception:
    win32gui = win32process = win32con = win32api = None

try:
    import pyautogui  # type: ignore
except Exception:
    pyautogui = None

# Qt imports are optional until GUI/monitor mode.
try:
    from PySide6.QtCore import Qt, QTimer, QRect, QObject, Signal
    from PySide6.QtGui import QFont, QGuiApplication, QKeyEvent, QKeySequence, QIcon, QAction
    from PySide6.QtWidgets import (
        QApplication,
        QCheckBox,
        QComboBox,
        QDialog,
        QFrame,
        QGridLayout,
        QGroupBox,
        QHBoxLayout,
        QLabel,
        QLineEdit,
        QMainWindow,
        QMessageBox,
        QPushButton,
        QScrollArea,
        QSpinBox,
        QTableWidget,
        QTableWidgetItem,
        QTabWidget,
        QTextEdit,
        QVBoxLayout,
        QWidget, QSystemTrayIcon, QMenu,
    )
    QT_AVAILABLE = True
except Exception:  # pragma: no cover - PySide6 missing; CLI commands still work
    QT_AVAILABLE = False

    class _QtStubMeta(type):
        def __getattr__(cls, name):
            return cls

    class _QtUnavailable(metaclass=_QtStubMeta):
        """Stand-in base class so the module imports without PySide6.

        diagnose, backup-now, safe-mode and the other command-line tools must
        keep working on a machine where the GUI dependencies are broken.
        """
        def __init__(self, *args, **kwargs):
            raise RuntimeError("PySide6 is not installed. Run install.bat first.")

    def Signal(*_args, **_kwargs):  # type: ignore[no-redef]
        return None

    QApplication = None  # type: ignore
    Qt = QTimer = QRect = QObject = _QtUnavailable  # type: ignore
    QCheckBox = QComboBox = QDialog = QFrame = QGridLayout = _QtUnavailable  # type: ignore
    QGroupBox = QHBoxLayout = QLabel = QLineEdit = QMainWindow = QMessageBox = _QtUnavailable  # type: ignore
    QPushButton = QScrollArea = QSpinBox = QTableWidget = QTableWidgetItem = _QtUnavailable  # type: ignore
    QTabWidget = QTextEdit = QVBoxLayout = QWidget = QFont = QGuiApplication = _QtUnavailable  # type: ignore
    QKeyEvent = QKeySequence = QSystemTrayIcon = QMenu = QIcon = QAction = _QtUnavailable  # type: ignore
    QColor = QPainter = QPixmap = QPen = QColorDialog = QStackedWidget = _QtUnavailable  # type: ignore
    QSizePolicy = QProgressBar = _QtUnavailable  # type: ignore

# Extra Qt classes for the v8 design. Imported separately so mocked test
# environments without them still load the module.
try:
    from PySide6.QtCore import QPointF, QRectF, QPropertyAnimation, QEasingCurve
    from PySide6.QtGui import QLinearGradient, QRadialGradient, QConicalGradient, QPainterPath, QBrush
    from PySide6.QtWidgets import QGraphicsOpacityEffect
except ImportError:  # pragma: no cover
    QPointF = QRectF = QPropertyAnimation = QEasingCurve = None  # type: ignore
    QLinearGradient = QRadialGradient = QConicalGradient = QPainterPath = QBrush = None  # type: ignore
    QGraphicsOpacityEffect = None  # type: ignore

# Optional polished view controls; legacy QSpinBox fallback also supports mock tests.
try:
    from focusfence_polish import (WheelTimeSpinBox, AddRuleDialog, ArcadeButton,
                                   HoverStyler, accent_color, ToggleSwitch)
except ImportError:
    WheelTimeSpinBox = QSpinBox
    AddRuleDialog = ArcadeButton = HoverStyler = ToggleSwitch = None
    def accent_color(theme=None):
        return '#AD86FF'

# Every on/off setting uses the same switch control; mock Qt falls back to QCheckBox.
SwitchControl = ToggleSwitch if ToggleSwitch is not None else QCheckBox

DEFAULT_CONFIG: Dict[str, Any] = {
    "version": APP_VERSION,
    "theme": {
        "preset": "violet",
        "design": "v8",
        "accent": "#8C7BFF",
        "accent2": "#5CC8FF",
        "background": "#0B0D1A",
        "panel": "#141829",
        "text": "#ECEEFA",
        "muted": "#959CB8",
        "app_pixel_background": False,
        "wallpaper_enabled": False,
        "wallpaper_original": "",
        "glass_alpha": 100,
    },
    "tracking": {
        "track_everything": True,
        "count_override_time": True,
        "count_unknown_apps": True,
        "tick_seconds": 1,
        "sleep_gap_seconds": 25,
        "pause_when_idle": True,
        "idle_after_seconds": 120,
        "pause_when_locked": True,
        "ignore_focusfence_windows": True,
    },
    "background": {
        "keep_running_after_close": False,
        "track_usage": True,
        "breaks": True,
        "scheduled_blocks": True,
    },
    "browser_bridge": {"enabled": True, "port": 43847, "token": ""},
    # Informational only: the YouTube pass rules are fixed in focusfence_allowance.py.
    "youtube_reflection": {
        "daily_passes": 2,
        "pass_minutes": 20,
        "block_minutes": 15,
        "warning_seconds": 60,
    },
    "budgets": {},
    "tray": {"enabled": True},
    "safe_mode_until": None,
    "appearance": {"pixel_borders": True, "font_style": "modern", "compact_mode": False,
                   "animations": True, "border_width": 1, "widget_scale_percent": 100,
                   "cat_animation_enabled": True,   # animated dashboard header
                   "corner_style": "round", "page_transitions": True,
                   "glow_effects": True, "reduced_motion": False},
    "apps": {
        "discord.exe": {
            "display_name": "Discord",
            "limit_minutes": 30,
            "action": "window-overlay",
            "entry_gate": False,
            "message": "Are you sure you want to open {target} right now?",
            "override_allowed": True,
        },
        "steam.exe": {
            "display_name": "Steam",
            "limit_minutes": 30,
            "action": "window-overlay",
            "entry_gate": False,
            "message": "Are you sure you want to open {target} right now?",
            "override_allowed": True,
        },
    },
    "websites": {
        "youtube": {
            "display_name": "YouTube",
            "limit_minutes": 45,
            "action": "redirect-tab",
            "entry_gate": False,
            "message": "Are you sure you want to use {target} right now?",
            "override_allowed": True,
        },
        "reddit": {
            "display_name": "Reddit",
            "limit_minutes": 30,
            "action": "redirect-tab",
            "entry_gate": False,
            "message": "Are you sure you want to use {target} right now?",
            "override_allowed": True,
        },
    },
    "breaks": {
        "enabled": True,
        "first_after_minutes": 45,
        "repeat_every_minutes": 45,
        "pre_warning_minutes": 5,
        "reset_after_idle_enabled": True,
        "reset_after_idle_minutes": 5,
        "break_duration_seconds": 30,
        "warning_popup_percent": 50,
        "overlay_mode": "screen-overlay",
        "button_delay_seconds": 0,
        "postpone_minutes": 5,
        "mini_timer_visible": True,
        "mini_timer_position": None,
        "postpone_max_minutes": 10,
        "allow_one_postpone": True,
        "show_stop_button": True,
        "message": "Time for a real break. Look away from the screen and reset.",
        "warning_message": "Break soon. Wrap up what you are doing now.",
    },
    "long_breaks": {
        "enabled": True,
        "after_minutes": 60,
        "schedule_mode": "after_minutes",
        "every_n_short_breaks": 3,
        "duration_minutes": 5,
        "pre_warning_minutes": 5,
        "message": "Long break time. Step away for a real reset.",
    },
    "session_timer": {
        "work_minutes": 20,
        "break_minutes": 5,
        "warning_minutes_1": 5,
        "warning_minutes_2": 1,
    },
    "reminders": {
        "total_enabled": True,
        "per_app_site_enabled": True,
        "threshold_minutes": [15, 30, 45, 60, 120],
        "popup_seconds": 8,
    },
    "overuse": {
        "enabled": False,
        "threshold_hours": 4.0,
        "flash_seconds": 5,
        "repeat_seconds": 20,
        "message": "You are over your screen-time cap. Close this and do something offline.",
        "hard_block": False,
    },
    "bypass": {
        "enabled": True,
        "override_minutes": 10,
        "button_delay_seconds": 5,
        "cooldown_minutes": 5,
        "password": "",
        "prompt_template": (
            "I am choosing to override FocusFence for {target} for {duration} minutes.\n\n"
            "I understand this still counts toward total screen time and break reminders.\n\n"
            "Today's code is {code}."
        ),
        "gate_grace_minutes": 20,
    },
    "schedules": [],
    "downtime": {
        "active_until": None,
        "targets": ["youtube", "reddit", "discord.exe", "steam.exe"],
        "lock_settings": True,
        "action": "redirect-tab",
    },
    "protection_lock": {
        "settings_locked_until": None,
        "require_override_to_change_limits": False,
    },
}


LOG_MAX_BYTES = 1_000_000


def log(msg: str) -> None:
    """Append to focusfence.log, keeping one previous file once it reaches ~1 MB."""
    try:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        if LOG_PATH.exists() and LOG_PATH.stat().st_size > LOG_MAX_BYTES:
            os.replace(LOG_PATH, LOG_PATH.with_suffix(".log.1"))
        with LOG_PATH.open("a", encoding="utf-8") as f:
            f.write(f"{dt.datetime.now().isoformat(timespec='seconds')} {msg}\n")
    except Exception:
        pass


def deep_merge(base: Dict[str, Any], incoming: Dict[str, Any]) -> Dict[str, Any]:
    out = copy.deepcopy(base)
    for k, v in incoming.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def load_config() -> Dict[str, Any]:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    if not CONFIG_PATH.exists():
        cfg = copy.deepcopy(DEFAULT_CONFIG)
        cfg["browser_bridge"]["token"] = generate_bridge_token()
        save_config(cfg)
        return cfg
    try:
        data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        cfg = deep_merge(DEFAULT_CONFIG, data)
        if not cfg.get("browser_bridge", {}).get("token"):
            cfg["browser_bridge"]["token"] = generate_bridge_token()
            save_config(cfg)
        # v8 redesign: move saved colours and fonts to the new dark design once.
        old_theme = data.get('theme', {}) if isinstance(data.get('theme'), dict) else {}
        if old_theme.get('design') != 'v8':
            cfg['theme'].pop('design', None)  # merged in from the defaults; not yet upgraded
            upgrade_theme(cfg['theme'])
            appearance = cfg.setdefault('appearance', {})
            if appearance.get('font_style') not in FONT_STYLES:
                appearance['font_style'] = 'modern'
            appearance['border_width'] = 1
            appearance['animations'] = True
            save_config(cfg)
        # v3 safety migration: v2 could show a break overlay that felt trapped.
        # Keep the postpone button visible/enabled immediately unless the user
        # changes it again in the Breaks tab.
        if str(data.get("version", "")).startswith("Windows v2"):
            cfg.setdefault("breaks", {})["button_delay_seconds"] = 0
            cfg["version"] = APP_VERSION
            save_config(cfg)
        else:
            cfg["version"] = APP_VERSION
        return cfg
    except Exception as e:
        backup = CONFIG_PATH.with_suffix(f".broken-{int(time.time())}.json")
        try:
            CONFIG_PATH.rename(backup)
        except Exception:
            pass
        log(f"Config broken; reset. Error: {e}")
        cfg = copy.deepcopy(DEFAULT_CONFIG)
        cfg["browser_bridge"]["token"] = generate_bridge_token()
        save_config(cfg)
        return cfg


def save_config(cfg: Dict[str, Any]) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    tmp = CONFIG_PATH.with_suffix(".tmp")
    cfg = copy.deepcopy(cfg)
    cfg["version"] = APP_VERSION
    tmp.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    os.replace(tmp, CONFIG_PATH)


def today_key() -> str:
    return dt.date.today().isoformat()


def now_iso() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


def parse_iso(value: Any) -> Optional[dt.datetime]:
    if not value:
        return None
    try:
        return dt.datetime.fromisoformat(str(value))
    except Exception:
        return None


def is_future_iso(value: Any) -> bool:
    t = parse_iso(value)
    return bool(t and t > dt.datetime.now())


def load_usage() -> Dict[str, Any]:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    default = {
        "days": {},
        "overrides": {},
        "entry_gate_grace": {},
        "break_state": {
            "date": today_key(),
            "next_due_at": None,
            "active_since_break_seconds": 0,
            "active_since_long_break_seconds": 0,
            "short_breaks_since_long": 0,
            "work_session_fresh": True,
            "last_break_active_wall_at": None,
            "waiting_for_activity": True,
            "long_break_warning_id": None,
            "long_breaks_shown_today": 0,
            "breaks_shown_today": 0,
            "current_break_id": None,
            "current_break_type": None,
            "postponed_break_id": None,
            "postponed_until": None,
            "postponed_extra_seconds": 0,
            "warning_break_id": None,
            "warning_ignored_break_id": None,
            "break_block_active_id": None,
            "last_break_completed": None,
        },
        "reminders_shown": {},
        "overuse": {"last_flash_at": None},
        "session_timer": {"active": False, "remaining_active_seconds": 1200, "work_seconds": 1200, "break_seconds": 300, "warning_minutes": [5, 1], "shown_warnings": [], "cycle": 0},
    }
    if not USAGE_PATH.exists():
        save_usage(default)
        return default
    try:
        data = json.loads(USAGE_PATH.read_text(encoding="utf-8"))
        return deep_merge(default, data)
    except Exception as e:
        backup = USAGE_PATH.with_suffix(f".broken-{int(time.time())}.json")
        try:
            USAGE_PATH.rename(backup)
        except Exception:
            pass
        log(f"Usage broken; reset. Error: {e}")
        save_usage(default)
        return default


def save_usage(data: Dict[str, Any]) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    # Archive closed days independently so months of detailed activity do not
    # bloat the JSON file rewritten by the active-use timer every few seconds.
    archive_dir = CONFIG_DIR / 'timeline_archive'
    for key, day in data.get('days', {}).items():
        if key == today_key() or not isinstance(day, dict):
            continue
        try:
            dt.date.fromisoformat(key)
        except (TypeError, ValueError):
            continue
        spans = day.get('timeline')
        if spans:
            archive_dir.mkdir(parents=True, exist_ok=True)
            archive = archive_dir / f'{key}.json'
            tmp_archive = archive.with_suffix('.tmp')
            tmp_archive.write_text(json.dumps(spans, separators=(',', ':')), encoding='utf-8')
            os.replace(tmp_archive, archive)
            day.pop('timeline', None)
        # Keep compact historical app/site usage but drop per-window title detail.
        day.pop('windows', None)
    tmp = USAGE_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, separators=(',', ':')), encoding="utf-8")
    os.replace(tmp, USAGE_PATH)


def write_command(command: str) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    COMMAND_PATH.write_text(json.dumps({"cmd": command, "ts": now_iso()}, indent=2), encoding="utf-8")


def disable_breaks_today_command() -> None:
    usage = load_usage()
    state = usage.setdefault("break_state", {})
    state["date"] = today_key()
    state["disabled_until_date"] = today_key()
    state["current_break_id"] = None
    state["postponed_until"] = None
    save_usage(usage)
    write_command("disable_breaks_today")


def set_breaks_enabled(enabled: bool) -> None:
    cfg = load_config()
    cfg.setdefault("breaks", {})["enabled"] = bool(enabled)
    save_config(cfg)
    write_command("breaks_on" if enabled else "breaks_off")


def ensure_today(data: Dict[str, Any]) -> Dict[str, Any]:
    day = today_key()
    if day not in data.setdefault("days", {}):
        data["days"][day] = {
            "total_seconds": 0,
            "apps": {},
            "websites": {},
            "windows": {},
            "last_updated": now_iso(),
        }
    return data["days"][day]


def fmt_seconds(seconds: float) -> str:
    seconds = int(max(0, seconds))
    h = seconds // 3600
    m = (seconds % 3600) // 60
    s = seconds % 60
    if h:
        return f"{h}h {m:02d}m"
    if m:
        return f"{m}m {s:02d}s"
    return f"{s}s"


def smart_break_plan(cfg: Dict[str, Any], usage: Dict[str, Any]) -> Dict[str, Any]:
    """Pure active-time schedule. A long break REPLACES a regular slot.

    In after_minutes mode, align a long break to the first short-break slot
    at or after its active-use threshold. This avoids a long break only ten
    minutes after a normal one (for 20-minute regular intervals).
    In every_n mode, the Nth regular slot is a long break instead.
    """
    br = cfg.get('breaks', {})
    lb = cfg.get('long_breaks', {})
    state = usage.get('break_state', {})
    if state.get('date') != today_key():
        state = {}
    ordinary_on = bool(br.get('enabled', True)) and state.get('disabled_until_date') != today_key()
    long_on = bool(lb.get('enabled', False)) and state.get('disabled_until_date') != today_key()
    mode = str(lb.get('schedule_mode', 'after_minutes'))
    repeat = max(60, int(br.get('repeat_every_minutes', 45)) * 60)
    first = max(60, int(br.get('first_after_minutes', 45)) * 60)
    elapsed = max(0.0, float(state.get('active_since_break_seconds', 0) or 0))
    regular_target = first if int(state.get('breaks_shown_today', 0) or 0) == 0 or state.get('work_session_fresh') else repeat
    regular_target += max(0.0, float(state.get('postponed_extra_seconds', 0) or 0))
    regular_remaining = max(0.0, regular_target - elapsed)
    long_elapsed = max(0.0, float(state.get('active_since_long_break_seconds', 0) or 0))
    long_target = max(60, int(lb.get('after_minutes', 60)) * 60)
    long_remaining = max(0.0, long_target - long_elapsed)
    plan = {'kind': None, 'remaining': None, 'regular_remaining': regular_remaining if ordinary_on else None,
            'long_remaining': None, 'next_regular_kind': 'normal', 'mode': mode}
    if ordinary_on:
        plan['kind'] = 'normal'
        plan['remaining'] = regular_remaining
        if long_on:
            if mode == 'every_n_short_breaks':
                n = max(1, int(lb.get('every_n_short_breaks', 3)))
                completed = max(0, int(state.get('short_breaks_since_long', 0) or 0))
                slots_to_long = max(1, n - completed)
                due = regular_remaining + (slots_to_long - 1) * repeat
            else:
                # Long threshold occurs in active time; only begin the long
                # break when the next regular slot is reached.
                slots_after_next = max(0, int(math.ceil((long_remaining - regular_remaining - 0.000001) / repeat)))
                due = regular_remaining + slots_after_next * repeat
            plan['long_remaining'] = due
            if due <= regular_remaining + 0.000001:
                plan['kind'] = 'long'
                plan['next_regular_kind'] = 'long'
    elif long_on and mode != 'every_n_short_breaks':
        # Existing stand-alone long break option continues to work even with
        # short breaks disabled, including the one-time postpone action.
        long_remaining += max(0.0, float(state.get('postponed_extra_seconds', 0) or 0))
        plan['kind'] = 'long'
        plan['remaining'] = long_remaining
        plan['long_remaining'] = long_remaining
    return plan


def reset_break_work_session(state: Dict[str, Any]) -> None:
    """Reset only work-session timers, not history/daily usage or overrides."""
    state['active_since_break_seconds'] = 0.0
    state['active_since_long_break_seconds'] = 0.0
    state['short_breaks_since_long'] = 0
    state['work_session_fresh'] = True
    state['current_break_id'] = None
    state['warning_break_id'] = None
    state['warning_ignored_break_id'] = None
    state['long_break_warning_id'] = None
    state['postponed_break_id'] = None
    state['postponed_until'] = None
    state['postponed_extra_seconds'] = 0
    state['next_due_at'] = None


def next_break_countdown(cfg: Dict[str, Any], usage: Dict[str, Any], *, in_break: bool = False) -> Tuple[str, Optional[int]]:
    """Show the next actual scheduled break, including long replacements."""
    if in_break:
        return 'Break in progress', None
    until = parse_iso(cfg.get('safe_mode_until'))
    if until and until > dt.datetime.now():
        return 'Safe mode: no breaks', None
    state = usage.get('break_state', {})
    plan = smart_break_plan(cfg, usage)
    candidates = [plan['remaining']] if plan['remaining'] is not None else []
    session = usage.get('session_timer', {})
    if session.get('active', False):
        candidates.append(float(session.get('remaining_active_seconds', session.get('work_seconds', 1200)) or 0))
    if not candidates:
        return 'Breaks off', None
    if state.get('date') == today_key() and state.get('waiting_for_activity'):
        return 'Ready when you return', None
    remaining = max(0, int(math.ceil(min(candidates))))
    minutes_left, seconds_left = divmod(remaining, 60)
    if minutes_left >= 60:
        hours_left, minutes_left = divmod(minutes_left, 60)
        return f'Next break in {hours_left}h {minutes_left:02d}m', remaining
    return f'Next break in {minutes_left:02d}m {seconds_left:02d}s', remaining

def positioned_mini_timer(saved_position: Any, displays: List[Tuple[int, int, int, int]], width: int, height: int) -> Tuple[int, int]:
    """Place a draggable widget on its saved display, not always the primary."""
    if not displays:
        return (0, 0)
    if not isinstance(saved_position, dict) or not all(isinstance(saved_position.get(k), int) for k in ('x', 'y')):
        x, y, w, h = displays[0]
        return (x + max(0, w - width - 22), y + 20)
    px, py = saved_position['x'], saved_position['y']
    def distance(display: Tuple[int, int, int, int]) -> int:
        x, y, w, h = display
        # The window's saved top-left point belongs to whichever screen is closest.
        dx = max(x-px, 0, px-(x+w-1))
        dy = max(y-py, 0, py-(y+h-1))
        return dx*dx + dy*dy
    x, y, w, h = min(displays, key=distance)
    return (min(max(px, x), x + max(0, w-width)),
            min(max(py, y), y + max(0, h-height)))


def parse_minutes_list(value: Any) -> List[int]:
    if isinstance(value, list):
        raw = value
    else:
        raw = str(value or "").replace(";", ",").split(",")
    out: List[int] = []
    for x in raw:
        try:
            n = int(float(str(x).strip()))
            if n > 0 and n not in out:
                out.append(n)
        except Exception:
            pass
    return sorted(out)


@dataclass
class ActiveWindow:
    hwnd: int = 0
    title: str = ""
    process_name: str = ""
    exe: str = ""
    pid: int = 0
    rect: Tuple[int, int, int, int] = (100, 100, 800, 600)
    error: str = ""

    @property
    def app_key(self) -> str:
        return (self.process_name or Path(self.exe).name or "unknown").lower()


def detect_active_window() -> ActiveWindow:
    if not IS_WINDOWS:
        return ActiveWindow(error="This build needs Windows active-window APIs.")
    if win32gui is None or win32process is None or psutil is None:
        return ActiveWindow(error="Missing dependencies. Run install.bat or pip install -r requirements.txt.")
    try:
        hwnd = win32gui.GetForegroundWindow()
        if not hwnd:
            return ActiveWindow(error="No foreground window detected.")
        title = win32gui.GetWindowText(hwnd) or ""
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        process_name = "unknown.exe"
        exe = ""
        try:
            p = psutil.Process(pid)
            process_name = p.name()
            exe = p.exe()
        except Exception:
            pass
        rect = win32gui.GetWindowRect(hwnd)
        return ActiveWindow(hwnd=hwnd, title=title, process_name=process_name, exe=exe, pid=pid, rect=rect)
    except Exception as e:
        return ActiveWindow(error=str(e))


class LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]


def idle_seconds() -> float:
    if not IS_WINDOWS:
        return 0.0
    try:
        lii = LASTINPUTINFO()
        lii.cbSize = ctypes.sizeof(LASTINPUTINFO)
        ctypes.windll.user32.GetLastInputInfo(ctypes.byref(lii))
        millis = (int(ctypes.windll.kernel32.GetTickCount()) - int(lii.dwTime)) & 0xFFFFFFFF
        return max(0.0, millis / 1000.0)
    except Exception:
        return 0.0


def looks_locked(active: ActiveWindow) -> bool:
    name = active.app_key
    title = (active.title or "").lower()
    locked_processes = {"lockapp.exe", "logonui.exe", "winlogon.exe", "logonux.exe"}
    if name in locked_processes:
        return True
    if "windows default lock screen" in title or "lock screen" in title:
        return True
    return False


def should_pause_tracking(cfg: Dict[str, Any], active: ActiveWindow, elapsed: float) -> Tuple[bool, str]:
    tr = cfg.get("tracking", {})
    if elapsed > float(tr.get("sleep_gap_seconds", 25)):
        return True, f"resumed after a sleep/gap of {int(elapsed)}s"
    if tr.get("pause_when_idle", True):
        idle_after = int(tr.get("idle_after_seconds", 120))
        idle = idle_seconds()
        if idle >= idle_after:
            return True, f"idle for {fmt_seconds(idle)}"
    if tr.get("pause_when_locked", True) and looks_locked(active):
        return True, "session appears locked"
    return False, ""


def target_matches(pattern: Any, target: Any) -> bool:
    """Whether a rule pattern (from downtime targets or category schedules) names `target`.

    Exact names always match. "discord" matches the app discord.exe; "youtube"
    matches the website rule youtube.com and vice versa. Unlike plain substring
    matching, a short pattern such as "x" or "edge" never catches unrelated
    targets like "netflix" or "msedge.exe".
    """
    p = str(pattern or "").strip().lower()
    t = str(target or "").strip().lower()
    if not p or not t:
        return False
    if p == t:
        return True
    if p.endswith(".exe") or t.endswith(".exe"):
        return p.removesuffix(".exe") == t.removesuffix(".exe")
    p, t = p.removeprefix("www."), t.removeprefix("www.")
    if p == t or t.endswith("." + p) or p.endswith("." + t):
        return True
    # One side is a bare site name, the other a domain: compare brand labels.
    if ("." in p) != ("." in t):
        return p.split(".")[0] == t.split(".")[0]
    return False


def title_mentions(title_lower: str, needle: Any) -> bool:
    """Whole-word match of a site keyword inside a browser window title.

    Title matching is only a fallback for browsers without the companion
    extension, so it is deliberately strict: single letters never match, and
    "reddit" does not match "Unreddited notes".
    """
    needle = str(needle or "").strip().lower()
    if len(needle) < 2:
        return False
    return re.search(r"(?<![a-z0-9])" + re.escape(needle) + r"(?![a-z0-9])", title_lower) is not None


def matched_website(cfg: Dict[str, Any], title: str, process_name: Optional[str] = None) -> Optional[Tuple[str, Dict[str, Any]]]:
    if process_name is not None and process_name.lower() not in BROWSER_PROCESSES:
        return None
    lower = (title or "").lower()
    rules = dict(cfg.get("websites", {}))
    for schedule in cfg.get("schedules", []):
        if schedule.get("kind") == "website":
            key = str(schedule.get("target", "")).strip().lower()
            if key:
                rules.setdefault(key, {"display_name": key, "action": "redirect-tab", "limit_minutes": 0})
    if is_future_iso(cfg.get("downtime", {}).get("active_until")):
        for key in cfg.get("downtime", {}).get("targets", []):
            key = str(key).strip().lower()
            if key and key != "everything" and not key.endswith(".exe"):
                rules.setdefault(key, {"display_name": key, "action": "redirect-tab", "limit_minutes": 0})
    # Longest keys first, so "music.youtube.com" wins over "youtube".
    for key, rule in sorted(rules.items(), key=lambda item: -len(item[0])):
        # Browser *title* only: not reliable enough for security-critical blocking.
        names = {key.lower(), str(rule.get("display_name", "")).lower()}
        if "." in key:
            names.add(key.lower().removeprefix("www.").split(".")[0])  # reddit.com -> reddit
        if any(title_mentions(lower, name) for name in names):
            return key.lower(), rule
    return None


def key_for(kind: str, target: str) -> str:
    return f"{kind}:{target.lower()}"


def current_override_active(usage: Dict[str, Any], kind: str, target: str) -> bool:
    item = usage.get("overrides", {}).get(key_for(kind, target))
    return is_future_iso(item.get("until") if isinstance(item, dict) else item)


def set_override(usage: Dict[str, Any], kind: str, target: str, minutes: int) -> None:
    until = dt.datetime.now() + dt.timedelta(minutes=max(1, minutes))
    usage.setdefault("overrides", {})[key_for(kind, target)] = {"until": until.isoformat(timespec="seconds")}
    save_usage(usage)


def gate_grace_active(usage: Dict[str, Any], kind: str, target: str) -> bool:
    item = usage.get("entry_gate_grace", {}).get(key_for(kind, target))
    return is_future_iso(item)


def set_gate_grace(usage: Dict[str, Any], kind: str, target: str, minutes: int) -> None:
    until = dt.datetime.now() + dt.timedelta(minutes=max(1, minutes))
    usage.setdefault("entry_gate_grace", {})[key_for(kind, target)] = until.isoformat(timespec="seconds")
    save_usage(usage)


def generated_code(kind: str, target: str, minutes: int) -> str:
    seed = f"{today_key()}|{kind}|{target.lower()}|{minutes}|FocusFence"
    digest = hashlib.sha256(seed.encode("utf-8")).hexdigest().upper()
    return f"{digest[0:4]}-{digest[8:12]}-{digest[16:20]}"


def challenge_text(cfg: Dict[str, Any], kind: str, target: str, minutes: Optional[int] = None) -> str:
    bp = cfg.get("bypass", {})
    duration = int(minutes if minutes is not None else bp.get("override_minutes", 10))
    code = generated_code(kind, target, duration)
    template = bp.get("prompt_template") or DEFAULT_CONFIG["bypass"]["prompt_template"]
    variables = {"target": target, "kind": kind, "duration": duration,
                 "date": today_key(), "time": dt.datetime.now().strftime("%H:%M"), "code": code}
    try:
        return template.format(**variables)
    except (KeyError, ValueError, IndexError):
        return f"{template}\n\nCode: {code}"


def maybe_focus_window(hwnd: int) -> None:
    if not IS_WINDOWS or not hwnd or win32gui is None:
        return
    try:
        if win32gui.IsIconic(hwnd):
            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        win32gui.SetForegroundWindow(hwnd)
    except Exception:
        pass


BROWSER_PROCESSES = {
    "chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "chromium.exe",
    "vivaldi.exe", "opera.exe", "opera_gx.exe", "waterfox.exe",
}


def send_tab_action(hwnd: int, action: str) -> bool:
    """Best effort, only when the expected browser window is foreground.

    NOTE: title matching is heuristic. For reliable per-URL blocking use a
    companion browser extension; Windows cannot inspect arbitrary tab URLs.
    """
    if not IS_WINDOWS or not hwnd or pyautogui is None or win32gui is None:
        log("tab action unavailable: missing Windows APIs or pyautogui")
        return False
    try:
        maybe_focus_window(hwnd)
        time.sleep(0.12)
        if win32gui.GetForegroundWindow() != hwnd:
            log("tab action aborted: browser not foreground, refusing to send keys")
            return False
        if action == "close-tab":
            pyautogui.hotkey("ctrl", "w")
        elif action == "redirect-tab":
            pyautogui.hotkey("ctrl", "l")
            time.sleep(0.12)
            if win32gui.GetForegroundWindow() != hwnd:
                log("tab redirect aborted: window changed while focusing address bar")
                return False
            pyautogui.write("about:blank", interval=0)
            pyautogui.press("enter")
        else:
            return False
        return True
    except Exception as e:
        log(f"tab action failed: {e}")
        return False


def close_window(hwnd: int) -> bool:
    if win32gui is None or win32con is None or not hwnd:
        return False
    try:
        win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
        return True
    except Exception as e:
        log(f"close window failed: {e}")
        return False


def kill_process(pid: int) -> bool:
    if not pid or psutil is None:
        return False
    try:
        psutil.Process(pid).terminate()
        return True
    except Exception as e:
        log(f"kill process failed: {e}")
        return False


def schedule_is_active(s: Dict[str, Any], when: Optional[dt.datetime] = None) -> bool:
    if not s.get("enabled", True):
        return False
    when = when or dt.datetime.now()
    days = [str(x).lower()[:3] for x in s.get("days", [])]
    names = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
    try:
        start_h, start_m = [int(x) for x in str(s.get("start", "00:00")).split(":")[:2]]
        end_h, end_m = [int(x) for x in str(s.get("end", "23:59")).split(":")[:2]]
        if not (0 <= start_h < 24 and 0 <= end_h < 24 and 0 <= start_m < 60 and 0 <= end_m < 60):
            return False
        current = when.hour * 60 + when.minute
        start = start_h * 60 + start_m
        end = end_h * 60 + end_m
        today_ok = not days or names[when.weekday()] in days
        yesterday_ok = not days or names[(when.weekday() - 1) % 7] in days
        if end <= start:
            return (today_ok and current >= start) or (yesterday_ok and current < end)
        return today_ok and start <= current < end
    except (ValueError, TypeError, IndexError):
        return False


def matching_schedule(cfg: Dict[str, Any], kind: str, target: str) -> Optional[Dict[str, Any]]:
    now = dt.datetime.now()
    for s in cfg.get("schedules", []):
        if not schedule_is_active(s, now):
            continue
        sk = str(s.get("kind", "")).lower()
        st = str(s.get("target", "")).lower()
        if sk == "everything" and kind == "everything":
            return s
        if sk == kind and (not st or st == target.lower()):
            return s
        if sk == "category":
            targets = [str(x).strip().lower() for x in s.get("targets", [])]
            targets.extend(x.strip().lower() for x in str(s.get("target", "")).split(",") if x.strip())
            if any(target_matches(t, target) for t in targets):
                return s
    return None


def downtime_active_for(cfg: Dict[str, Any], kind: str, target: str) -> bool:
    dt_cfg = cfg.get("downtime", {})
    if not is_future_iso(dt_cfg.get("active_until")):
        return False
    targets = [str(x).lower() for x in dt_cfg.get("targets", [])]
    if "everything" in targets:
        return True
    return any(target_matches(t, target) for t in targets)


def record_usage(cfg: Dict[str, Any], usage: Dict[str, Any], active: ActiveWindow, elapsed: float, website_key: Optional[str]) -> None:
    elapsed = max(0.0, min(float(elapsed), 5.0))
    if elapsed <= 0:
        return
    day = ensure_today(usage)
    if cfg.get("tracking", {}).get("track_everything", True):
        day["total_seconds"] = float(day.get("total_seconds", 0)) + elapsed
    app_key = active.app_key or "unknown.exe"
    apps = day.setdefault("apps", {})
    apps[app_key] = float(apps.get(app_key, 0)) + elapsed
    if active.title:
        wkey = active.title[:120]
        windows = day.setdefault("windows", {})
        windows[wkey] = float(windows.get(wkey, 0)) + elapsed
    if website_key:
        sites = day.setdefault("websites", {})
        sites[website_key] = float(sites.get(website_key, 0)) + elapsed
    # Real per-hour chart data, not fabricated bars. Each active tick counts once.
    bucket = str(dt.datetime.now().hour)
    by_hour = day.setdefault("hourly_seconds", {})
    if cfg.get("tracking", {}).get("track_everything", True):
        by_hour[bucket] = float(by_hour.get(bucket, 0)) + elapsed
    append_timeline(day, app_key, website_key or "", elapsed)
    day["last_updated"] = now_iso()


def reset_today() -> None:
    usage = load_usage()
    day = today_key()
    usage.setdefault("days", {})[day] = {
        "total_seconds": 0,
        "apps": {},
        "websites": {},
        "windows": {},
        "last_updated": now_iso(),
    }
    save_usage(usage)


def enable_safe_mode(minutes: int = 60) -> None:
    cfg=load_config()
    cfg['safe_mode_until']=(dt.datetime.now()+dt.timedelta(minutes=minutes)).isoformat(timespec='seconds')
    save_config(cfg)
    write_command('close_break')


def restore_access() -> None:
    cfg = load_config()
    usage = load_usage()
    usage["overrides"] = {}
    usage["entry_gate_grace"] = {}
    cfg["downtime"]["active_until"] = None
    cfg["protection_lock"]["settings_locked_until"] = None
    # Emergency recovery must also work when a total-time hard cap is active.
    cfg.setdefault("overuse", {})["enabled"] = False
    cfg.setdefault("overuse", {})["hard_block"] = False
    save_usage(usage)
    save_config(cfg)


# ----------------------------- Overlays and popups -----------------------------

WINDOWS_QSS = """
QWidget { background: #07111f; color: #ecfff7; font-family: Segoe UI, Arial; font-size: 10.5pt; }
QMainWindow { background: #07111f; }
QFrame, QGroupBox { background: #0d1b2f; border: 1px solid #1b3655; border-radius: 14px; padding: 10px; }
QGroupBox::title { subcontrol-origin: margin; left: 12px; padding: 0 6px; color: #21f59b; }
QPushButton { background: #102945; border: 1px solid #245477; border-radius: 10px; padding: 8px 12px; }
QPushButton:hover { background: #14395f; border-color: #21f59b; }
QPushButton:pressed { background: #0d2036; }
QPushButton:disabled { background: #162235; color: #71899b; border-color: #26374a; }
QLineEdit, QTextEdit, QSpinBox, QComboBox { background: #071827; color: #ecfff7; border: 1px solid #254761; border-radius: 9px; padding: 6px; selection-background-color: #21f59b; selection-color: #07111f; }
QTabWidget::pane { border: 1px solid #1b3655; border-radius: 12px; }
QTabBar::tab { background: #0d1b2f; padding: 10px 14px; border: 1px solid #1b3655; border-bottom: none; border-top-left-radius: 10px; border-top-right-radius: 10px; }
QTabBar::tab:selected { background: #102945; color: #21f59b; }
QTableWidget { gridline-color: #1b3655; background: #071827; alternate-background-color: #0a1c2e; }
QHeaderView::section { background: #102945; color: #ecfff7; padding: 6px; border: 1px solid #1b3655; }
QCheckBox { spacing: 8px; }
"""


class ChallengeEdit(QTextEdit):
    """Multiline human-typed challenge; reject paste/drop/context-menu insertion."""
    def __init__(self):
        super().__init__()
        self.setAcceptRichText(False)
        self.setAcceptDrops(False)
        self.setContextMenuPolicy(Qt.NoContextMenu)
        self.setMinimumHeight(115)
        self.setMaximumHeight(150)

    def insertFromMimeData(self, source) -> None:  # type: ignore[override]
        return  # no drag/drop or clipboard text insertion

    def keyPressEvent(self, event: QKeyEvent) -> None:  # type: ignore[override]
        if event.matches(QKeySequence.Paste):
            return
        if event.modifiers() & Qt.ControlModifier and event.key() == Qt.Key_V:
            return
        if event.modifiers() & Qt.ShiftModifier and event.key() == Qt.Key_Insert:
            return
        super().keyPressEvent(event)


def popup_style(object_name: str, radius: int = 16, border: bool = True) -> str:
    """Stylesheet for a floating FocusFence window, in the active palette."""
    p = active_palette()
    body, display, numbers = theme_fonts()
    edge = f"border:1px solid {p['border_strong']};" if border else 'border:0;'
    return (f"QWidget#{object_name} {{ background-color:{p['panel']}; color:{p['text']}; {edge} border-radius:{radius}px; }}"
            f"QWidget#{object_name} QLabel {{ background:transparent; border:0; color:{p['text']}; font-family:{body}; }}"
            f"QWidget#{object_name} QPushButton {{ background-color:{p['surface2']}; color:{p['text']}; border:1px solid {p['border']};"
            f" border-radius:10px; padding:11px 18px; font:600 10pt {body}; }}"
            f"QWidget#{object_name} QPushButton:hover {{ border-color:{p['accent']}; background-color:{p['surface3']}; }}"
            f"QWidget#{object_name} QPushButton:disabled {{ color:{p['faint']}; }}")


def display_font(size: int, weight=None):
    font = QFont(first_family(theme_fonts()[1]), size)
    if weight is not None:
        font.setWeight(weight)
    return font


class BaseOverlay(QWidget):
    def __init__(self, rect: Tuple[int, int, int, int], cfg: Dict[str, Any]):
        super().__init__()
        self.cfg = cfg
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_DeleteOnClose, True)
        self.setGeometry(self.qt_rect(rect))
        pal = active_palette()
        self.setObjectName("Overlay")
        self.setStyleSheet(WINDOWS_QSS + f'QWidget#Overlay {{ background:{rgba(pal["background"], .97)}; border:0; }}'
                           f'QWidget#Overlay QLabel {{ color:{pal["text"]}; background:transparent; }}')

    @staticmethod
    def qt_rect(rect: Tuple[int, int, int, int]) -> QRect:
        x1, y1, x2, y2 = rect
        w = max(360, x2 - x1)
        h = max(240, y2 - y1)
        return QRect(x1, y1, w, h)


class OverrideOverlay(BaseOverlay):
    allowed = Signal(str, str, int)
    denied = Signal()

    def __init__(self, rect: Tuple[int, int, int, int], cfg: Dict[str, Any], kind: str, target: str, message: str = ""):
        super().__init__(rect, cfg)
        self.kind = kind
        self.target = target
        self.minutes = int(cfg.get("bypass", {}).get("override_minutes", 10))
        self.required = challenge_text(cfg, kind, target, self.minutes)
        self.delay_left = int(cfg.get("bypass", {}).get("button_delay_seconds", 5))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 26, 32, 26)
        layout.setSpacing(14)
        title = QLabel(message or f"Are you sure you want to use {target} right now?")
        title.setWordWrap(True)
        title.setFont(QFont("Segoe UI", 18, QFont.Bold))
        layout.addWidget(title)
        subtitle = QLabel("To continue, manually type the exact override challenge below. Paste is disabled.")
        subtitle.setWordWrap(True)
        layout.addWidget(subtitle)
        challenge = QTextEdit()
        challenge.setPlainText(self.required)
        challenge.setReadOnly(True)
        challenge.setMinimumHeight(120)
        layout.addWidget(challenge)
        self.input = ChallengeEdit()
        self.input.setPlaceholderText("Type the full challenge exactly…")
        layout.addWidget(self.input)
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.Password)
        self.password.setPlaceholderText("Optional password, if configured")
        if not cfg.get("bypass", {}).get("password"):
            self.password.hide()
        layout.addWidget(self.password)
        btns = QHBoxLayout()
        self.cancel_btn = QPushButton("Stay blocked")
        self.unlock_btn = QPushButton("Override")
        self.cancel_btn.clicked.connect(self.close)
        self.unlock_btn.clicked.connect(self.try_unlock)
        btns.addWidget(self.cancel_btn)
        btns.addWidget(self.unlock_btn)
        layout.addLayout(btns)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick_delay)
        self.timer.start(1000)
        self.tick_delay()

    def tick_delay(self) -> None:
        if self.delay_left > 0:
            self.unlock_btn.setEnabled(False)
            self.unlock_btn.setText(f"Override in {self.delay_left}s")
            self.delay_left -= 1
        else:
            self.unlock_btn.setEnabled(True)
            self.unlock_btn.setText("Override")
            self.timer.stop()

    def try_unlock(self) -> None:
        typed = self.input.toPlainText().strip().replace("\r\n", "\n")
        required = self.required.strip().replace("\r\n", "\n")
        if typed != required:
            self.status.setText("Not a match yet. Type the challenge exactly as shown.")
            return
        pw = self.cfg.get("bypass", {}).get("password") or ""
        if pw and self.password.text() != pw:
            self.status.setText("Password does not match.")
            return
        self.allowed.emit(self.kind, self.target, self.minutes)
        self.close()


class BreakWarningWindow(QWidget):
    ignored = Signal()
    postponed = Signal(int)
    start_now = Signal()
    disabled_today = Signal()

    def __init__(self, cfg: Dict[str, Any], seconds_until_break: float, can_postpone: bool = True,
                 break_type: str = 'normal'):
        super().__init__()
        self.break_type = break_type
        self.cfg = cfg
        self.seconds_left = max(0, int(seconds_until_break))
        self.can_postpone = can_postpone
        br = cfg.get("breaks", {})
        self.postpone_minutes = min(max(1, int(br.get("postpone_minutes", 5))), int(br.get("postpone_max_minutes", 10)))
        self.delay_left = max(0, int(br.get("button_delay_seconds", 0)))
        self._handled = False
        self.setWindowFlags(Qt.Window | Qt.WindowStaysOnTopHint)
        self.setWindowTitle('FocusFence — long break soon' if break_type == 'long' else 'FocusFence — break soon')
        self.setAttribute(Qt.WA_DeleteOnClose, True)
        self.setObjectName('BreakWarningWindow')
        self.setStyleSheet(WINDOWS_QSS + popup_style('BreakWarningWindow', radius=0, border=False))

        if QGuiApplication.primaryScreen():
            screen = QGuiApplication.primaryScreen().availableGeometry()
            pct = max(30, min(80, int(br.get("warning_popup_percent", 50)))) / 100.0
            w = max(520, int(screen.width() * pct))
            h = max(300, int(screen.height() * pct * 0.72))
            w = min(w, int(screen.width() * 0.82))
            h = min(h, int(screen.height() * 0.70))
            x = screen.x() + (screen.width() - w) // 2
            y = screen.y() + (screen.height() - h) // 2
            self.setGeometry(QRect(x, y, w, h))
        else:
            self.resize(680, 420)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(30, 26, 30, 27)
        layout.setSpacing(17)

        self.title = QLabel("Break in —")
        self.title.setFont(QFont("Segoe UI", 22, QFont.Bold))
        self.title.setAlignment(Qt.AlignCenter)
        self.title.setWordWrap(True)
        layout.addWidget(self.title)

        msg = QLabel('A long break replaces your next short break. Get ready to rest.' if break_type == 'long'
                     else br.get('warning_message', 'Break soon. Wrap up what you are doing now.'))
        msg.setAlignment(Qt.AlignCenter)
        msg.setWordWrap(True)
        layout.addWidget(msg)

        self.timer_label = QLabel("")
        self.timer_label.setFont(QFont("Segoe UI", 16, QFont.Bold))
        self.timer_label.setAlignment(Qt.AlignCenter)
        self.timer_label.setWordWrap(True)
        layout.addWidget(self.timer_label)

        note = QLabel("This reminder closes on its own when the break starts.")
        note.setAlignment(Qt.AlignCenter)
        note.setWordWrap(True)
        layout.addWidget(note)

        btns = QGridLayout()
        theme = cfg.get('theme', {})
        motion = bool(cfg.get('appearance', {}).get('animations', False))
        def warning_button(text, quiet=False):
            if ArcadeButton is None:
                return QPushButton(text)
            return ArcadeButton(text, accent=accent_color(theme), quiet=quiet, motion=motion)
        self.postpone_btn = warning_button(f'Postpone {self.postpone_minutes} min')
        self.ignore_btn = warning_button('Ignore warning', quiet=True)
        self.start_btn = warning_button('Start long break now' if break_type == 'long' else 'Start break now')
        self.disable_btn = warning_button('Breaks off today', quiet=True)
        for b in (self.postpone_btn, self.ignore_btn, self.start_btn, self.disable_btn):
            b.setMinimumHeight(46)
        self.postpone_btn.clicked.connect(self.do_postpone)
        self.ignore_btn.clicked.connect(self.do_ignore)
        self.start_btn.clicked.connect(self.do_start_now)
        self.disable_btn.clicked.connect(self.do_disable_today)
        btns.addWidget(self.postpone_btn, 0, 0)
        btns.addWidget(self.ignore_btn, 0, 1)
        btns.addWidget(self.start_btn, 1, 0)
        btns.addWidget(self.disable_btn, 1, 1)
        btns.setHorizontalSpacing(12)
        btns.setVerticalSpacing(9)
        layout.addLayout(btns)

        self.status = QLabel("")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(1000)
        self.tick()

    def tick(self) -> None:
        self.title.setText(f"{'Long break' if self.break_type == 'long' else 'Break'} in {fmt_seconds(self.seconds_left)}")
        self.timer_label.setText(f"Full screen break starts automatically in {fmt_seconds(self.seconds_left)}.")
        if not self.can_postpone:
            self.postpone_btn.setEnabled(False)
            self.postpone_btn.setText("Postpone already used")
        elif self.delay_left > 0:
            self.postpone_btn.setEnabled(False)
            self.postpone_btn.setText(f"Postpone in {self.delay_left}s")
            self.delay_left -= 1
        else:
            self.postpone_btn.setEnabled(True)
            self.postpone_btn.setText(f"Postpone {self.postpone_minutes} min")
        self.seconds_left -= 1
        if self.seconds_left < 0:
            self._handled = True
            self.close()

    def update_seconds(self, seconds_until_break: float, can_postpone: bool) -> None:
        self.seconds_left = max(0, int(seconds_until_break))
        self.can_postpone = can_postpone
        self.tick()

    def do_ignore(self) -> None:
        if not self._handled:
            self._handled = True
            self.ignored.emit()
        self.close()

    def do_start_now(self) -> None:
        if not self._handled:
            self._handled = True
            self.start_now.emit()
        self.close()

    def do_disable_today(self) -> None:
        if not self._handled:
            self._handled = True
            self.disabled_today.emit()
        self.close()

    def do_postpone(self) -> None:
        if self.can_postpone and self.postpone_btn.isEnabled():
            if not self._handled:
                self._handled = True
                self.postponed.emit(self.postpone_minutes)
            self.close()

    def keyPressEvent(self, event: QKeyEvent) -> None:  # type: ignore[override]
        if event.key() == Qt.Key_Escape:
            self.do_ignore()
            return
        super().keyPressEvent(event)


class BreakBlockOverlay(BaseOverlay):
    finished = Signal()

    def __init__(self, cfg: Dict[str, Any], duration_seconds: Optional[int] = None, title_text: str = "Break time", message: Optional[str] = None):
        # Cover every monitor so a break cannot be skipped by working on a
        # second screen, but keep the text centred on the primary display.
        rect, margins = (0, 0, 1000, 700), (0, 0, 0, 0)
        primary = QGuiApplication.primaryScreen()
        if primary:
            geos = [scr.geometry() for scr in QGuiApplication.screens()] or [primary.geometry()]
            x1 = min(g.left() for g in geos); y1 = min(g.top() for g in geos)
            x2 = max(g.right() for g in geos) + 1; y2 = max(g.bottom() for g in geos) + 1
            p = primary.geometry()
            rect = (x1, y1, x2, y2)
            margins = (p.left() - x1, p.top() - y1, x2 - (p.right() + 1), y2 - (p.bottom() + 1))
        super().__init__(rect, cfg)
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_DeleteOnClose, True)
        br = cfg.get("breaks", {})
        default_duration = int(br.get("break_duration_seconds", 30))
        self.seconds_left = max(5, min(7200, int(duration_seconds if duration_seconds is not None else default_duration)))
        # Count down against the clock, so a busy or briefly frozen UI cannot
        # stretch a 30-second break into a longer one.
        self._end_at = time.monotonic() + self.seconds_left
        self._done = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(48 + margins[0], 48 + margins[1], 48 + margins[2], 48 + margins[3])
        layout.setSpacing(18)
        layout.addStretch(1)

        title = QLabel(title_text)
        title.setAlignment(Qt.AlignCenter)
        title.setFont(display_font(34, QFont.DemiBold))
        title.setWordWrap(True)
        layout.addWidget(title)

        msg = QLabel(message or br.get("message", "Time for a real break. Look away from the screen and reset."))
        msg.setAlignment(Qt.AlignCenter)
        msg.setWordWrap(True)
        msg.setFont(QFont("Segoe UI", 16))
        layout.addWidget(msg)

        self.count_label = QLabel("")
        self.count_label.setAlignment(Qt.AlignCenter)
        self.count_label.setFont(QFont(first_family(theme_fonts()[2]), 30, QFont.DemiBold))
        layout.addWidget(self.count_label)

        hint = QLabel("This screen closes automatically when the break ends.")
        hint.setAlignment(Qt.AlignCenter)
        hint.setWordWrap(True)
        layout.addWidget(hint)
        layout.addStretch(1)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(1000)
        self.tick()

    def tick(self) -> None:
        self.seconds_left = max(0, int(math.ceil(self._end_at - time.monotonic())))
        self.count_label.setText(f"Back in {fmt_seconds(self.seconds_left)}")
        if self.seconds_left <= 0:
            self.complete()

    def complete(self) -> None:
        if not self._done:
            self._done = True
            self.finished.emit()
        self.close()

    def closeEvent(self, event) -> None:  # type: ignore[override]
        if not self._done and self.seconds_left <= 0:
            self._done = True
            self.finished.emit()
        event.accept()


class YouTubePassGate(BaseOverlay):
    """Full-screen YouTube block: 15 minutes, or until one of today's passes is chosen."""
    passRequested = Signal(int)
    leaveRequested = Signal()
    finished = Signal()

    def __init__(self, cfg, state, seconds: int = BLOCKOUT_SECONDS, message: str = ''):
        geo = QGuiApplication.primaryScreen().geometry() if QGuiApplication.primaryScreen() else QRect(0,0,1024,768)
        super().__init__((geo.x(), geo.y(), geo.x()+geo.width(), geo.y()+geo.height()), cfg)
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_DeleteOnClose, True)
        self.setWindowTitle('FocusFence — YouTube is blocked')
        self._end_at = time.monotonic() + max(1, int(seconds))
        self._done = False
        lay=QVBoxLayout(self)
        lay.setContentsMargins(58,42,58,42)
        lay.setSpacing(18)
        lay.addStretch(1)
        title=QLabel('YOUTUBE IS BLOCKED')
        title.setAlignment(Qt.AlignCenter)
        title.setFont(display_font(30, QFont.DemiBold))
        lay.addWidget(title)
        self.info=QLabel(message or 'Use a 20-minute pass to watch now, or wait out the block.')
        self.info.setAlignment(Qt.AlignCenter)
        self.info.setWordWrap(True)
        self.info.setFont(QFont('Segoe UI',14))
        lay.addWidget(self.info)
        self.count_label=QLabel('')
        self.count_label.setAlignment(Qt.AlignCenter)
        self.count_label.setFont(QFont(first_family(theme_fonts()[2]),30,QFont.DemiBold))
        lay.addWidget(self.count_label)
        row=QHBoxLayout();row.setSpacing(16);row.addStretch(1)
        self.pass_buttons=[]
        for idx in range(1,PASS_COUNT+1):
            btn=QPushButton(f'Pass {idx}\n20 minutes')
            btn.setProperty('arcade','true')
            btn.setMinimumHeight(84)
            btn.setMinimumWidth(190)
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda _checked=False, n=idx: self.passRequested.emit(n))
            row.addWidget(btn)
            self.pass_buttons.append(btn)
        row.addStretch(1)
        lay.addLayout(row)
        self.hint=QLabel('A pass runs for 20 minutes on the clock, even if you switch away. Passes reset at midnight.')
        self.hint.setAlignment(Qt.AlignCenter)
        self.hint.setWordWrap(True)
        lay.addWidget(self.hint)
        leave=QPushButton('Leave YouTube')
        leave.setProperty('arcade','quiet')
        leave.setMinimumHeight(44)
        leave.clicked.connect(self.leaveRequested.emit)
        leave_row=QHBoxLayout();leave_row.addStretch(1);leave_row.addWidget(leave);leave_row.addStretch(1)
        lay.addLayout(leave_row)
        lay.addStretch(1)
        self.timer=QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(1000)
        self.refresh(state)
        self.tick()

    def tick(self):
        left=max(0,int(math.ceil(self._end_at-time.monotonic())))
        self.count_label.setText(f'Unblocks in {left//60}:{left%60:02d}')
        if left<=0 and not self._done:
            self._done=True
            self.finished.emit()
            self.close()

    def refresh(self,state):
        available=set(available_passes(state))
        used=set(state.get('used', []))
        for idx,btn in enumerate(self.pass_buttons,1):
            btn.setEnabled(idx in available)
            btn.setVisible(bool(available))
            btn.setText(f'PASS {idx}\n' + ('USED' if idx in used else '20 MINUTES'))
        self.hint.setVisible(bool(available))


class YouTubePassTimer(QWidget):
    """Small always-on-top countdown for the running 20-minute YouTube pass."""
    def __init__(self, cfg: Dict[str, Any]):
        super().__init__()
        self.setWindowTitle('FocusFence — YouTube pass')
        self.setObjectName('YouTubePassTimer')
        self.setWindowFlags(Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        pal = active_palette()
        self.setStyleSheet(f'QWidget#YouTubePassTimer {{ background:{pal["panel"]}; border:1px solid {pal["border_strong"]};'
                           f' border-left:3px solid #FF5C58; border-radius:12px; }} '
                           f'QLabel {{ background:transparent; border:none; color:{pal["text"]}; font:600 11pt {theme_fonts()[2]}; }}')
        layout=QHBoxLayout(self);layout.setContentsMargins(16,9,16,9)
        self.label=QLabel('')
        self.label.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.label)
        self.setFixedSize(270,48)
        if QGuiApplication.primaryScreen():
            geo=QGuiApplication.primaryScreen().availableGeometry()
            self.move(geo.right()-self.width()-22, geo.top()+80)

    def refresh(self, text: str) -> None:
        if self.label.text()!=text:
            self.label.setText(text)


class FinalMinuteTimer(QWidget):
    """Large last-minute countdown, about five times the area of the mini break timer.

    Shown for the final 60 seconds before anything that will interrupt you:
    breaks, long breaks, session breaks, the daily screen-time cap, the evening
    blocks, and the end of a YouTube pass.
    """
    WIDTH, HEIGHT = 600, 112

    def __init__(self, cfg: Dict[str, Any]):
        super().__init__()
        self.setWindowTitle('FocusFence — Final minute')
        self.setObjectName('FinalMinuteTimer')
        self.setWindowFlags(Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        pal = active_palette()
        self.setStyleSheet(f'QWidget#FinalMinuteTimer {{ background:{rgba(pal["panel"], .97)}; border:2px solid {pal["accent"]};'
                           f' border-radius:22px; }} '
                           f'QLabel {{ background:transparent; border:none; color:{pal["text"]}; }}')
        layout=QHBoxLayout(self);layout.setContentsMargins(26,12,26,12);layout.setSpacing(20)
        self.title=QLabel('')
        self.title.setFont(display_font(17, QFont.DemiBold))
        self.title.setWordWrap(True)
        layout.addWidget(self.title,1)
        self.count=QLabel('')
        self.count.setFont(QFont(first_family(theme_fonts()[2]),44,QFont.DemiBold))
        self.count.setAlignment(Qt.AlignRight|Qt.AlignVCenter)
        layout.addWidget(self.count)
        self.setFixedSize(self.WIDTH,self.HEIGHT)
        if QGuiApplication.primaryScreen():
            geo=QGuiApplication.primaryScreen().availableGeometry()
            self.move(geo.x()+(geo.width()-self.width())//2, geo.top()+24)

    def refresh(self, label: str, seconds: float) -> None:
        secs=max(0,int(math.ceil(seconds)))
        self.title.setText(label)
        self.count.setText(f'{secs//60}:{secs%60:02d}')


class NightRespiteTimer(QWidget):
    """Small always-on-top countdown while the screen is usable during evening pacing."""
    def __init__(self, phase: Dict[str, Any]):
        super().__init__()
        self.setWindowFlags(Qt.WindowStaysOnTopHint | Qt.Tool | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_DeleteOnClose, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setWindowTitle('FocusFence — Evening pacing')
        self.setFixedSize(290, 86)
        self.setObjectName('NightRespite')
        self.setStyleSheet(popup_style('NightRespite', radius=12))
        layout=QVBoxLayout(self);layout.setContentsMargins(12,9,12,9)
        self.label=QLabel('')
        self.label.setAlignment(Qt.AlignCenter)
        self.label.setFont(QFont('Segoe UI',12,QFont.Bold))
        layout.addWidget(self.label)
        if QGuiApplication.primaryScreen():
            geo=QGuiApplication.primaryScreen().availableGeometry()
            self.move(geo.right()-self.width()-22, geo.top()+140)
        self.refresh(phase)

    def refresh(self, phase: Dict[str, Any]) -> None:
        secs=int(phase.get('remaining',0))
        if phase.get('phase')=='free':
            self.label.setText(f'FREE TIME\nScreen block at 9:00 PM · {secs//60}:{secs%60:02d}')
        else:
            self.label.setText(f'EVENING PACING\nNext pause in {secs} sec')


class NightDowntimeOverlay(BreakBlockOverlay):
    """Evening screen pause. The Monitor opens and closes it from the clock-based schedule."""
    emergencyRequested = Signal()
    def __init__(self,cfg,seconds=20):
        super().__init__(cfg, duration_seconds=max(5,int(seconds)),
            title_text='EVENING WIND-DOWN',
            message='Step away from your screen for a moment.')
        self.setWindowTitle('FocusFence — Evening pause')
        # BreakBlockOverlay already spans every monitor; the schedule sets the length.
        self._end_at = time.monotonic()+max(1,seconds)
        emergency=QPushButton('Emergency exit')
        emergency.clicked.connect(self._emergency)
        self.layout().insertWidget(self.layout().count()-1,emergency)
        self.tick()

    def set_remaining(self, seconds: int) -> None:
        self._end_at = time.monotonic()+max(0,seconds)
        self.tick()

    def tick(self):
        # Never closes itself: the Monitor ends the pause when the schedule says so.
        self.seconds_left=max(0,int(math.ceil(self._end_at-time.monotonic())))
        self.count_label.setText(f'Back in {fmt_seconds(self.seconds_left)}')

    def _emergency(self):
        from PySide6.QtWidgets import QInputDialog
        value,ok=QInputDialog.getText(self,'Emergency exit',
                    'Type EMERGENCY EXIT to stop evening pacing until midnight:')
        if ok and value.strip()=='EMERGENCY EXIT':
            self.emergencyRequested.emit()
            self.complete()


class FloatingBreakTimer(QWidget):
    """Draggable, compact, never-focus-stealing topmost countdown.

    Only the active Monitor owns one, including in the background process.
    No separate timer is maintained here; text always comes from the Monitor.
    """
    def __init__(self, cfg: Dict[str, Any]):
        super().__init__()
        self.setWindowTitle("FocusFence — Next break")
        self.setObjectName("MiniBreakTimer")
        self.setWindowFlags(Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.apply_theme(cfg)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 9, 16, 9)
        self.label = QLabel("Next break in --m --s")
        self.label.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        layout.addWidget(self.label)
        scale=max(70,min(150,int(cfg.get('appearance',{}).get('widget_scale_percent',100))))/100
        self.setFixedSize(int(270*scale),int(48*scale))
        self.label.setAlignment(Qt.AlignCenter)
        self.setToolTip("Drag anywhere to move. Show or hide it from FocusFence → Breaks.")
        self._drag_offset = None
        self._place_on_screen(cfg.get("breaks", {}).get("mini_timer_position"))

    def apply_theme(self, cfg: Dict[str, Any]) -> None:
        th = cfg.get('theme', {})
        accent = th.get('accent', '#39EF94')
        panel = th.get('panel', '#0d1b2f')
        text = th.get('text', '#ecfff7')
        scale=max(70,min(150,int(cfg.get('appearance',{}).get('widget_scale_percent',100))))/100
        if hasattr(self, 'label'):
            self.setFixedSize(int(270*scale),int(48*scale))
        pal = active_palette()
        numbers = theme_fonts()[2]
        self.setStyleSheet(
            f'QWidget#MiniBreakTimer {{ background:{pal["panel"]}; border:1px solid {pal["border_strong"]};'
            f' border-left:3px solid {pal["accent"]}; border-radius:{int(12*scale)}px; }} '
            f'QLabel {{ background:transparent; border:none; color:{pal["text"]}; font:600 {max(9,int(11*scale))}pt {numbers}; }}'
        )

    def _place_on_screen(self, pos: Any) -> None:
        screens = QGuiApplication.screens()
        primary = QGuiApplication.primaryScreen()
        if not screens and primary:
            screens = [primary]
        if not screens:
            return
        geometries = []
        # Primary first for a sensible default; saved secondary positions are retained.
        ordered = ([primary] if primary else []) + [s for s in screens if s is not primary]
        for screen in ordered:
            geo = screen.availableGeometry()
            geometries.append((geo.x(), geo.y(), geo.width(), geo.height()))
        x, y = positioned_mini_timer(pos, geometries, self.width(), self.height())
        self.move(x, y)

    def refresh(self, text: str) -> None:
        if self.label.text() != text:
            self.label.setText(text)
        self.reassert_topmost()

    def reassert_topmost(self) -> None:
        # Qt's WindowStaysOnTopHint covers normal apps. Windows SetWindowPos
        # reinforces that flag without focusing or raising the taskbar.
        if not IS_WINDOWS:
            return
        try:
            set_pos = ctypes.windll.user32.SetWindowPos
            set_pos.argtypes = (ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int,
                                ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_uint)
            set_pos.restype = ctypes.c_int
            set_pos(ctypes.c_void_p(int(self.winId())), ctypes.c_void_p(-1), 0, 0, 0, 0,
                    0x0001 | 0x0002 | 0x0010)  # NOSIZE | NOMOVE | NOACTIVATE
        except Exception:
            pass

    def mousePressEvent(self, event) -> None:  # type: ignore[override]
        if event.button() == Qt.LeftButton:
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # type: ignore[override]
        if self._drag_offset is not None and (event.buttons() & Qt.LeftButton):
            self.move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # type: ignore[override]
        if event.button() == Qt.LeftButton and self._drag_offset is not None:
            self._drag_offset = None
            # Reload just before writing, so dragging cannot undo changes made
            # in another FocusFence window during the drag.
            cfg = load_config()
            cfg.setdefault("breaks", {})["mini_timer_position"] = {"x": self.x(), "y": self.y()}
            save_config(cfg)
            event.accept()
        else:
            super().mouseReleaseEvent(event)


class Banner(QWidget):
    def __init__(self, rect: Tuple[int, int, int, int], text: str):
        super().__init__()
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        x1, y1, x2, _ = rect
        self.setGeometry(QRect(x1 + 20, y1 + 20, max(300, min(620, x2 - x1 - 40)), 90))
        self.setObjectName('FocusBanner')
        self.setStyleSheet(WINDOWS_QSS + popup_style('FocusBanner', radius=14)
                           + f"QWidget#FocusBanner {{ border-left:4px solid {active_palette()['accent']}; }}")
        layout = QVBoxLayout(self)
        label = QLabel(text)
        label.setWordWrap(True)
        layout.addWidget(label)
        QTimer.singleShot(4000, self.close)


class AutoDismissPopup(QWidget):
    def __init__(self, title: str, message: str, seconds: int = 8, percent: int = 50):
        super().__init__()
        self.seconds_left = max(2, int(seconds))
        self.setWindowFlags(Qt.Window | Qt.WindowStaysOnTopHint)
        self.setWindowTitle(f"FocusFence — {title}")
        self.setAttribute(Qt.WA_DeleteOnClose, True)
        self.setObjectName("AutoDismissPopup")
        self.setStyleSheet(WINDOWS_QSS + popup_style('AutoDismissPopup', radius=0, border=False))
        if QGuiApplication.primaryScreen():
            screen = QGuiApplication.primaryScreen().availableGeometry()
            pct = max(30, min(80, int(percent))) / 100.0
            w = min(max(520, int(screen.width() * pct)), int(screen.width() * 0.85))
            h = min(max(260, int(screen.height() * pct * 0.45)), int(screen.height() * 0.60))
            x = screen.x() + (screen.width() - w) // 2
            y = screen.y() + (screen.height() - h) // 2
            self.setGeometry(QRect(x, y, w, h))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 24, 28, 24)
        title_lbl = QLabel(title)
        title_lbl.setFont(QFont("Segoe UI", 22, QFont.Bold))
        title_lbl.setWordWrap(True)
        layout.addWidget(title_lbl)
        msg = QLabel(message)
        msg.setWordWrap(True)
        msg.setFont(QFont("Segoe UI", 13))
        layout.addWidget(msg)
        self.count = QLabel("")
        layout.addWidget(self.count)
        close_btn = (ArcadeButton("Got it", accent=accent_color(load_config().get("theme")))
                     if ArcadeButton is not None else QPushButton("Got it"))
        close_btn.clicked.connect(self.close)
        close_btn.setMinimumHeight(44)
        layout.addWidget(close_btn)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(1000)
        self.tick()

    def tick(self) -> None:
        self.count.setText(f"Closes automatically in {fmt_seconds(self.seconds_left)}")
        self.seconds_left -= 1
        if self.seconds_left < 0:
            self.close()


class FlashOverlay(BaseOverlay):
    def __init__(self, rect: Tuple[int, int, int, int], cfg: Dict[str, Any], message: str, seconds: int = 5):
        super().__init__(rect, cfg)
        self.seconds_left = max(1, int(seconds))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(30, 30, 30, 30)
        layout.addStretch(1)
        label = QLabel(message)
        label.setAlignment(Qt.AlignCenter)
        label.setWordWrap(True)
        label.setFont(QFont("Segoe UI", 22, QFont.Bold))
        layout.addWidget(label)
        self.count = QLabel("")
        self.count.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.count)
        layout.addStretch(1)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(1000)
        self.tick()

    def tick(self) -> None:
        self.count.setText(f"This warning closes in {fmt_seconds(self.seconds_left)}")
        self.seconds_left -= 1
        if self.seconds_left < 0:
            self.close()


# ----------------------------- Monitor: tracking and enforcement -----------------------------

class Monitor(QObject):
    updated = Signal(dict)

    def __init__(self, headless: bool = False):
        super().__init__()
        self.headless = headless
        self.cfg = load_config()
        self.usage = load_usage()
        self.last_ts = time.monotonic()
        self._last_persist = time.monotonic()
        self._last_theme_signature = None
        self.last_real_active: Optional[ActiveWindow] = None
        self.overlay: Optional[QWidget] = None
        self.break_warning: Optional[QWidget] = None
        self.break_block: Optional[QWidget] = None
        self.mini_timer: Optional[FloatingBreakTimer] = None
        self.banner: Optional[QWidget] = None
        self.reminder_popup: Optional[QWidget] = None
        self.flash_overlay: Optional[QWidget] = None
        self.last_enforcement = ""
        self.browser_bridge = None
        self._browser_decisions = {}
        self._youtube_visit_gate = YouTubeVisitGate(rearm_seconds=5)
        self.youtube_gate = None
        self.youtube_pass_timer = None
        self.final_timer = None
        self._yt_free_visit = False
        self._yt_absent_since = None
        self._yt_block_deadline = None
        self._yt_pause_video = False
        self.night_overlay = None
        self.night_respite = None
        self._youtube_leave_grace_until = 0.0
        self._night_emergency_day = None
        self.pause_reason = ""
        self._mutex_handle = None
        self.enabled = True
        if IS_WINDOWS:
            try:
                # One active tracking engine per Windows login/session.
                kernel = ctypes.windll.kernel32
                kernel.CreateMutexW.restype = ctypes.c_void_p
                kernel.CreateMutexW.argtypes = (ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p)
                h = kernel.CreateMutexW(None, False, "Local\\FocusFence_Tracker_v5")
                self._mutex_handle = h
                if h and ctypes.windll.kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
                    self.enabled = False
                    log("Another FocusFence monitoring engine already holds the tracker mutex")
            except Exception as e:
                log(f"Monitor mutex unavailable: {e}")
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        if self.enabled:
            self.timer.start(max(500, int(self.cfg.get("tracking", {}).get("tick_seconds", 1)) * 1000))
            if self.cfg.get('browser_bridge', {}).get('enabled', True):
                try:
                    bridge_cfg = self.cfg['browser_bridge']
                    self.browser_bridge = BrowserBridge(
                        bridge_cfg.get('token', ''), self.browser_decision,
                        port=int(bridge_cfg.get('port', 43847)),
                        challenge=self.browser_challenge, confirm=self.browser_confirm)
                    self.browser_bridge.start()
                    log('Browser URL companion listening on localhost only')
                except OSError as e:
                    log(f'Browser companion not started (port busy?): {e}')
                    self.browser_bridge = None

    def stop(self) -> None:
        self.timer.stop()
        for popup_name in ('youtube_gate','youtube_pass_timer','final_timer','night_overlay','night_respite'):
            popup=getattr(self,popup_name,None)
            if popup is not None:
                popup.close();setattr(self,popup_name,None)
        if self.enabled:
            try:save_usage(self.usage)
            except Exception as e:log(f'Final usage flush failed: {e}')
        if self.browser_bridge is not None:
            self.browser_bridge.stop()
            self.browser_bridge = None
        if self.mini_timer is not None:
            self.mini_timer.close()
            self.mini_timer = None
        if self._mutex_handle and IS_WINDOWS:
            try:
                kernel = ctypes.windll.kernel32
                kernel.CloseHandle.argtypes = (ctypes.c_void_p,)
                kernel.CloseHandle(self._mutex_handle)
            except Exception:
                pass
            self._mutex_handle = None

    def reload(self) -> None:
        self.cfg = load_config()
        self.usage = load_usage()
        self._config_mtime = CONFIG_PATH.stat().st_mtime_ns if CONFIG_PATH.exists() else 0
        self._usage_mtime = USAGE_PATH.stat().st_mtime_ns if USAGE_PATH.exists() else 0

    def reload_if_changed(self) -> None:
        cfg_m = CONFIG_PATH.stat().st_mtime_ns if CONFIG_PATH.exists() else 0
        if cfg_m != getattr(self, '_config_mtime', -1):
            self.cfg = load_config()
            self._config_mtime = cfg_m
        usage_m = USAGE_PATH.stat().st_mtime_ns if USAGE_PATH.exists() else 0
        if usage_m != getattr(self, '_usage_mtime', -1):
            self.usage = load_usage()
            self._usage_mtime = usage_m

    def browser_challenge(self, site: str) -> Dict[str, Any]:
        if not self.cfg.get('bypass', {}).get('enabled', True):
            return {'error': 'Override disabled'}
        # Only offer a challenge for a configured website or known domain.
        if (site in self.cfg.get('websites', {}) and
                not self.cfg.get('websites', {}).get(site, {}).get('override_allowed',True)):
            return {'error':'Override disabled for this website'}
        if not site or not (site in self.cfg.get('websites', {}) or '.' in site):
            return {'error': 'Unknown site'}
        mins=int(self.cfg.get('bypass',{}).get('override_minutes',10))
        return {'site':site,'minutes':mins,'challenge':challenge_text(self.cfg,'website',site,mins),
                'password_required':bool(self.cfg.get('bypass',{}).get('password'))}

    def browser_confirm(self, site: str, typed: str, password: str) -> bool:
        info=self.browser_challenge(site)
        expected=info.get('challenge','')
        wanted=str(self.cfg.get('bypass',{}).get('password',''))
        return bool(expected and secrets.compare_digest(typed.strip().replace('\r\n','\n'),expected.strip().replace('\r\n','\n'))
                    and (not wanted or secrets.compare_digest(password, wanted)))

    def browser_decision(self, browser: str, url: str) -> Dict[str, Any]:
        """Return a tab-only action for an authenticated local companion."""
        if is_future_iso(self.cfg.get('safe_mode_until')):
            return {'blocked': False}
        host = hostname_from_url(url)
        if not host:
            return {'blocked': False}
        cfg, usage = self.cfg, self.usage
        if is_youtube_url(url):
            # Daily passes replace the legacy YouTube minute cap, not scheduled
            # blocks that the user has deliberately configured separately.
            matched_yt=find_site_rule(cfg,url)
            yt_target=matched_yt[0] if matched_yt else 'youtube'
            scheduled=matching_schedule(cfg,'website',yt_target)
            scheduled=scheduled or matching_schedule(cfg,'everything','everything')
            if scheduled or downtime_active_for(cfg,'website',yt_target) or downtime_active_for(cfg,'everything','everything'):
                return {'blocked':True,'action':'redirect-tab','site':yt_target,
                        'reason':'Scheduled block / downtime'}
            # Don't navigate away: the block screen covers YouTube and the video is paused.
            return {'blocked':False, 'pause_video':bool(self._yt_pause_video)}
        matched = find_site_rule(cfg, url)
        target, rule = matched if matched else (host, {})
        if current_override_active(usage, 'website', target):
            return {'blocked': False}
        schedule = matching_schedule(cfg, 'website', target)
        downtime = downtime_active_for(cfg, 'website', target)
        amount = float(ensure_today(usage).get('websites', {}).get(target, 0))
        daily_limit = float(rule.get('limit_minutes', 0) or 0) * 60
        spent_budget = budget_for_target(cfg, browser, target, ensure_today(usage))
        blocked_reason = None
        if schedule or downtime:
            blocked_reason = 'Scheduled block / downtime'
        elif daily_limit > 0 and amount >= daily_limit:
            blocked_reason = 'Daily website limit reached'
        elif spent_budget:
            blocked_reason = f'Shared time budget reached: {spent_budget[0]}'
        elif rule.get('entry_gate', False) and not gate_grace_active(usage, 'website', target):
            blocked_reason = 'Entry confirmation required in FocusFence'
        elif matching_schedule(cfg, 'everything', 'everything') or downtime_active_for(cfg, 'everything', 'everything'):
            blocked_reason = 'Everything scheduled block'
        if blocked_reason:
            action = str((schedule or rule).get('action', 'redirect-tab'))
            return {'blocked': True, 'reason': blocked_reason, 'site': target,
                    'action': 'close-tab' if action == 'close-tab' else 'redirect-tab'}
        return {'blocked': False}

    def process_external_commands(self) -> None:
        if not COMMAND_PATH.exists():
            return
        try:
            data = json.loads(COMMAND_PATH.read_text(encoding="utf-8"))
            cmd = data.get("cmd")
            try:
                COMMAND_PATH.unlink()
            except Exception:
                pass
            if cmd == 'grant_youtube_pass':
                self.activate_youtube_pass(data.get('pass_number', 0))
                return
            if cmd in {"close_break", "disable_breaks_today", "breaks_off", "breaks_on"}:
                if cmd == "disable_breaks_today":
                    state = self.usage.setdefault("break_state", {})
                    state["disabled_until_date"] = today_key()
                    state["current_break_id"] = None
                    state["postponed_until"] = None
                    save_usage(self.usage)
                if cmd in {"breaks_off", "breaks_on"}:
                    self.cfg.setdefault("breaks", {})["enabled"] = (cmd == "breaks_on")
                for attr in ("break_warning", "break_block"):
                    w = getattr(self, attr, None)
                    if w is not None:
                        w.close()
                        setattr(self, attr, None)
        except Exception as e:
            log(f"Could not process command file: {e}")

    def today(self) -> Dict[str, Any]:
        return ensure_today(self.usage)

    def target_rect(self, active: ActiveWindow) -> Tuple[int, int, int, int]:
        x1, y1, x2, y2 = active.rect
        if x2 - x1 < 80 or y2 - y1 < 80:
            # fallback to primary screen geometry
            if QApplication.instance():
                geo = QGuiApplication.primaryScreen().availableGeometry()
                return (geo.x(), geo.y(), geo.x() + geo.width(), geo.y() + geo.height())
        return active.rect

    # ------------------------------ YouTube passes ------------------------------

    def _close_popup(self, name: str) -> None:
        popup = getattr(self, name, None)
        if popup is not None:
            popup.close()
            setattr(self, name, None)

    def activate_youtube_pass(self, number: int) -> bool:
        state=ensure_pass_state(self.usage)
        now=time.time()
        if not grant_pass(state,number,now):
            return False
        self._sync_youtube_pass_timer(state, now)
        save_usage(self.usage)
        self._usage_mtime=USAGE_PATH.stat().st_mtime_ns if USAGE_PATH.exists() else 0
        self._yt_block_deadline=None
        self._yt_pause_video=False
        self._close_popup('youtube_gate')
        self.last_enforcement=f'YouTube pass {number} started (20 minutes)'
        return True

    def leave_youtube_gate(self):
        # Allow time to switch or close tabs, rather than trapping the desktop.
        self._youtube_leave_grace_until=time.monotonic()+8
        self._close_popup('youtube_gate')

    def _youtube_block_finished(self):
        # 15 minutes served: stop enforcing YouTube until it has been left.
        self._yt_free_visit=True
        self._yt_block_deadline=None
        self.youtube_gate=None

    def _sync_youtube_pass_timer(self, state: Dict[str, Any], now: float) -> None:
        if state.get('active') is None:
            self._close_popup('youtube_pass_timer')
            return
        if self.youtube_pass_timer is None:
            self.youtube_pass_timer=YouTubePassTimer(self.cfg)
            self.youtube_pass_timer.show()
        self.youtube_pass_timer.refresh(f"YouTube pass {state['active']} · {minutes_left(state, now)} left")

    def _open_youtube_gate(self, state: Dict[str, Any]) -> None:
        if not available_passes(state):
            message=('Both of today\'s YouTube passes are used up. YouTube stays blocked for 15 minutes; '
                     'after that FocusFence leaves it alone until you close it.')
        elif state.get('used'):
            message='Your 20-minute pass is over. Use your other pass to keep watching, or wait out the block.'
        else:
            message='Use one of today\'s two 20-minute passes to watch now, or wait out the block.'
        gate=YouTubePassGate(self.cfg,state,BLOCKOUT_SECONDS,message)
        self.youtube_gate=gate
        gate.destroyed.connect(lambda *_: setattr(self,'youtube_gate',None))
        gate.passRequested.connect(self.activate_youtube_pass)
        gate.leaveRequested.connect(self.leave_youtube_gate)
        gate.finished.connect(self._youtube_block_finished)
        gate.show();gate.raise_();gate.activateWindow()

    def manage_youtube_passes(self, youtube_open: bool, now: Optional[float] = None, *, locked: bool = False) -> bool:
        """Two 20-minute passes; YouTube without a running pass gets a 15-minute block.

        * A pass counts down on the clock, on or off YouTube.
        * Pass over while still on YouTube: the block screen offers the other pass.
        * Both passes used: one-minute warning, then the 15-minute block.
        * After a full 15-minute block, YouTube is left alone until you leave it.
        Returns True while the block screen is up.
        """
        now=time.time() if now is None else float(now)
        state=ensure_pass_state(self.usage)
        if expire_pass(state, now):
            save_usage(self.usage)
            self._usage_mtime=USAGE_PATH.stat().st_mtime_ns if USAGE_PATH.exists() else 0
        self._sync_youtube_pass_timer(state, now)
        if youtube_open:
            self._yt_absent_since=None
        elif self._yt_absent_since is None:
            self._yt_absent_since=now
        if not youtube_open and now-self._yt_absent_since>=5:
            self._yt_free_visit=False
        if (is_future_iso(self.cfg.get('safe_mode_until')) or locked or not youtube_open
                or state.get('active') is not None or self._yt_free_visit):
            self._close_popup('youtube_gate')
            self._yt_block_deadline=None
            self._yt_pause_video=False
            return False
        # On YouTube without a running pass.
        if self.youtube_gate is not None:
            self.youtube_gate.refresh(state)
        else:
            blocking=self.night_overlay is not None or self.break_block is not None
            if not blocking and time.monotonic()>=self._youtube_leave_grace_until:
                if available_passes(state):
                    self._open_youtube_gate(state)
                else:
                    if self._yt_block_deadline is None:
                        self._yt_block_deadline=now+FINAL_WARNING_SECONDS
                    if now>=self._yt_block_deadline:
                        self._yt_block_deadline=None
                        self._open_youtube_gate(state)
        self._yt_pause_video=self.youtube_gate is not None
        return self.youtube_gate is not None

    # ------------------------------ evening pacing ------------------------------

    def night_gui_running(self, now_epoch: float) -> bool:
        """GUI heartbeat prevents a headless-only monitor forcing evening pacing."""
        try:
            data=json.loads(GUI_ACTIVE_PATH.read_text(encoding='utf-8'))
            if abs(now_epoch-float(data.get('ts',0)))>8:
                return False
            return pid_alive(int(data.get('pid',0)))
        except (ValueError, TypeError, OSError, json.JSONDecodeError):
            return False

    def _night_emergency(self):
        self._night_emergency_day=today_key()
        self._close_popup('night_overlay')
        self._close_popup('night_respite')

    def night_pacing_allowed(self, now_epoch: float, now_local: dt.datetime) -> bool:
        return (self.night_gui_running(now_epoch)
                and not is_future_iso(self.cfg.get('safe_mode_until'))
                and self._night_emergency_day!=now_local.date().isoformat())

    def manage_night_downtime(self, now_epoch: float, now_local=None) -> bool:
        """Follow the clock-based evening schedule (see focusfence_allowance). True while blocked."""
        now_local=now_local or dt.datetime.fromtimestamp(now_epoch)
        phase=night_schedule(now_local) if self.night_pacing_allowed(now_epoch, now_local) else None
        if phase is None:
            self._close_popup('night_overlay')
            self._close_popup('night_respite')
            return False
        if phase['block']:
            self._close_popup('night_respite')
            if self.night_overlay is None:
                overlay=NightDowntimeOverlay(self.cfg,phase['remaining'])
                self.night_overlay=overlay
                overlay.destroyed.connect(lambda *_: setattr(self,'night_overlay',None))
                overlay.emergencyRequested.connect(self._night_emergency)
                overlay.show();overlay.raise_();overlay.activateWindow()
            else:
                self.night_overlay.set_remaining(phase['remaining'])
            return True
        self._close_popup('night_overlay')
        if self.night_respite is None:
            self.night_respite=NightRespiteTimer(phase)
            self.night_respite.destroyed.connect(lambda *_: setattr(self,'night_respite',None))
            self.night_respite.show()
        else:
            self.night_respite.refresh(phase)
        return False

    # ------------------------------ final-minute countdown ------------------------------

    def final_minute_event(self, now_epoch: float, now_local: Optional[dt.datetime] = None) -> Optional[Tuple[str, float]]:
        """The soonest interruption due within the next minute, as (label, seconds)."""
        now_local=now_local or dt.datetime.fromtimestamp(now_epoch)
        if is_future_iso(self.cfg.get('safe_mode_until')):
            return None
        events: List[Tuple[str, float]] = []
        state=self.usage.get('break_state', {})
        breaks_allowed=(not self.headless or self.cfg.get('background',{}).get('breaks',True))
        if (breaks_allowed and not self.pause_reason and state.get('date')==today_key()
                and not state.get('waiting_for_activity') and state.get('disabled_until_date')!=today_key()):
            plan=smart_break_plan(self.cfg,self.usage)
            if plan['remaining'] is not None:
                events.append(('Long break in' if plan['kind']=='long' else 'Break in', float(plan['remaining'])))
        sess=self.usage.get('session_timer',{})
        if sess.get('active'):
            events.append(('Session break in', float(sess.get('remaining_active_seconds',0) or 0)))
        ov=self.cfg.get('overuse',{})
        if ov.get('enabled',False):
            cap=float(ov.get('threshold_hours',4.0))*3600-float(self.today().get('total_seconds',0))
            hours=float(ov.get('threshold_hours',4.0))
            events.append((f'{hours:g}-hour screen-time limit in', cap))
        if self.night_pacing_allowed(now_epoch, now_local):
            events.extend(upcoming_night_events(now_local))
        yt=ensure_pass_state(self.usage)
        if yt.get('active') is not None:
            events.append(('YouTube pass ends in', pass_remaining(yt, now_epoch)))
        if self._yt_block_deadline is not None:
            events.append(('Both YouTube passes used · YouTube blocks in', self._yt_block_deadline-now_epoch))
        due=[(label, secs) for label, secs in events if 0 < secs <= FINAL_WARNING_SECONDS]
        return min(due, key=lambda e: e[1]) if due else None

    def update_final_minute_timer(self, now_epoch: float) -> None:
        covered=any(w is not None for w in (self.break_block, self.night_overlay, self.youtube_gate))
        event=None if covered else self.final_minute_event(now_epoch)
        if event is None:
            self._close_popup('final_timer')
            return
        if self.final_timer is None:
            self.final_timer=FinalMinuteTimer(self.cfg)
            self.final_timer.show()
        self.final_timer.refresh(*event)

    def refresh_mini_timer(self) -> None:
        enabled = bool(self.cfg.get("breaks", {}).get("mini_timer_visible", True))
        # The forced break itself gets the screen; no timer should interfere.
        if not enabled or self.break_block is not None:
            if self.mini_timer is not None:
                self.mini_timer.close()
                self.mini_timer = None
            return
        if self.mini_timer is None:
            self.mini_timer = FloatingBreakTimer(self.cfg)
            self.mini_timer.show()
        text, _ = next_break_countdown(self.cfg, self.usage, in_break=False)
        if self.pause_reason and text.startswith('Next break'):
            text = 'Paused · waiting for activity'
        if self.headless and not self.cfg.get("background", {}).get("breaks", True):
            text = "Breaks off (background)"
        self.mini_timer.refresh(text)

    def sync_theme(self) -> None:
        global WINDOWS_QSS
        theme = self.cfg.get('theme', {})
        signature = json.dumps({'theme':theme,'appearance':self.cfg.get('appearance',{})}, sort_keys=True)
        if signature != self._last_theme_signature:
            self._last_theme_signature = signature
            set_active_palette(theme, self.cfg.get('appearance', {}))
            # nocturne_stylesheet is defined further down the module; it exists by the time ticks run.
            WINDOWS_QSS = nocturne_stylesheet(theme, self.cfg.get('appearance', {}))
            app = QApplication.instance()
            if app is not None:
                app.setStyleSheet(WINDOWS_QSS)
            if self.mini_timer is not None:
                self.mini_timer.apply_theme(self.cfg)

    def tick(self) -> None:
        # Reload config on change only; preserve in-memory usage until another
        # process updates usage.json. Reduces repeated JSON parsing each tick.
        self.reload_if_changed()
        self.sync_theme()
        self.process_external_commands()
        if self.browser_bridge is not None:
            for site in self.browser_bridge.take_pending():
                minutes=int(self.cfg.get('bypass',{}).get('override_minutes',10))
                set_override(self.usage,'website',site,minutes)
                set_gate_grace(self.usage,'website',site,int(self.cfg.get('bypass',{}).get('gate_grace_minutes',20)))
                self._usage_mtime=USAGE_PATH.stat().st_mtime_ns
        # If breaks were disabled from the GUI or emergency command while a break
        # window is visible, close it on the next tick.
        state = self.usage.setdefault("break_state", {})
        if is_future_iso(self.cfg.get('safe_mode_until')):
            for attr in ('overlay','break_warning','break_block','banner','reminder_popup','flash_overlay','youtube_gate','final_timer','night_overlay'):
                w=getattr(self,attr,None)
                if w is not None:
                    w.close();setattr(self,attr,None)
        regular_on = bool(self.cfg.get('breaks', {}).get('enabled', True))
        long_cfg = self.cfg.get('long_breaks', {})
        long_on = bool(long_cfg.get('enabled', False)) and (
            regular_on or long_cfg.get('schedule_mode', 'after_minutes') == 'after_minutes')
        session_break_running = state.get('current_break_type') == 'session'
        if (state.get('disabled_until_date') == today_key() or
                (not regular_on and not long_on and not session_break_running)):
            for attr in ('break_warning', 'break_block'):
                w = getattr(self, attr, None)
                if w is not None:
                    w.close()
                    setattr(self, attr, None)
        now_m = time.monotonic()
        elapsed = now_m - self.last_ts
        self.last_ts = now_m
        night_blocking=self.manage_night_downtime(time.time())
        active = detect_active_window()
        if not active.error and (active.app_key not in {"python.exe", "pythonw.exe"} or (active.title and APP_NAME.lower() not in active.title.lower())):
            if self.overlay is not None and self.last_real_active is not None and active.hwnd != self.last_real_active.hwnd:
                self.overlay.close()
                self.overlay = None
            self.last_real_active = active
        our_popup_visible = any(w is not None for w in (
            self.overlay, self.break_warning, self.break_block, self.reminder_popup,
            self.flash_overlay, self.banner, self.youtube_gate, self.night_overlay,
        ))
        focused_on_mini = False
        if self.mini_timer is not None and active.hwnd:
            try: focused_on_mini = (active.hwnd == int(self.mini_timer.winId()))
            except Exception: pass
        tracking_target = self.last_real_active if (our_popup_visible or focused_on_mini) and self.last_real_active else active
        extension_url = None
        extension_recent = None
        if self.browser_bridge is not None and not tracking_target.error:
            extension_recent = self.browser_bridge.recent(tracking_target.app_key)
            if extension_recent:
                extension_url = extension_recent['url']
        yt_open = (not tracking_target.error and bool(tracking_target.hwnd) and
                   youtube_page_open(tracking_target.app_key, tracking_target.title, extension_url))
        yt_watching = (not tracking_target.error and
                       youtube_is_watched(tracking_target.app_key, tracking_target.title, extension_recent))
        pass_gate_open=self.manage_youtube_passes(yt_open,time.time(),locked=looks_locked(active))
        pause, reason = should_pause_tracking(self.cfg, active, elapsed)
        # When a foreground YouTube video is playing, no mouse movement is
        # needed. This applies to ordinary screen-time tracking AND the break
        # countdown; sleep, lock screen and focus changes still pause.
        if should_count_while_idle(reason, youtube_watching=yt_watching,
                                   locked=looks_locked(active),
                                   sleep_gap=elapsed > float(self.cfg.get('tracking',{}).get('sleep_gap_seconds',25))):
            pause, reason = False, ''
        self.pause_reason = reason if pause else ""
        input_idle = idle_seconds()
        br_cfg = self.cfg.get('breaks', {})
        tr_cfg = self.cfg.get('tracking', {})
        reset_s = max(60, int(br_cfg.get('reset_after_idle_minutes', 5)) * 60)
        break_idle_pause_s = max(10, int(tr_cfg.get('idle_after_seconds', 120)))
        if br_cfg.get('reset_after_idle_enabled', True):
            break_idle_pause_s = min(break_idle_pause_s, reset_s)
        active_for_breaks = (not pause and not tracking_target.error
                             and bool(tracking_target.hwnd) and self.break_block is None
                             and not night_blocking and not pass_gate_open
                             and (input_idle < break_idle_pause_s or yt_watching))
        self.handle_break_activity(active_now=active_for_breaks,
                                   input_idle_seconds=0.0 if yt_watching else input_idle)
        website = matched_website(self.cfg, tracking_target.title, tracking_target.app_key) if not tracking_target.error else None
        if extension_url:
            matched = find_site_rule(self.cfg, extension_url)
            website = matched if matched else (extension_recent['host'], {})
        website_key = website[0] if website else None
        if (not pause and not tracking_target.error and tracking_target.hwnd
                and self.break_block is None and not night_blocking and not pass_gate_open):
            if not self.headless or self.cfg.get("background", {}).get("track_usage", True):
                record_usage(self.cfg, self.usage, tracking_target, elapsed, website_key)
            if active_for_breaks:
                self.update_breaks(elapsed, tracking_target)
                self.update_session_timer(elapsed, tracking_target)
            self.update_usage_reminders(tracking_target, website_key)
            self.update_overuse_flash(tracking_target)
            if now_m - self._last_persist >= 2:
                save_usage(self.usage)
                self._usage_mtime = USAGE_PATH.stat().st_mtime_ns
                self._last_persist = now_m
            self.enforce(tracking_target, website, extension_url=extension_url)
        self.refresh_mini_timer()
        self.update_final_minute_timer(time.time())
        day = self.today()
        self.updated.emit({
            "active": tracking_target,
            "website": website_key,
            "total_seconds": day.get("total_seconds", 0),
            "pause_reason": self.pause_reason,
            "last_enforcement": self.last_enforcement,
        })

    def handle_break_activity(self, *, active_now: bool, wall_now: Optional[float] = None,
                              input_idle_seconds: float = 0.0) -> None:
        """Begin counting only with active computer use; reset after inactivity.

        Uses a persisted wall-clock timestamp so reopening FocusFence after
        sleep/lock/closing the monitor cannot restore an almost-due break.
        Short inactive periods simply pause and preserve the countdown.
        """
        br = self.cfg.get('breaks', {})
        state = self.usage.setdefault('break_state', {})
        now = time.time() if wall_now is None else float(wall_now)
        threshold = max(60, int(br.get('reset_after_idle_minutes', 5)) * 60)
        previous = state.get('last_break_active_wall_at')
        if (br.get('reset_after_idle_enabled', True) and previous is not None
                and self.break_block is None and now - float(previous) >= threshold
                and not state.get('waiting_for_activity')):
            reset_break_work_session(state)
            if self.break_warning is not None:
                try: self.break_warning.close()
                except Exception: pass
                self.break_warning = None
            state['waiting_for_activity'] = True
            state['next_due_at'] = 'Ready when you return'
            # Persist the reset even during a long idle interval, not merely
            # when the user comes back and the next regular save happens.
            save_usage(self.usage)
        if active_now and self.break_block is None:
            # Remember the last *actual input* time, not the last timer tick;
            # otherwise 2 minutes of unattended viewing would delay the
            # five-minute reset until seven minutes after the last input.
            state['last_break_active_wall_at'] = now - max(0.0, float(input_idle_seconds))
            state['waiting_for_activity'] = False

    def update_breaks(self, elapsed: float, active: ActiveWindow) -> None:
        """Two-stage break system:
        1) A small centered "Break in ___" warning appears before the break.
        2) When the timer reaches zero, the warning is closed/replaced by a
           full-screen break block that auto-closes after the configured seconds.
        Nothing is allowed to sit forever; stale popups are replaced.
        """
        br = self.cfg.get("breaks", {})
        if is_future_iso(self.cfg.get('safe_mode_until')):
            return
        lb = self.cfg.get('long_breaks', {})
        if (not br.get("enabled", True) and not lb.get('enabled', False)) or (self.headless and not self.cfg.get("background", {}).get("breaks", True)):
            return
        state = self.usage.setdefault("break_state", {})
        today = today_key()
        if state.get("date") != today:
            state.clear()
            state.update({
                "date": today,
                "next_due_at": None,
                "active_since_break_seconds": 0,
                "active_since_long_break_seconds": 0,
                "short_breaks_since_long": 0,
                "work_session_fresh": True,
                "last_break_active_wall_at": time.time(),
                "waiting_for_activity": False,
                "long_break_warning_id": None,
                "long_breaks_shown_today": 0,
                "breaks_shown_today": 0,
                "current_break_id": None,
                "current_break_type": None,
                "postponed_break_id": None,
                "postponed_until": None,
                "postponed_extra_seconds": 0,
                "warning_break_id": None,
                "warning_ignored_break_id": None,
                "break_block_active_id": None,
                "disabled_until_date": None,
                "last_break_completed": None,
            })
        if state.get("disabled_until_date") == today:
            return

        now = dt.datetime.now()
        postponed_until = parse_iso(state.get("postponed_until"))
        if postponed_until:
            # v5.1 compatibility: migrate any pending wall-clock postponement
            # into additional active seconds, then only count active use.
            if state.get("postponed_break_id") and not state.get("postponed_extra_seconds"):
                state["postponed_extra_seconds"] = max(0, (postponed_until - now).total_seconds())
            state["postponed_until"] = None

        if self.break_block is not None:
            # The forced break is already running; do not count popup time twice or open another.
            return

        increment = max(0.0, min(float(elapsed), 5.0))
        if br.get('enabled', True):
            state['active_since_break_seconds'] = float(state.get('active_since_break_seconds', 0) or 0) + increment
        if lb.get('enabled', False) and lb.get('schedule_mode', 'after_minutes') == 'after_minutes':
            state['active_since_long_break_seconds'] = float(state.get('active_since_long_break_seconds', 0) or 0) + increment
        plan = smart_break_plan(self.cfg, self.usage)
        if plan['remaining'] is None:
            state['next_due_at'] = None
            return
        remaining = float(plan['remaining'])
        next_kind = plan['kind']
        state['next_due_at'] = f"active +{fmt_seconds(max(0, remaining))}"
        break_id = state.get('current_break_id')
        if not break_id or state.get('last_break_completed') == break_id:
            shown = int(state.get('breaks_shown_today', 0) or 0)
            break_id = f"{today}-{shown}-{int(time.time())}"
            state['current_break_id'] = break_id
            state['warning_break_id'] = None
            state['warning_ignored_break_id'] = None

        def begin_planned_break(bid: str, kind: str) -> None:
            if kind == 'long':
                self.start_break_block(bid, duration_seconds=max(60, int(lb.get('duration_minutes', 5)) * 60),
                                       break_type='long', title='Long break time',
                                       message=str(lb.get('message', 'Long break time. Step away.')))
            else:
                self.start_break_block(bid)

        if remaining <= 0:
            if self.break_warning is not None:
                self.break_warning.close()
                self.break_warning = None
            begin_planned_break(break_id, next_kind)
            return

        first = max(60, int(br.get('first_after_minutes', 45)) * 60)
        repeat = max(60, int(br.get('repeat_every_minutes', 45)) * 60)
        threshold = (first if state.get('work_session_fresh') or int(state.get('breaks_shown_today', 0) or 0) == 0 else repeat)
        lead_minutes = int(lb.get('pre_warning_minutes', 5)) if next_kind == 'long' else int(br.get('pre_warning_minutes', 5))
        warning_lead = max(0, min(threshold - 1, lead_minutes * 60))
        # Long-only mode retains a pre-warning even if short breaks are off.
        if next_kind == 'long' and not br.get('enabled', True):
            warning_lead = max(0, min(max(60,int(lb.get('after_minutes',60))*60)-1, lead_minutes*60))
        if warning_lead > 0 and remaining <= warning_lead:
            can_postpone = state.get('postponed_break_id') != break_id
            if state.get('warning_ignored_break_id') == break_id:
                return
            if self.break_warning is not None:
                try:
                    if hasattr(self.break_warning, 'update_seconds'):
                        self.break_warning.update_seconds(remaining, can_postpone)
                    return
                except Exception:
                    try: self.break_warning.close()
                    except Exception: pass
                    self.break_warning = None
            bw = BreakWarningWindow(self.cfg, remaining, can_postpone=can_postpone,
                                    break_type=next_kind)
            bw.ignored.connect(lambda bid=break_id: self.break_warning_ignored(bid))
            bw.postponed.connect(self.break_postponed)
            bw.start_now.connect(lambda bid=break_id, kind=next_kind: begin_planned_break(bid, kind))
            bw.disabled_today.connect(self.breaks_disabled_today)
            self.break_warning = bw
            bw.destroyed.connect(lambda *_: setattr(self, 'break_warning', None))
            state['warning_break_id'] = break_id
            bw.show()

    def start_break_block(self, break_id: Optional[str] = None, duration_seconds: Optional[int] = None, break_type: str = "normal", title: str = "Break time", message: Optional[str] = None) -> None:
        state = self.usage.setdefault("break_state", {})
        if self.break_block is not None:
            return
        if self.break_warning is not None:
            self.break_warning.close()
            self.break_warning = None
        if self.reminder_popup is not None:
            self.reminder_popup.close()
            self.reminder_popup = None
        if not break_id:
            break_id = state.get("current_break_id") or f"{today_key()}-{int(time.time())}"
        state["current_break_id"] = break_id
        state["current_break_type"] = break_type
        state["break_block_active_id"] = break_id
        bo = BreakBlockOverlay(self.cfg, duration_seconds=duration_seconds, title_text=title, message=message)
        bo.finished.connect(self.break_block_finished)
        self.break_block = bo
        bo.destroyed.connect(lambda *_: setattr(self, "break_block", None))
        save_usage(self.usage)
        bo.show()
        bo.raise_()
        bo.activateWindow()

    def break_warning_ignored(self, break_id: str) -> None:
        state = self.usage.setdefault("break_state", {})
        state["warning_ignored_break_id"] = break_id
        save_usage(self.usage)

    def break_block_finished(self) -> None:
        state = self.usage.setdefault("break_state", {})
        btype = state.get("current_break_type") or "normal"
        if btype in {"normal", "session", "long"}:
            state["active_since_break_seconds"] = 0
        if btype == "long":
            state["active_since_long_break_seconds"] = 0
            state['short_breaks_since_long'] = 0
            state["long_breaks_shown_today"] = int(state.get("long_breaks_shown_today", 0) or 0) + 1
            state["long_break_warning_id"] = None
        elif btype == 'normal':
            state['short_breaks_since_long'] = int(state.get('short_breaks_since_long', 0) or 0) + 1
        state['work_session_fresh'] = False
        state['waiting_for_activity'] = False
        state['last_break_active_wall_at'] = time.time()
        state["breaks_shown_today"] = int(state.get("breaks_shown_today", 0) or 0) + 1
        if btype == "session":
            sess = self.usage.setdefault("session_timer", {})
            if sess.get("waiting_for_break", False):
                sess["waiting_for_break"] = False
                sess["active"] = True
                sess["remaining_active_seconds"] = float(sess.get("work_seconds", 1200))
                sess["shown_warnings"] = []
                sess["cycle"] = int(sess.get("cycle", 0)) + 1
        state["last_break_completed"] = state.get("current_break_id")
        state["current_break_id"] = None
        state["current_break_type"] = None
        state["postponed_break_id"] = None
        state["postponed_until"] = None
        state["postponed_extra_seconds"] = 0
        state["warning_break_id"] = None
        state["warning_ignored_break_id"] = None
        state["break_block_active_id"] = None
        repeat = int(self.cfg.get("breaks", {}).get("repeat_every_minutes", 45))
        state["next_due_at"] = f"active +{fmt_seconds(repeat * 60)}"
        save_usage(self.usage)

    def break_postponed(self, minutes: int) -> None:
        state = self.usage.setdefault("break_state", {})
        break_id = state.get("current_break_id") or f"{today_key()}-{int(time.time())}"
        state["current_break_id"] = break_id
        state["postponed_break_id"] = break_id
        state["postponed_until"] = None
        state["postponed_extra_seconds"] = max(0, float(state.get("postponed_extra_seconds", 0) or 0)) + max(1, minutes) * 60
        state["warning_ignored_break_id"] = break_id
        state["next_due_at"] = next_break_countdown(self.cfg, self.usage)[0]
        save_usage(self.usage)

    def breaks_disabled_today(self) -> None:
        state = self.usage.setdefault("break_state", {})
        state["disabled_until_date"] = today_key()
        state["current_break_id"] = None
        state["postponed_until"] = None
        state["warning_break_id"] = None
        state["warning_ignored_break_id"] = None
        state["break_block_active_id"] = None
        for attr in ("break_warning", "break_block"):
            w = getattr(self, attr, None)
            if w is not None:
                w.close()
                setattr(self, attr, None)
        save_usage(self.usage)

    def show_popup(self, title: str, message: str, seconds: Optional[int] = None) -> None:
        if self.reminder_popup is not None:
            self.reminder_popup.close()
            self.reminder_popup = None
        dur = int(seconds if seconds is not None else self.cfg.get("reminders", {}).get("popup_seconds", 8))
        p = AutoDismissPopup(title, message, seconds=dur, percent=int(self.cfg.get("breaks", {}).get("warning_popup_percent", 50)))
        self.reminder_popup = p
        p.destroyed.connect(lambda *_: setattr(self, "reminder_popup", None))
        p.show()
        p.raise_()

    def update_usage_reminders(self, active: ActiveWindow, website_key: Optional[str]) -> None:
        if is_future_iso(self.cfg.get('safe_mode_until')):return
        rem = self.cfg.get("reminders", {})
        thresholds = parse_minutes_list(rem.get("threshold_minutes", [15, 30, 45, 60, 120]))
        if not thresholds or self.reminder_popup is not None:
            return
        shown = self.usage.setdefault("reminders_shown", {}).setdefault(today_key(), {})
        day = self.today()
        targets = []
        if rem.get("total_enabled", True):
            targets.append(("total", "all", float(day.get("total_seconds", 0))))
        if rem.get("per_app_site_enabled", True):
            key = active.app_key or "unknown.exe"
            targets.append(("app", key, float(day.get("apps", {}).get(key, 0))))
            if website_key:
                targets.append(("website", website_key, float(day.get("websites", {}).get(website_key, 0))))
        for kind, target, seconds in targets:
            for mins in thresholds:
                key = f"{kind}:{target}:{mins}"
                if seconds >= mins * 60 and not shown.get(key):
                    shown[key] = now_iso()
                    name = "Total screen time" if kind == "total" else target
                    self.show_popup(f"{name}: {mins} min", f"You have used {name} for about {mins} minutes today.")
                    return

    def update_overuse_flash(self, active: ActiveWindow) -> None:
        if is_future_iso(self.cfg.get('safe_mode_until')):return
        ov = self.cfg.get("overuse", {})
        if not ov.get("enabled", False):
            return
        threshold = float(ov.get("threshold_hours", 4.0)) * 3600.0
        total = float(self.today().get("total_seconds", 0))
        if total < threshold:
            return
        if ov.get("hard_block", False):
            if self.overlay is None and active.hwnd:
                self.block(active, "everything", "everything", "window-overlay", "daily total time cap reached")
        state = self.usage.setdefault("overuse", {})
        last = parse_iso(state.get("last_flash_at"))
        repeat = max(5, int(ov.get("repeat_seconds", 20)))
        if last and (dt.datetime.now() - last).total_seconds() < repeat:
            return
        state["last_flash_at"] = now_iso()
        if self.flash_overlay is not None:
            self.flash_overlay.close()
        msg = str(ov.get("message", "You are over your screen-time cap."))
        fo = FlashOverlay(self.target_rect(active), self.cfg, msg, seconds=max(1, int(ov.get("flash_seconds", 5))))
        self.flash_overlay = fo
        fo.destroyed.connect(lambda *_: setattr(self, "flash_overlay", None))
        fo.show()
        fo.raise_()

    def update_long_breaks(self, elapsed: float, active: ActiveWindow) -> None:
        """Compatibility entry point; scheduling now occurs in update_breaks.

        Do not call this after update_breaks in the same tick: the unified
        scheduler counts active use exactly once.
        """
        self.update_breaks(elapsed, active)

    def update_session_timer(self, elapsed: float, active: ActiveWindow) -> None:
        if is_future_iso(self.cfg.get('safe_mode_until')):return
        sess = self.usage.setdefault("session_timer", {})
        if not sess.get("active") or self.break_block is not None:
            return
        if "remaining_active_seconds" not in sess:
            # Migration from the old wall-clock session representation.
            end = parse_iso(sess.get("end_at"))
            sess["remaining_active_seconds"] = max(0.0, (end - dt.datetime.now()).total_seconds()) if end else 0.0
            sess["work_seconds"] = float(sess.get("remaining_active_seconds", 0))
        remaining = max(0.0, float(sess.get("remaining_active_seconds", 0)) - max(0.0, min(float(elapsed), 5.0)))
        sess["remaining_active_seconds"] = remaining
        warnings = parse_minutes_list(sess.get("warning_minutes", [5, 1]))
        shown = set(sess.get("shown_warnings", []))
        for w in sorted(warnings, reverse=True):
            if 0 < remaining <= w * 60 and w not in shown:
                shown.add(w)
                sess["shown_warnings"] = sorted(shown)
                self.show_popup("Session break soon", f"Your session ends in {fmt_seconds(remaining)}. A break starts automatically.")
                break
        if remaining <= 0:
            sess["active"] = False
            sess["waiting_for_break"] = True
            sess["last_completed_at"] = now_iso()
            save_usage(self.usage)
            self.start_break_block(f"session-{int(time.time())}", duration_seconds=int(sess.get("break_seconds", 300)), break_type="session", title="Session break", message="Your timed focus session ended. Take the planned break.")

    def usage_minutes(self, kind: str, target: str) -> float:
        day = self.today()
        if kind == "app":
            return float(day.get("apps", {}).get(target.lower(), 0)) / 60.0
        if kind == "website":
            return float(day.get("websites", {}).get(target.lower(), 0)) / 60.0
        if kind == "everything":
            return float(day.get("total_seconds", 0)) / 60.0
        return 0.0

    def maybe_gate(self, active: ActiveWindow, kind: str, target: str, rule: Dict[str, Any]) -> bool:
        if not rule.get("entry_gate", False):
            return False
        if not rule.get("override_allowed", True) or not self.cfg.get("bypass", {}).get("enabled", True):
            return False
        if current_override_active(self.usage, kind, target) or gate_grace_active(self.usage, kind, target):
            return False
        if self.overlay is not None:
            return True
        msg = rule.get("message") or f"Are you sure you want to use {target} right now?"
        try:
            msg = msg.format(target=target, kind=kind)
        except (KeyError, ValueError, IndexError):
            pass
        overlay = OverrideOverlay(self.target_rect(active), self.cfg, kind, target, msg)
        overlay.allowed.connect(self.handle_override_allowed)
        self.overlay = overlay
        overlay.destroyed.connect(lambda *_: setattr(self, "overlay", None))
        overlay.show()
        return True

    def handle_override_allowed(self, kind: str, target: str, minutes: int) -> None:
        set_override(self.usage, kind, target, minutes)
        set_gate_grace(self.usage, kind, target, int(self.cfg.get("bypass", {}).get("gate_grace_minutes", 20)))
        self.usage = load_usage()

    BLOCK_REPEAT_SECONDS = 3.0

    def block(self, active: ActiveWindow, kind: str, target: str, action: str, reason: str) -> None:
        if current_override_active(self.usage, kind, target):
            return
        # The monitor ticks every second. Without this guard a blocked tab would
        # receive Ctrl+L keystrokes every tick before it finished loading, a
        # banner would flicker, and the log would grow by one line per second.
        now_m = time.monotonic()
        signature = (kind, str(target).lower(), action, reason)
        if signature == getattr(self, "_last_block_signature", None):
            if now_m - getattr(self, "_last_block_at", 0.0) < self.BLOCK_REPEAT_SECONDS:
                return
            if (action == "banner" and self.banner is not None) or (
                    action not in {"redirect-tab", "close-tab", "close", "kill", "banner"} and self.overlay is not None):
                return
        self._last_block_signature = signature
        self._last_block_at = now_m
        self.last_enforcement = f"{now_iso()} blocked {kind}:{target} via {action} ({reason})"
        log(self.last_enforcement)
        if action in {"redirect-tab", "close-tab"} and kind == "website":
            ok = active.app_key in BROWSER_PROCESSES and send_tab_action(active.hwnd, action)
            if not ok:
                action = "window-overlay"
            else:
                return
        if action == "close":
            if close_window(active.hwnd):
                return
            action = "window-overlay"
        if action == "kill":
            if kill_process(active.pid):
                return
            action = "window-overlay"
        if action == "banner":
            self.show_banner(active, f"{target} is blocked: {reason}")
            return
        # default: window overlay + typed override
        if self.overlay is None:
            allow = bool(self.cfg.get("bypass", {}).get("enabled", True))
            rule = (self.cfg.get("websites", {}) if kind == "website" else self.cfg.get("apps", {})).get(target, {})
            allow = allow and bool(rule.get("override_allowed", True))
            overlay = OverrideOverlay(self.target_rect(active), self.cfg, kind, target, f"{target} is blocked: {reason}")
            if allow:
                overlay.allowed.connect(self.handle_override_allowed)
            else:
                overlay.input.hide()
                overlay.unlock_btn.hide()
                overlay.password.hide()
            self.overlay = overlay
            overlay.destroyed.connect(lambda *_: setattr(self, "overlay", None))
            overlay.show()
            overlay.raise_()

    def show_banner(self, active: ActiveWindow, text: str) -> None:
        if self.banner is not None:
            self.banner.close()
            self.banner = None
        b = Banner(self.target_rect(active), text)
        self.banner = b
        b.destroyed.connect(lambda *_: setattr(self, "banner", None))
        b.show()

    def enforce(self, active: ActiveWindow, website: Optional[Tuple[str, Dict[str, Any]]], extension_url: Optional[str] = None) -> None:
        if active.error or not active.hwnd or is_future_iso(self.cfg.get('safe_mode_until')):
            return
        allow_schedules = not self.headless or self.cfg.get("background", {}).get("scheduled_blocks", True)
        app_key = active.app_key
        website_key, site_rule = website if website else (None, None)
        # When companion is active, the extension owns tab-only redirection.
        # Never overlay or redirect an entire browser window on its behalf.
        if extension_url:
            website_key = None

        # Website rules first: tab-only action when possible; do not block Chrome
        # just because YouTube is over its limit. Schedule/downtime also work for
        # website keywords without a daily-limit rule.
        if website_key:
            target = website_key
            rule = site_rule or {}
            sched = matching_schedule(self.cfg, "website", target) if allow_schedules else None
            if sched or (allow_schedules and downtime_active_for(self.cfg, "website", target)):
                action = (sched or {}).get("action") or self.cfg.get("downtime", {}).get("action", "redirect-tab")
                self.block(active, "website", target, action, "scheduled/downtime block")
                return
            # YouTube uses eight daily passes, not the previous per-site cap.
            if 'youtube' not in str(target).lower():
                if self.maybe_gate(active, "website", target, rule):
                    return
                limit = float(rule.get("limit_minutes", 0) or 0)
                if limit > 0 and self.usage_minutes("website", target) >= limit:
                    self.block(active, "website", target, rule.get("action", "redirect-tab"), "daily limit reached")
                    return

        budget = budget_for_target(self.cfg, app_key, website[0] if website else '', self.today())
        if budget:
            members = [str(x).lower() for x in budget[1].get('members', [])]
            is_explicit_app = app_key in members
            if not extension_url or is_explicit_app:
                if website and not is_explicit_app and app_key in BROWSER_PROCESSES:
                    # Title-based fallback: attempt to redirect the matching tab,
                    # never unconditionally blanket-block the entire browser.
                    self.block(active, 'website', website[0], 'redirect-tab', f'shared budget {budget[0]} exhausted')
                else:
                    self.block(active, 'app', app_key, 'window-overlay', f'shared budget {budget[0]} exhausted')
                return
        sched_app = matching_schedule(self.cfg, "app", app_key) if allow_schedules else None
        downtime_app = allow_schedules and downtime_active_for(self.cfg, "app", app_key)
        rule_app = self.cfg.get("apps", {}).get(app_key) or {}
        if sched_app or downtime_app:
            action = (sched_app or {}).get("action") or rule_app.get("action", "window-overlay")
            # A website-specific downtime policy should not block the whole
            # browser, unless the browser itself is explicitly named as a target.
            self.block(active, "app", app_key, action if action not in {"redirect-tab", "close-tab"} else "window-overlay", "scheduled/downtime block")
            return
        if rule_app:
            if self.maybe_gate(active, "app", app_key, rule_app):
                return
            limit = float(rule_app.get("limit_minutes", 0) or 0)
            if limit > 0 and self.usage_minutes("app", app_key) >= limit:
                self.block(active, "app", app_key, rule_app.get("action", "window-overlay"), "daily limit reached")
                return

        # 'Everything' schedules must apply to unconfigured apps as well.
        sched_all = matching_schedule(self.cfg, "everything", "everything") if allow_schedules else None
        if sched_all:
            self.block(active, "everything", "everything", sched_all.get("action", "window-overlay"), "scheduled everything block")
        elif allow_schedules and downtime_active_for(self.cfg, "everything", "everything"):
            self.block(active, "everything", "everything", "window-overlay", "all-app downtime")


# ------------------------- Main window: pages and settings -------------------------

class FocusFenceWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.resize(1040, 740)
        self.setStyleSheet(WINDOWS_QSS)
        self.cfg = load_config()
        self.usage = load_usage()
        self.monitor: Optional[Monitor] = None
        self.tabs = QTabWidget()
        self.setCentralWidget(self.tabs)
        self.build_dashboard()
        self.build_apps()
        self.build_websites()
        self.build_breaks()
        self.build_schedules()
        self.build_timers()
        self.build_reminders()
        self.build_bypass()
        self.build_diagnostics()
        self.refresh_all()
        self.start_monitor()

    def scroll_page(self) -> Tuple[QScrollArea, QWidget, QVBoxLayout]:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(14)
        scroll.setWidget(page)
        return scroll, page, layout

    def locked_settings(self) -> bool:
        pl = self.cfg.get("protection_lock", {})
        return bool(pl.get("require_override_to_change_limits") and is_future_iso(pl.get("settings_locked_until")))

    def save_cfg(self) -> bool:
        if self.locked_settings():
            QMessageBox.warning(self, "Settings locked", "FocusFence settings are locked right now. Use the override flow or wait for the lock to end.")
            return False
        save_config(self.cfg)
        return True

    def build_dashboard(self) -> None:
        scroll, page, layout = self.scroll_page()
        top = QGroupBox("Today")
        grid = QGridLayout(top)
        self.total_label = QLabel("Total screen time: 0s")
        self.app_label = QLabel("Focused app: —")
        self.site_label = QLabel("Matched website: —")
        self.pause_label = QLabel("Tracking: active")
        self.break_next_label = QLabel("Next break: —")
        self.mini_toggle_btn = QPushButton("Hide mini timer")
        self.mini_toggle_btn.clicked.connect(self.toggle_mini_timer)
        self.session_status_label = QLabel("Focus session: inactive")
        self.enforce_label = QLabel("Last block: —")
        for w in [self.total_label, self.app_label, self.site_label, self.pause_label, self.break_next_label, self.session_status_label, self.enforce_label]:
            w.setFont(QFont("Segoe UI", 13, QFont.Bold))
            w.setWordWrap(True)
        grid.addWidget(self.total_label, 0, 0)
        grid.addWidget(self.app_label, 1, 0)
        grid.addWidget(self.site_label, 2, 0)
        grid.addWidget(self.pause_label, 3, 0)
        grid.addWidget(self.break_next_label, 4, 0)
        grid.addWidget(self.session_status_label, 5, 0)
        grid.addWidget(self.enforce_label, 6, 0)
        layout.addWidget(top)
        layout.addWidget(self.mini_toggle_btn)

        controls = QGroupBox("Controls")
        h = QHBoxLayout(controls)
        self.start_btn = QPushButton("Start monitor")
        self.stop_btn = QPushButton("Stop monitor")
        self.bg_start_btn = QPushButton("Start background")
        self.bg_stop_btn = QPushButton("Stop background")
        self.reset_today_btn = QPushButton("Reset today")
        self.restore_btn = QPushButton("Restore access")
        self.start_btn.clicked.connect(self.start_monitor)
        self.stop_btn.clicked.connect(self.stop_monitor)
        self.bg_start_btn.clicked.connect(self.start_background_gui)
        self.bg_stop_btn.clicked.connect(self.stop_background_gui)
        self.reset_today_btn.clicked.connect(self.reset_today_gui)
        self.restore_btn.clicked.connect(self.restore_gui)
        for b in [self.start_btn, self.stop_btn, self.bg_start_btn, self.bg_stop_btn, self.reset_today_btn, self.restore_btn]:
            h.addWidget(b)
        layout.addWidget(controls)

        force = QGroupBox("Focus lockdown")
        fg = QGridLayout(force)
        self.force_minutes = WheelTimeSpinBox(); self.force_minutes.setRange(1, 480); self.force_minutes.setValue(60)
        self.force_targets = QLineEdit("youtube,reddit,discord.exe,steam.exe")
        self.force_lock_settings = SwitchControl("Lock FocusFence settings too")
        self.force_lock_settings.setChecked(True)
        force_btn = QPushButton("Lock entertainment now")
        force_btn.clicked.connect(self.force_lock_now)
        fg.addWidget(QLabel("Minutes"), 0, 0); fg.addWidget(self.force_minutes, 0, 1)
        fg.addWidget(QLabel("Targets, comma separated"), 1, 0); fg.addWidget(self.force_targets, 1, 1)
        fg.addWidget(self.force_lock_settings, 2, 1)
        fg.addWidget(force_btn, 3, 1)
        layout.addWidget(force)

        session = QGroupBox("Quick Session Timer")
        sg = QGridLayout(session)
        self.session_work = WheelTimeSpinBox(); self.session_work.setRange(1, 480); self.session_work.setSuffix(" min focus")
        self.session_break = WheelTimeSpinBox(); self.session_break.setRange(1, 120); self.session_break.setSuffix(" min break")
        self.session_warn1 = WheelTimeSpinBox(); self.session_warn1.setRange(0, 120); self.session_warn1.setSuffix(" min before")
        self.session_warn2 = WheelTimeSpinBox(); self.session_warn2.setRange(0, 120); self.session_warn2.setSuffix(" min before")
        start_session = QPushButton("Start session")
        stop_session = QPushButton("Stop session")
        start_session.clicked.connect(self.start_session_gui)
        stop_session.clicked.connect(self.stop_session_gui)
        for i, (label, widget) in enumerate([("Focus length", self.session_work), ("Break length after session", self.session_break), ("Warning 1", self.session_warn1), ("Warning 2", self.session_warn2)]):
            sg.addWidget(QLabel(label), i, 0); sg.addWidget(widget, i, 1)
        sg.addWidget(start_session, 4, 0); sg.addWidget(stop_session, 4, 1)
        layout.addWidget(session)
        layout.addStretch(1)
        self.tabs.addTab(scroll, "Dashboard")

    def add_rule_with_dialog(self, kind: str) -> None:
        """Add app or website using a form, retaining legacy rule table support."""
        if self.locked_settings():
            QMessageBox.warning(self, 'Locked', 'Rule changes are locked. Use the configured override first.')
            return
        if AddRuleDialog is None:
            if kind == 'app': self.add_focused_app()
            else: self.add_website()
            return
        today = ensure_today(self.usage)
        discovered = set(today.get('apps', {})) | set(self.cfg.get('apps', {}))
        candidates = sorted(name for name in discovered if name and name not in ('python.exe', 'pythonw.exe', 'focusfence.exe'))
        dialog = AddRuleDialog(kind, self, self.cfg.get('theme'), candidates,
                               motion=not bool(self.cfg.get('appearance',{}).get('reduced_motion',False)))
        if dialog.exec() != QDialog.Accepted:
            return
        section = 'apps' if kind == 'app' else 'websites'
        new_rule = dialog.result_rule
        previous = self.cfg.get(section, {}).get(dialog.result_key, {})
        self.cfg.setdefault(section, {})[dialog.result_key] = {**previous, **new_rule}
        if self.save_cfg():
            self.refresh_all()

    def _pretty_rule_name(self, key: str, rule: Dict[str, Any], kind: str) -> str:
        name = str(rule.get('display_name') or key or '').strip()
        if kind == 'app':
            name = name.replace('.exe','')
        name = name.replace('www.','').replace('.com','').replace('.ca','').replace('.net','')
        return name.upper() or str(key).upper()

    def edit_rule_with_dialog(self, kind: str, key: Optional[str] = None) -> None:
        if self.locked_settings():
            QMessageBox.warning(self, 'Locked', 'Rule changes are locked.')
            return
        section = 'apps' if kind == 'app' else 'websites'
        if key is None:
            table = self.apps_table if kind == 'app' else self.web_table
            row = table.currentRow()
            if row < 0:
                QMessageBox.information(self, 'Select a rule', 'Select a rule first.')
                return
            item = table.item(row, 0)
            if not item:
                return
            key = item.data(Qt.UserRole) or item.text().lower()
        key = str(key)
        today = ensure_today(self.usage)
        discovered = set(today.get('apps', {})) | set(self.cfg.get('apps', {}))
        candidates = sorted(name for name in discovered if name and name not in ('python.exe', 'pythonw.exe', 'focusfence.exe'))
        rule = dict(self.cfg.get(section, {}).get(key, {}))
        dialog = AddRuleDialog(kind, self, self.cfg.get('theme'), candidates,
                               motion=not bool(self.cfg.get('appearance',{}).get('reduced_motion',False)),
                               initial_key=key, initial_rule=rule, title_override='Edit rule')
        if dialog.exec() != QDialog.Accepted:
            return
        rules = self.cfg.setdefault(section, {})
        if dialog.result_key != key and key in rules:
            rules.pop(key, None)
        previous = rules.get(dialog.result_key, {})
        rules[dialog.result_key] = {**previous, **dialog.result_rule}
        if self.save_cfg():
            self.refresh_all()

    def edit_selected_rule_limit(self, kind: str) -> None:
        table = self.apps_table if kind == 'app' else self.web_table
        row = table.currentRow()
        if row < 0:
            QMessageBox.information(self, 'Select a rule', 'Select a row to change its time limit.')
            return
        if self.locked_settings():
            QMessageBox.warning(self, 'Locked', 'Rule changes are locked.')
            return
        original = table.item(row, 1)
        current = 30
        if original:
            try: current = int(float(str(original.text()).split()[0]))
            except (TypeError,ValueError): pass
        if WheelTimeSpinBox is QSpinBox:
            return
        wheel = WheelTimeSpinBox(self)
        wheel.setRange(0, 1440)
        wheel.setSuffix(' min')
        wheel.setValue(min(1440,max(0,current)))
        wheel._picker_theme = self.cfg.get('theme')
        wheel._motion = bool(self.cfg.get('appearance',{}).get('animations',False))
        wheel.open_picker()
        table.setItem(row,1,QTableWidgetItem(f"{wheel.value()} min"))
        (self.save_apps_table if kind == 'app' else self.save_websites_table)()

    def build_apps(self) -> None:
        scroll, page, layout = self.scroll_page()
        layout.setContentsMargins(34,28,34,34)
        layout.setSpacing(18)
        actions = QFrame(); actions.setObjectName('ArcadeCard')
        outer = QVBoxLayout(actions); outer.setContentsMargins(24,22,24,22); outer.setSpacing(14)
        heading = QLabel('APPLICATION RULES'); heading.setObjectName('ArcadeSectionHeading')
        note = QLabel('Double-click a rule to change its entry check, override and block action.')
        note.setObjectName('ArcadeSupport'); note.setWordWrap(True)
        outer.addWidget(heading); outer.addWidget(note)
        row = QHBoxLayout(); row.setSpacing(12)
        add_btn = QPushButton('＋  Add application')
        add_btn.clicked.connect(lambda:self.add_rule_with_dialog('app'))
        detect = QPushButton('Detect focused app')
        detect.clicked.connect(self.add_focused_app)
        edit_btn = QPushButton('Edit selected')
        edit_btn.clicked.connect(lambda:self.edit_rule_with_dialog('app'))
        delete = QPushButton('Delete selected')
        delete.clicked.connect(self.delete_selected_app)
        for b in (add_btn, detect, edit_btn, delete):
            b.setMinimumHeight(44); row.addWidget(b)
        row.addStretch(1)
        outer.addLayout(row)
        layout.addWidget(actions)
        self.apps_table = QTableWidget(0,2)
        self.apps_table.setObjectName('RuleCardsTable')
        self.apps_table.setHorizontalHeaderLabels(['Application', 'Daily limit'])
        self.apps_table.setAlternatingRowColors(False)
        self.apps_table.setEditTriggers(QTableWidget.NoEditTriggers)
        _vh = self.apps_table.verticalHeader() if hasattr(self.apps_table, 'verticalHeader') else None
        if _vh is not None and hasattr(_vh, 'setVisible'): _vh.setVisible(False)
        if hasattr(self.apps_table, 'setShowGrid'): self.apps_table.setShowGrid(False)
        _sel = getattr(QTableWidget, 'SelectRows', None)
        if hasattr(self.apps_table, 'setSelectionBehavior') and _sel is not None: self.apps_table.setSelectionBehavior(_sel)
        _hh = self.apps_table.horizontalHeader() if hasattr(self.apps_table, 'horizontalHeader') else None
        if _hh is not None and hasattr(_hh, 'setVisible'): _hh.setVisible(False)
        if hasattr(self.apps_table, 'setColumnWidth'): self.apps_table.setColumnWidth(0, 420)
        if hasattr(self.apps_table, 'setColumnWidth'): self.apps_table.setColumnWidth(1, 110)
        self._expand_rule_columns(self.apps_table)
        self.apps_table.setContextMenuPolicy(Qt.CustomContextMenu)
        _sig = getattr(self.apps_table, 'cellDoubleClicked', None)
        if hasattr(_sig, 'connect'): _sig.connect(lambda *_: self.edit_rule_with_dialog('app'))
        layout.addWidget(self.apps_table)
        layout.addStretch(1)
        self.tabs.addTab(scroll,'Apps')

    def choose_youtube_pass(self, number: int) -> None:
        if self.locked_settings():
            QMessageBox.information(self,'Settings locked','YouTube passes cannot be changed while settings are locked.')
            return
        if self.monitor is not None and self.monitor.enabled:
            self.monitor.activate_youtube_pass(number)
        else:
            # Background monitor owns usage when present; otherwise save locally.
            active_background=False
            try:
                active_background=PID_PATH.exists() and pid_alive(int(PID_PATH.read_text().strip()))
            except (OSError,ValueError): pass
            if active_background:
                CONFIG_DIR.mkdir(parents=True, exist_ok=True)
                COMMAND_PATH.write_text(json.dumps({'cmd':'grant_youtube_pass',
                                                     'pass_number':number}),encoding='utf-8')
            else:
                data=load_usage()
                if grant_pass(ensure_pass_state(data),number,time.time()): save_usage(data)
        self.refresh_youtube_pass_buttons()

    def refresh_youtube_pass_buttons(self):
        state=ensure_pass_state(load_usage())
        used=set(state.get('used',[]))
        available=set(available_passes(state))
        now=time.time()
        running=state.get('active') is not None and pass_remaining(state, now)>0
        for n,btn in enumerate(getattr(self,'youtube_pass_buttons',[]),1):
            status=('RUNNING' if running and n==state.get('active') else
                    'USED' if n in used else '20 MIN')
            btn.setText(f'Pass {n}  ·  {status}')
            btn.setEnabled(n in available and not running)
        label=getattr(self,'youtube_pass_status',None)
        if label is not None:
            label.setText(f'{len(available)} of {PASS_COUNT} passes left today · ' +
                          (f"pass {state.get('active')}: {minutes_left(state, now)} left" if running else 'no pass running'))

    def preview_youtube_pass_gate(self):
        if getattr(self,'_youtube_gate_preview',None) is not None:
            return
        state=ensure_pass_state(load_usage())
        gate=YouTubePassGate(load_config(),state,15,'Preview: this screen appears when you open YouTube without a running pass.')
        self._youtube_gate_preview=gate
        gate.passRequested.connect(lambda *_: gate.close())
        gate.leaveRequested.connect(gate.close)
        gate.destroyed.connect(lambda *_: setattr(self,'_youtube_gate_preview',None))
        gate.show();gate.raise_()

    def build_websites(self) -> None:
        scroll,page,layout=self.scroll_page()
        layout.setContentsMargins(34,28,34,34); layout.setSpacing(18)
        actions=QFrame(); actions.setObjectName('ArcadeCard')
        outer=QVBoxLayout(actions); outer.setContentsMargins(24,22,24,22); outer.setSpacing(14)
        heading=QLabel('WEBSITE RULES'); heading.setObjectName('ArcadeSectionHeading')
        note=QLabel('Each card shows a site and its daily limit. Double-click a rule for advanced settings.')
        note.setObjectName('ArcadeSupport'); note.setWordWrap(True)
        outer.addWidget(heading); outer.addWidget(note)
        row=QHBoxLayout(); row.setSpacing(12)
        create=QPushButton('＋  Add website')
        create.clicked.connect(lambda:self.add_rule_with_dialog('website'))
        self.new_site=QLineEdit(); self.new_site.setPlaceholderText('Quick add domain / keyword')
        quick=QPushButton('Quick add')
        quick.clicked.connect(self.add_website)
        edit_btn = QPushButton('Edit selected')
        edit_btn.clicked.connect(lambda:self.edit_rule_with_dialog('website'))
        delete=QPushButton('Delete selected')
        delete.clicked.connect(self.delete_selected_website)
        for b in (create, quick, edit_btn, delete): b.setMinimumHeight(44)
        row.addWidget(create); row.addWidget(self.new_site,1); row.addWidget(quick); row.addWidget(edit_btn); row.addWidget(delete)
        outer.addLayout(row)
        yt_box = QFrame(); yt_box.setObjectName('ArcadeInset')
        yt_layout = QVBoxLayout(yt_box)
        yt_layout.setContentsMargins(18, 15, 18, 15)
        yt_layout.setSpacing(8)
        yt_heading = QLabel('YOUTUBE · TWO 20-MINUTE PASSES')
        yt_heading.setObjectName('ArcadeSectionHeading')
        yt_layout.addWidget(yt_heading)
        yt_note = QLabel('Opening YouTube without a running pass blocks it for 15 minutes. Start a pass here '
                         'or on the block screen to watch now. A pass runs for 20 minutes on the clock, even '
                         'when you switch away. Once both are used, you get a one-minute warning before '
                         'YouTube is blocked. Passes reset at midnight.')
        yt_note.setObjectName('ArcadeSupport');yt_note.setWordWrap(True)
        yt_layout.addWidget(yt_note)
        grid=QGridLayout();grid.setSpacing(10)
        self.youtube_pass_buttons=[]
        for i in range(1,PASS_COUNT+1):
            btn=QPushButton(f'Pass {i}  ·  20 MIN')
            btn.setMinimumHeight(49)
            btn.clicked.connect(lambda _checked=False,n=i:self.choose_youtube_pass(n))
            self.youtube_pass_buttons.append(btn)
            grid.addWidget(btn,0,i-1)
        yt_layout.addLayout(grid)
        self.youtube_pass_status=QLabel('Loading daily passes...')
        self.youtube_pass_status.setObjectName('ArcadeSupport')
        yt_layout.addWidget(self.youtube_pass_status)
        yt_preview=QPushButton('Preview block screen')
        yt_preview.clicked.connect(self.preview_youtube_pass_gate)
        yt_layout.addWidget(yt_preview)
        self.refresh_youtube_pass_buttons()
        self._youtube_pass_ui_timer=QTimer(self)
        self._youtube_pass_ui_timer.timeout.connect(self.refresh_youtube_pass_buttons)
        self._youtube_pass_ui_timer.start(2000)
        outer.addWidget(yt_box)
        layout.addWidget(actions)
        self.web_table=QTableWidget(0,2)
        self.web_table.setObjectName('WebsiteRuleCards')
        self.web_table.setHorizontalHeaderLabels(['Website', 'Daily limit'])
        self.web_table.setAlternatingRowColors(False)
        self.web_table.setEditTriggers(QTableWidget.NoEditTriggers)
        _vh = self.web_table.verticalHeader() if hasattr(self.web_table, 'verticalHeader') else None
        if _vh is not None and hasattr(_vh, 'setVisible'): _vh.setVisible(False)
        if hasattr(self.web_table, 'setShowGrid'): self.web_table.setShowGrid(False)
        _sel = getattr(QTableWidget, 'SelectRows', None)
        if hasattr(self.web_table, 'setSelectionBehavior') and _sel is not None: self.web_table.setSelectionBehavior(_sel)
        _hh = self.web_table.horizontalHeader() if hasattr(self.web_table, 'horizontalHeader') else None
        if _hh is not None and hasattr(_hh, 'setVisible'): _hh.setVisible(False)
        if hasattr(self.web_table, 'setColumnWidth'): self.web_table.setColumnWidth(0, 420)
        if hasattr(self.web_table, 'setColumnWidth'): self.web_table.setColumnWidth(1, 110)
        self._expand_rule_columns(self.web_table)
        _sig = getattr(self.web_table, 'cellDoubleClicked', None)
        if hasattr(_sig, 'connect'): _sig.connect(lambda *_: self.edit_rule_with_dialog('website'))
        layout.addWidget(self.web_table)
        layout.addStretch(1)
        self.tabs.addTab(scroll,'Websites')

    def build_breaks(self) -> None:
        scroll, page, layout = self.scroll_page()
        layout.setSpacing(14)
        layout.setContentsMargins(22,20,22,30)

        header = QFrame(); header.setObjectName('ArcadeCard')
        hh = QHBoxLayout(header); hh.setContentsMargins(22,16,22,16); hh.setSpacing(10)
        lbl = QLabel('BREAKS'); lbl.setObjectName('ArcadeSectionHeading')
        hh.addWidget(lbl); hh.addStretch(1)
        self.break_enabled = ToggleSwitch('', accent='#44D05C', motion=not bool(self.cfg.get('appearance',{}).get('reduced_motion',False))) if ToggleSwitch is not None else SwitchControl('')
        self.break_enabled.setToolTip('Enable break reminders')
        self.break_enabled.setFixedWidth(66)
        hh.addWidget(self.break_enabled, 0)
        layout.addWidget(header)
        night_note=QLabel('EVENING PACING  ·  8:55 PM TO MIDNIGHT  ·  while the FocusFence window is open\n'
                          '8:55–8:58: 40 seconds of use, then a 20-second pause, on repeat.  '
                          '8:58–9:00: free time.  9:00–9:03: screen paused.  '
                          'From 9:03: 30 seconds of use, then a 3-minute pause, until midnight. '
                          'An emergency exit is always available.')
        night_note.setObjectName('ArcadeSupport');night_note.setWordWrap(True)
        layout.addWidget(night_note)

        top = QHBoxLayout(); top.setSpacing(16)
        card1, l1 = self._settings_card('BREAK TIMING', 'Choose when breaks happen and when the warning appears.')
        self.first_after = WheelTimeSpinBox(); self.first_after.setRange(1, 999); self.first_after.setSuffix(' min')
        self.repeat_every = WheelTimeSpinBox(); self.repeat_every.setRange(1, 999); self.repeat_every.setSuffix(' min')
        self.pre_warning = WheelTimeSpinBox(); self.pre_warning.setRange(0, 120); self.pre_warning.setSuffix(' min before')
        self.idle_reset_enabled = ToggleSwitch('Reset countdown after inactivity', accent='#44D05C') if ToggleSwitch is not None else SwitchControl('Reset countdown after inactivity')
        self.idle_reset_minutes = WheelTimeSpinBox(); self.idle_reset_minutes.setRange(1, 60); self.idle_reset_minutes.setSuffix(' min idle')
        l1.addWidget(self._labeled_row('First break after', self.first_after, 'How long of active use before the very first break.'))
        l1.addWidget(self._labeled_row('Repeat break every', self.repeat_every, 'After each break, schedule the next one with this interval.'))
        l1.addWidget(self._labeled_row("Pre-break popup", self.pre_warning, "Show the ‘break soon’ popup this long before the real break."))
        l1.addWidget(self._switch_row(self.idle_reset_enabled))
        l1.addWidget(self._labeled_row('Reset after idle', self.idle_reset_minutes, 'After five minutes idle/locked, start a fresh work cycle on your next input.'))
        top.addWidget(card1, 1)

        card2, l2 = self._settings_card('CUSTOMIZE PROPERTIES', 'Control the popup size, break length, and postpone behavior.')
        self.break_duration = WheelTimeSpinBox(); self.break_duration.setRange(5, 600); self.break_duration.setSuffix(' sec block')
        self.warning_size = WheelTimeSpinBox(); self.warning_size.setRange(30, 80); self.warning_size.setSuffix('% popup')
        self.break_overlay_mode = QComboBox(); self.break_overlay_mode.addItems(['screen-overlay'])
        self.break_delay = WheelTimeSpinBox(); self.break_delay.setRange(0, 600); self.break_delay.setSuffix(' sec')
        self.postpone_min = WheelTimeSpinBox(); self.postpone_min.setRange(1, 10); self.postpone_min.setSuffix(' min')
        self.break_mini_toggle = QPushButton('Hide mini timer')
        self.break_mini_toggle.clicked.connect(self.toggle_mini_timer)
        l2.addWidget(self._labeled_row('Break length', self.break_duration, 'How long the enforced screen break lasts.'))
        l2.addWidget(self._labeled_row('Warning popup size', self.warning_size, 'Percent of the screen used by the pre-break popup.'))
        l2.addWidget(self._labeled_row('Postpone button delay', self.break_delay, 'Wait this long before showing postpone.'))
        l2.addWidget(self._labeled_row('Postpone minutes', self.postpone_min, 'How many minutes a one-time postpone adds.'))
        l2.addWidget(self.break_mini_toggle)
        top.addWidget(card2, 1)
        layout.addLayout(top)

        mid = QHBoxLayout(); mid.setSpacing(12)
        card3, l3 = self._settings_card('PAUSE & BACKGROUND', 'Decide when timers pause and whether the monitor continues after closing the app.')
        self.idle_after = WheelTimeSpinBox(); self.idle_after.setRange(10, 3600); self.idle_after.setSuffix(' sec')
        self.pause_idle = ToggleSwitch('Pause when idle / no input', accent='#44D05C', motion=not bool(self.cfg.get('appearance',{}).get('reduced_motion',False))) if ToggleSwitch is not None else SwitchControl('Pause when idle / no input')
        self.pause_locked = ToggleSwitch('Pause when locked', accent='#44D05C', motion=not bool(self.cfg.get('appearance',{}).get('reduced_motion',False))) if ToggleSwitch is not None else SwitchControl('Pause when locked')
        self.keep_bg = ToggleSwitch('Keep monitor running after I close FocusFence', accent='#44D05C', motion=not bool(self.cfg.get('appearance',{}).get('reduced_motion',False))) if ToggleSwitch is not None else SwitchControl('Keep monitor running after I close FocusFence')
        self.bg_track = ToggleSwitch('Background keeps tracking total / app / website usage', accent='#44D05C', motion=not bool(self.cfg.get('appearance',{}).get('reduced_motion',False))) if ToggleSwitch is not None else SwitchControl('Background keeps tracking total / app / website usage')
        self.bg_breaks = ToggleSwitch('Background keeps break reminders running', accent='#44D05C', motion=not bool(self.cfg.get('appearance',{}).get('reduced_motion',False))) if ToggleSwitch is not None else SwitchControl('Background keeps break reminders running')
        self.bg_sched = ToggleSwitch('Background keeps scheduled blocks / downtime running', accent='#44D05C', motion=not bool(self.cfg.get('appearance',{}).get('reduced_motion',False))) if ToggleSwitch is not None else SwitchControl('Background keeps scheduled blocks / downtime running')
        l3.addWidget(self._switch_row(self.pause_idle))
        l3.addWidget(self._labeled_row('Pause after no input', self.idle_after, 'Tracking and break timers pause after this much inactivity.'))
        l3.addWidget(self._switch_row(self.pause_locked))
        l3.addWidget(self._switch_row(self.keep_bg))
        l3.addWidget(self._switch_row(self.bg_track))
        l3.addWidget(self._switch_row(self.bg_breaks))
        l3.addWidget(self._switch_row(self.bg_sched))
        mid.addWidget(card3, 2)

        card4, l4 = self._settings_card('QUICK ACTIONS', 'Save your settings or preview how the break flow looks.')
        save = QPushButton('Save break settings')
        test_warning = QPushButton("Preview warning")
        test_block = QPushButton('Preview break screen')
        save.clicked.connect(self.save_breaks)
        test_warning.clicked.connect(self.test_break_warning)
        test_block.clicked.connect(self.test_break_overlay)
        for btn in (save, test_warning, test_block):
            btn.setProperty('arcade', 'true')
            l4.addWidget(btn)
        mid.addWidget(card4, 1)
        layout.addLayout(mid)

        layout.addStretch(1)
        self.tabs.addTab(scroll, 'Breaks')

    def build_schedules(self) -> None:
        scroll, page, layout = self.scroll_page()
        form = QGroupBox("Add scheduled block")
        g = QGridLayout(form)
        self.s_kind = QComboBox(); self.s_kind.addItems(["website", "app", "everything", "category"])
        self.s_target = QLineEdit("youtube")
        self.s_days = QLineEdit("mon,tue,wed,thu,fri")
        self.s_start = QLineEdit("16:00")
        self.s_end = QLineEdit("18:00")
        self.s_action = QComboBox(); self.s_action.addItems(["redirect-tab", "close-tab", "window-overlay", "banner", "close"])
        add = QPushButton("Add schedule")
        save = QPushButton("Save schedules")
        delete = QPushButton("Delete selected")
        add.clicked.connect(self.add_schedule)
        save.clicked.connect(self.save_schedules_table)
        delete.clicked.connect(self.delete_selected_schedule)
        for i, (label, widget) in enumerate([
            ("Kind", self.s_kind), ("Target", self.s_target), ("Days", self.s_days),
            ("Start", self.s_start), ("End", self.s_end), ("Action", self.s_action),
        ]):
            g.addWidget(QLabel(label), i, 0); g.addWidget(widget, i, 1)
        g.addWidget(add, 6, 0); g.addWidget(save, 6, 1); g.addWidget(delete, 6, 2)
        layout.addWidget(form)
        self.sched_table = QTableWidget(0, 7)
        self.sched_table.setHorizontalHeaderLabels(["Enabled", "Kind", "Target", "Days", "Start", "End", "Action"])
        layout.addWidget(self.sched_table)
        layout.addStretch(1)
        self.tabs.addTab(scroll, "Schedules")

    def build_timers(self) -> None:
        scroll, page, layout = self.scroll_page()
        layout.setSpacing(14)
        layout.setContentsMargins(22,20,22,30)
        intro, il = self._settings_card('FOCUS SESSION', 'Set the default work / break rhythm and the warning timings.')
        info = QLabel('Session timers create a planned break after the timer ends. Long breaks are based on active screen time.')
        info.setObjectName('ArcadeSupport'); info.setWordWrap(True)
        il.addWidget(info)
        layout.addWidget(intro)

        row = QHBoxLayout(); row.setSpacing(12)
        left, ll = self._settings_card('DEFAULTS', 'These are used when you start a focus session from the dashboard.')
        self.def_session_work = WheelTimeSpinBox(); self.def_session_work.setRange(1, 480); self.def_session_work.setSuffix(' min')
        self.def_session_break = WheelTimeSpinBox(); self.def_session_break.setRange(1, 120); self.def_session_break.setSuffix(' min')
        ll.addWidget(self._labeled_row('Default focus time', self.def_session_work))
        ll.addWidget(self._labeled_row('Default break time', self.def_session_break))
        row.addWidget(left,1)

        right, rl = self._settings_card('WARNINGS', 'Show friendly heads-up popups before the focus session ends.')
        self.def_session_warn1 = WheelTimeSpinBox(); self.def_session_warn1.setRange(0, 120); self.def_session_warn1.setSuffix(' min before')
        self.def_session_warn2 = WheelTimeSpinBox(); self.def_session_warn2.setRange(0, 120); self.def_session_warn2.setSuffix(' min before')
        rl.addWidget(self._labeled_row('Warning popup 1', self.def_session_warn1))
        rl.addWidget(self._labeled_row('Warning popup 2', self.def_session_warn2))
        save = QPushButton('Save session defaults'); save.clicked.connect(self.save_timers); rl.addWidget(save)
        row.addWidget(right,1)
        layout.addLayout(row)
        layout.addStretch(1)
        self.tabs.addTab(scroll, 'Session')

    def build_reminders(self) -> None:
        scroll, page, layout = self.scroll_page()
        layout.setSpacing(14)
        layout.setContentsMargins(22,20,22,30)

        top = QHBoxLayout(); top.setSpacing(12)
        rem_card, g1 = self._settings_card('USAGE REMINDERS', 'Popup reminders for total screen time and for each app / website.')
        self.rem_total_enabled = ToggleSwitch('Remind for total screen time', accent='#44D05C', motion=not bool(self.cfg.get('appearance',{}).get('reduced_motion',False))) if ToggleSwitch is not None else SwitchControl('Remind for total screen time')
        self.rem_per_enabled = ToggleSwitch('Remind for every app + website', accent='#44D05C', motion=not bool(self.cfg.get('appearance',{}).get('reduced_motion',False))) if ToggleSwitch is not None else SwitchControl('Remind for every app + website')
        self.rem_thresholds = QLineEdit('15,30,45,60,120')
        self.rem_popup_sec = WheelTimeSpinBox(); self.rem_popup_sec.setRange(2, 60); self.rem_popup_sec.setSuffix(' sec')
        g1.addWidget(self._switch_row(self.rem_total_enabled))
        g1.addWidget(self._switch_row(self.rem_per_enabled))
        g1.addWidget(self._labeled_row('Threshold minutes', self.rem_thresholds, 'Comma-separated: 15,30,45,60,120'))
        g1.addWidget(self._labeled_row('Popup auto-close', self.rem_popup_sec))
        top.addWidget(rem_card,1)

        long_card, g2 = self._settings_card('LONG BREAKS', 'A more serious reset after extended active use.')
        self.long_enabled = ToggleSwitch('Enable long breaks', accent='#44D05C', motion=not bool(self.cfg.get('appearance',{}).get('reduced_motion',False))) if ToggleSwitch is not None else SwitchControl('Enable long breaks')
        self.long_after = WheelTimeSpinBox(); self.long_after.setRange(10, 600); self.long_after.setSuffix(' min active')
        self.long_mode = QComboBox()
        self.long_mode.addItems(['After active minutes (align with short breaks)', 'Replace every Nth short break'])
        self.long_every_n = WheelTimeSpinBox(); self.long_every_n.setRange(1, 20); self.long_every_n.setSuffix(' short breaks')
        _long_mode_signal = getattr(self.long_mode, 'currentIndexChanged', None)
        if hasattr(_long_mode_signal, 'connect'):
            _long_mode_signal.connect(self._update_long_mode_controls)
        self.long_duration = WheelTimeSpinBox(); self.long_duration.setRange(1, 120); self.long_duration.setSuffix(' min block')
        self.long_warn = WheelTimeSpinBox(); self.long_warn.setRange(0, 120); self.long_warn.setSuffix(' min before')
        g2.addWidget(self._switch_row(self.long_enabled))
        g2.addWidget(self._labeled_row('Schedule long break', self.long_mode))
        g2.addWidget(self._labeled_row('After active use', self.long_after, 'Round up to the next short-break slot, replacing it.'))
        g2.addWidget(self._labeled_row('Replace every', self.long_every_n, 'For example: every 3rd scheduled short break becomes a long break.'))
        g2.addWidget(self._labeled_row('Break duration', self.long_duration))
        g2.addWidget(self._labeled_row('Warning popup', self.long_warn))
        top.addWidget(long_card,1)
        layout.addLayout(top)

        bottom = QHBoxLayout(); bottom.setSpacing(12)
        over_card, g3 = self._settings_card('OVERUSE / PERMABLOCK', 'If you go over a total cap, flash a repeated overlay or force a hard block.')
        self.over_enabled = ToggleSwitch('Enable repeated overlay after total cap', accent='#44D05C', motion=not bool(self.cfg.get('appearance',{}).get('reduced_motion',False))) if ToggleSwitch is not None else SwitchControl('Enable repeated overlay after total cap')
        self.over_hard = ToggleSwitch('Also hard-block windows after the cap', accent='#44D05C', motion=not bool(self.cfg.get('appearance',{}).get('reduced_motion',False))) if ToggleSwitch is not None else SwitchControl('Also hard-block windows after the cap')
        self.over_hours = WheelTimeSpinBox(); self.over_hours.setRange(1, 24); self.over_hours.setSuffix(' hours total')
        self.over_flash = WheelTimeSpinBox(); self.over_flash.setRange(1, 60); self.over_flash.setSuffix(' sec visible')
        self.over_repeat = WheelTimeSpinBox(); self.over_repeat.setRange(5, 600); self.over_repeat.setSuffix(' sec between')
        self.over_msg = QLineEdit('You are over your screen-time cap. Close this and go offline.')
        g3.addWidget(self._switch_row(self.over_enabled))
        g3.addWidget(self._switch_row(self.over_hard))
        g3.addWidget(self._labeled_row('When over', self.over_hours))
        g3.addWidget(self._labeled_row('Flash overlay for', self.over_flash))
        g3.addWidget(self._labeled_row('Repeat every', self.over_repeat))
        g3.addWidget(self._labeled_row('Message', self.over_msg))
        bottom.addWidget(over_card, 2)

        quick, ql = self._settings_card('SAVE', 'Apply long-break, reminder, and overuse settings together.')
        save_rem = QPushButton('Save reminder settings')
        save_rem.clicked.connect(self.save_reminders)
        ql.addWidget(save_rem)
        bottom.addWidget(quick,1)
        layout.addLayout(bottom)
        layout.addStretch(1)
        self.tabs.addTab(scroll, 'Reminders')

    def build_bypass(self) -> None:
        scroll, page, layout = self.scroll_page()
        box = QGroupBox("Override / Bypass challenge")
        g = QGridLayout(box)
        self.bypass_enabled = SwitchControl("Enable override challenges")
        self.override_minutes = WheelTimeSpinBox(); self.override_minutes.setRange(1, 240); self.override_minutes.setSuffix(" min")
        self.override_delay = WheelTimeSpinBox(); self.override_delay.setRange(0, 600); self.override_delay.setSuffix(" sec")
        self.override_cooldown = WheelTimeSpinBox(); self.override_cooldown.setRange(0, 240); self.override_cooldown.setSuffix(" min")
        self.gate_grace = WheelTimeSpinBox(); self.gate_grace.setRange(1, 240); self.gate_grace.setSuffix(" min")
        self.password = QLineEdit(); self.password.setEchoMode(QLineEdit.Password)
        self.prompt_template = QTextEdit(); self.prompt_template.setMinimumHeight(180)
        save = QPushButton("Save bypass settings")
        test = QPushButton("Test override overlay")
        save.clicked.connect(self.save_bypass)
        test.clicked.connect(self.test_override_overlay)
        row = 0
        g.addWidget(self.bypass_enabled, row, 0, 1, 2); row += 1
        for label, widget in [("Override duration", self.override_minutes), ("Override button delay", self.override_delay), ("Cooldown", self.override_cooldown), ("Entry gate grace", self.gate_grace), ("Optional password", self.password)]:
            g.addWidget(QLabel(label), row, 0); g.addWidget(widget, row, 1); row += 1
        g.addWidget(QLabel("Prompt template"), row, 0); g.addWidget(self.prompt_template, row, 1); row += 1
        g.addWidget(save, row, 0); g.addWidget(test, row, 1, 1, 2)
        layout.addWidget(box)
        help_txt = QLabel("Available placeholders: {target}, {kind}, {duration}, {date}, {time}, {code}. Pasting is disabled in the real challenge box.")
        help_txt.setWordWrap(True)
        layout.addWidget(help_txt)
        layout.addStretch(1)
        self.tabs.addTab(scroll, "Bypass")

    def build_diagnostics(self) -> None:
        scroll, page, layout = self.scroll_page()
        refresh = QPushButton("Refresh diagnostics")
        refresh.clicked.connect(self.refresh_diagnostics)
        self.diag_text = QTextEdit(); self.diag_text.setReadOnly(True)
        layout.addWidget(refresh)
        layout.addWidget(self.diag_text)
        self.tabs.addTab(scroll, "Diagnostics")

    def refresh_all(self) -> None:
        self.cfg = load_config(); self.usage = load_usage()
        self.populate_apps(); self.populate_websites(); self.populate_breaks(); self.populate_schedules(); self.populate_timers(); self.populate_reminders(); self.populate_bypass(); self.refresh_diagnostics()

    def start_monitor(self) -> None:
        if self.monitor is None:
            if PID_PATH.exists():
                try:
                    if pid_alive(int(PID_PATH.read_text().strip())):
                        self.start_passive_updates()
                        return
                except (ValueError, OSError):
                    pass
            self.monitor = Monitor(headless=False)
            if not self.monitor.enabled:
                self.monitor.stop()
                self.monitor = None
                self.start_passive_updates()
                return
            self.stop_passive_updates()
            self.monitor.updated.connect(self.update_dashboard)
            self.start_btn.setEnabled(False); self.stop_btn.setEnabled(True)

    def stop_monitor(self) -> None:
        self.stop_passive_updates()
        if self.monitor is not None:
            self.monitor.stop()
            self.monitor = None
            self.start_btn.setEnabled(True); self.stop_btn.setEnabled(False)

    def start_passive_updates(self) -> None:
        if getattr(self, "passive_timer", None) is None:
            self.passive_timer = QTimer(self)
            self.passive_timer.timeout.connect(self.passive_update)
        self.passive_timer.start(1500)
        self.start_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)
        self.passive_update()

    def stop_passive_updates(self) -> None:
        if getattr(self, "passive_timer", None) is not None:
            self.passive_timer.stop()

    def passive_update(self) -> None:
        usage = load_usage()
        day = ensure_today(usage)
        active = detect_active_window()
        self.update_dashboard({
            "active": active,
            "website": (matched_website(load_config(), active.title, active.app_key) or [None])[0],
            "total_seconds": day.get("total_seconds", 0),
            "pause_reason": "",
            "last_enforcement": "Background monitor running (check focusfence.log for actions)",
        })

    def start_background_gui(self) -> None:
        self.stop_monitor()
        start_background(silent=False)
        QMessageBox.information(self, "Background", "Background tracking requested. Close the dashboard if you prefer; it will stay running.")

    def stop_background_gui(self) -> None:
        stop_background(silent=False)
        self.stop_passive_updates()
        self.start_monitor()

    def update_dashboard(self, data: Dict[str, Any]) -> None:
        self.usage = load_usage()
        active: ActiveWindow = data.get("active", ActiveWindow())
        self.total_label.setText(f"Total screen time today: {fmt_seconds(data.get('total_seconds', 0))}")
        self.app_label.setText(f"Focused app: {active.app_key}   |   {active.title[:90]}")
        self.site_label.setText(f"Matched website: {data.get('website') or '—'}")
        pause = data.get("pause_reason")
        self.pause_label.setText(f"Tracking paused: {pause}" if pause else "Tracking: active")
        br_state = self.usage.get("break_state", {})
        next_break = br_state.get("next_due_at") or "—"
        if br_state.get("disabled_until_date") == today_key():
            next_break = "disabled for today"
        next_text, _ = next_break_countdown(load_config(), self.usage, in_break=bool(self.monitor and self.monitor.break_block is not None))
        self.break_next_label.setText(next_text)
        self.update_mini_toggle_labels()
        sess = self.usage.get("session_timer", {})
        if sess.get("active"):
            self.session_status_label.setText(f"Focus session: {fmt_seconds(sess.get('remaining_active_seconds', 0))} remaining, cycle {int(sess.get('cycle', 0)) + 1}")
        elif sess.get("waiting_for_break"):
            self.session_status_label.setText("Focus session: break in progress")
        else:
            self.session_status_label.setText("Focus session: inactive")
        self.enforce_label.setText(f"Last block: {data.get('last_enforcement') or '—'}")

    def reset_today_gui(self) -> None:
        if self.locked_settings():
            QMessageBox.warning(self, "Settings locked", "Cannot reset screen time while protection lock is active.")
            return
        if self.cfg.get("overuse", {}).get("enabled") and self.cfg.get("overuse", {}).get("hard_block"):
            cap = float(self.cfg.get("overuse", {}).get("threshold_hours", 4)) * 3600
            if float(ensure_today(load_usage()).get("total_seconds", 0)) >= cap:
                QMessageBox.warning(self, "Daily cap reached", "Use Restore access if you need to clear the screen-time cap.")
                return
        if QMessageBox.question(self, "Reset today", "Reset today's usage counters?") == QMessageBox.Yes:
            reset_today(); self.refresh_all()

    def restore_gui(self) -> None:
        from PySide6.QtWidgets import QInputDialog
        typed, ok = QInputDialog.getText(self, "Restore access", "Type EMERGENCY RESTORE to clear active downtime and protection locks:")
        if ok and typed.strip() == "EMERGENCY RESTORE":
            restore_access(); self.refresh_all()
            QMessageBox.information(self, "Restored", "Emergency access restored.")

    def force_lock_now(self) -> None:
        if self.locked_settings():
            QMessageBox.warning(self, "Locked", "Settings are already locked.")
            return
        mins = self.force_minutes.value()
        until = dt.datetime.now() + dt.timedelta(minutes=mins)
        self.cfg["downtime"]["active_until"] = until.isoformat(timespec="seconds")
        self.cfg["downtime"]["targets"] = [x.strip().lower() for x in self.force_targets.text().split(",") if x.strip()]
        self.cfg["downtime"]["lock_settings"] = self.force_lock_settings.isChecked()
        if self.force_lock_settings.isChecked():
            self.cfg["protection_lock"]["settings_locked_until"] = until.isoformat(timespec="seconds")
            self.cfg["protection_lock"]["require_override_to_change_limits"] = True
        save_config(self.cfg)
        QMessageBox.information(self, "Focus lockdown", f"Selected apps and sites are locked until {until.strftime('%H:%M')}.")

    def populate_apps(self) -> None:
        apps = self.cfg.get("apps", {})
        self.apps_table.setRowCount(0)
        for key, rule in apps.items():
            r = self.apps_table.rowCount(); self.apps_table.insertRow(r)
            title_text = f"{self._brand_icon(key)}  {self._pretty_rule_name(key, rule, 'app')}\n{self._entity_subtitle(key, '')}"
            title = QTableWidgetItem(title_text)
            title.setData(Qt.UserRole, key)
            limit = int(float(rule.get('limit_minutes', 0) or 0))
            mins = f'{limit} min' if limit != 1 else '1 min'
            limit_item = QTableWidgetItem(mins)
            self.apps_table.setItem(r, 0, title)
            self.apps_table.setItem(r, 1, limit_item)
            if hasattr(self.apps_table, 'setRowHeight'): self.apps_table.setRowHeight(r, 89)

    def add_focused_app(self) -> None:
        if self.locked_settings():
            QMessageBox.warning(self, "Locked", "Rules cannot be changed while protection lock is active.")
            return
        self.hide()
        QTimer.singleShot(2500, self._finish_add_focused_app)

    def _finish_add_focused_app(self) -> None:
        active = detect_active_window()
        self.show(); self.raise_(); self.activateWindow()
        if active.error:
            QMessageBox.warning(self, "Detect failed", active.error); return
        key = active.app_key
        if key in {"python.exe", "pythonw.exe"}:
            QMessageBox.warning(self, "Try again", "It still detected FocusFence/Python. Click the target app after pressing the button."); return
        self.cfg.setdefault("apps", {})[key] = {
            "display_name": key,
            "limit_minutes": 30,
            "action": "window-overlay",
            "entry_gate": False,
            "message": "Are you sure you want to open {target} right now?",
            "override_allowed": True,
        }
        save_config(self.cfg); self.refresh_all()

    def save_apps_table(self) -> None:
        if self.locked_settings():
            QMessageBox.warning(self, "Locked", "App rules cannot be saved while protection lock is active.")
            return
        apps: Dict[str, Any] = {}
        for r in range(self.apps_table.rowCount()):
            item0 = self.apps_table.item(r, 0)
            item1 = self.apps_table.item(r, 1)
            if not item0:
                continue
            key = str(item0.data(Qt.UserRole) or '').strip().lower()
            if not key:
                continue
            try:
                limit = float(str(item1.text()).split()[0]) if item1 else 0
            except Exception:
                limit = 0
            old_rule = self.cfg.get("apps", {}).get(key, {})
            apps[key] = {**old_rule, "display_name": old_rule.get('display_name', key), "limit_minutes": max(0, limit)}
        self.cfg["apps"] = apps
        if self.save_cfg(): QMessageBox.information(self, "Saved", "App rules saved.")

    def delete_selected_app(self) -> None:
        if self.locked_settings():
            QMessageBox.warning(self, "Locked", "Rules cannot be deleted while protection lock is active.")
            return
        rows = sorted({i.row() for i in self.apps_table.selectedIndexes()}, reverse=True)
        keys=[]
        for r in rows:
            item=self.apps_table.item(r,0)
            if item: keys.append(str(item.data(Qt.UserRole) or ''))
        for key in keys:
            self.cfg.get('apps', {}).pop(key, None)
        if keys and self.save_cfg(): self.refresh_all()

    def populate_websites(self) -> None:
        sites = self.cfg.get("websites", {})
        self.web_table.setRowCount(0)
        for key, rule in sites.items():
            r = self.web_table.rowCount(); self.web_table.insertRow(r)
            name = self._brand_title(key, rule, 'website')
            subtitle = self._entity_subtitle('', key)
            banner = QTableWidgetItem(f"{self._brand_icon(key)}  {name}\n{subtitle}")
            banner.setData(Qt.UserRole, key)
            limit = int(float(rule.get('limit_minutes', 0) or 0))
            mins = f'{limit} min' if limit != 1 else '1 min'
            limit_item = QTableWidgetItem(mins)
            self.web_table.setItem(r, 0, banner)
            self.web_table.setItem(r, 1, limit_item)
            if hasattr(self.web_table, 'setRowHeight'): self.web_table.setRowHeight(r, 89)

    def add_website(self) -> None:
        if self.locked_settings():
            QMessageBox.warning(self, "Locked", "Rules cannot be changed while protection lock is active.")
            return
        key = self.new_site.text().strip().lower()
        if not key: return
        self.cfg.setdefault("websites", {})[key] = {"display_name": key.replace('www.','').split('.')[0].upper(), "limit_minutes": 30, "action": "redirect-tab", "entry_gate": False, "message": "Are you sure you want to use {target} right now?", "override_allowed": True}
        self.new_site.clear(); save_config(self.cfg); self.refresh_all()

    def save_websites_table(self) -> None:
        if self.locked_settings():
            QMessageBox.warning(self, "Locked", "Website rules cannot be saved while protection lock is active.")
            return
        sites: Dict[str, Any] = {}
        for r in range(self.web_table.rowCount()):
            item0 = self.web_table.item(r, 0)
            item1 = self.web_table.item(r, 1)
            if not item0:
                continue
            key = str(item0.data(Qt.UserRole) or '').strip().lower()
            if not key:
                continue
            try:
                limit = float(str(item1.text()).split()[0]) if item1 else 0
            except Exception:
                limit = 0
            old_rule = self.cfg.get("websites", {}).get(key, {})
            sites[key] = {**old_rule, "display_name": old_rule.get('display_name', key), "limit_minutes": max(0, limit)}
        self.cfg["websites"] = sites
        if self.save_cfg(): QMessageBox.information(self, "Saved", "Website rules saved.")

    def delete_selected_website(self) -> None:
        if self.locked_settings():
            QMessageBox.warning(self, "Locked", "Rules cannot be deleted while protection lock is active.")
            return
        rows = sorted({i.row() for i in self.web_table.selectedIndexes()}, reverse=True)
        keys=[]
        for r in rows:
            item=self.web_table.item(r,0)
            if item: keys.append(str(item.data(Qt.UserRole) or ''))
        for key in keys:
            self.cfg.get('websites', {}).pop(key, None)
        if keys and self.save_cfg(): self.refresh_all()

    def update_mini_toggle_labels(self) -> None:
        cfg = load_config()
        visible = bool(cfg.get("breaks", {}).get("mini_timer_visible", True))
        label = "Hide mini break timer" if visible else "Show mini break timer"
        self.mini_toggle_btn.setText(label)
        self.break_mini_toggle.setText(label)

    def toggle_mini_timer(self) -> None:
        # This is a visibility preference, not a way to change the enforced
        # limit; it remains accessible even while protection settings are locked.
        cfg = load_config()
        br = cfg.setdefault("breaks", {})
        br["mini_timer_visible"] = not bool(br.get("mini_timer_visible", True))
        save_config(cfg)
        self.cfg = cfg
        self.update_mini_toggle_labels()
        if self.monitor is not None:
            self.monitor.reload()
            self.monitor.refresh_mini_timer()
        # A running background monitor checks the same config each tick.

    def populate_breaks(self) -> None:
        br = self.cfg.get("breaks", {}); tr = self.cfg.get("tracking", {}); bg = self.cfg.get("background", {})
        self.break_enabled.setChecked(bool(br.get("enabled", True)))
        self.first_after.setValue(int(br.get("first_after_minutes", 45)))
        self.repeat_every.setValue(int(br.get("repeat_every_minutes", 45)))
        self.pre_warning.setValue(int(br.get("pre_warning_minutes", 5)))
        self.idle_reset_enabled.setChecked(bool(br.get('reset_after_idle_enabled', True)))
        self.idle_reset_minutes.setValue(int(br.get('reset_after_idle_minutes', 5)))
        self.break_duration.setValue(int(br.get("break_duration_seconds", 30)))
        self.warning_size.setValue(int(br.get("warning_popup_percent", 50)))
        self.break_overlay_mode.setCurrentText(str(br.get("overlay_mode", "screen-overlay")))
        self.break_delay.setValue(int(br.get("button_delay_seconds", 0)))
        self.postpone_min.setValue(int(br.get("postpone_minutes", 5)))
        self.idle_after.setValue(int(tr.get("idle_after_seconds", 120)))
        self.pause_idle.setChecked(bool(tr.get("pause_when_idle", True)))
        self.pause_locked.setChecked(bool(tr.get("pause_when_locked", True)))
        self.keep_bg.setChecked(bool(bg.get("keep_running_after_close", False)))
        self.bg_track.setChecked(bool(bg.get("track_usage", True)))
        self.bg_breaks.setChecked(bool(bg.get("breaks", True)))
        self.bg_sched.setChecked(bool(bg.get("scheduled_blocks", True)))
        self.update_mini_toggle_labels()

    def save_breaks(self) -> None:
        self.cfg["breaks"]["enabled"] = self.break_enabled.isChecked()
        self.cfg["breaks"]["first_after_minutes"] = self.first_after.value()
        self.cfg["breaks"]["repeat_every_minutes"] = self.repeat_every.value()
        self.cfg["breaks"]["pre_warning_minutes"] = self.pre_warning.value()
        self.cfg['breaks']['reset_after_idle_enabled'] = self.idle_reset_enabled.isChecked()
        self.cfg['breaks']['reset_after_idle_minutes'] = self.idle_reset_minutes.value()
        self.cfg["breaks"]["break_duration_seconds"] = self.break_duration.value()
        self.cfg["breaks"]["warning_popup_percent"] = self.warning_size.value()
        self.cfg["breaks"]["overlay_mode"] = self.break_overlay_mode.currentText()
        self.cfg["breaks"]["button_delay_seconds"] = self.break_delay.value()
        self.cfg["breaks"]["postpone_minutes"] = self.postpone_min.value()
        self.cfg["tracking"]["idle_after_seconds"] = self.idle_after.value()
        self.cfg["tracking"]["pause_when_idle"] = self.pause_idle.isChecked()
        self.cfg["tracking"]["pause_when_locked"] = self.pause_locked.isChecked()
        self.cfg["background"]["keep_running_after_close"] = self.keep_bg.isChecked()
        self.cfg["background"]["track_usage"] = self.bg_track.isChecked()
        self.cfg["background"]["breaks"] = self.bg_breaks.isChecked()
        self.cfg["background"]["scheduled_blocks"] = self.bg_sched.isChecked()
        if self.save_cfg(): QMessageBox.information(self, "Saved", "Break/background settings saved.")

    def test_break_warning(self) -> None:
        bw = BreakWarningWindow(self.cfg, max(10, int(self.cfg.get("breaks", {}).get("pre_warning_minutes", 5)) * 60), can_postpone=True)
        self._test_break_warning = bw
        bw.show()

    def test_break_overlay(self) -> None:
        bo = BreakBlockOverlay(self.cfg)
        self._test_break_block = bo
        bo.show()
        bo.raise_()
        bo.activateWindow()

    def populate_schedules(self) -> None:
        self.sched_table.setRowCount(0)
        for s in self.cfg.get("schedules", []):
            r = self.sched_table.rowCount(); self.sched_table.insertRow(r)
            enabled = SwitchControl(); enabled.setChecked(bool(s.get("enabled", True))); self.sched_table.setCellWidget(r, 0, enabled)
            vals = [s.get("kind", "website"), s.get("target", ""), ",".join(s.get("days", [])), s.get("start", "00:00"), s.get("end", "23:59"), s.get("action", "redirect-tab")]
            for c, v in enumerate(vals, start=1): self.sched_table.setItem(r, c, QTableWidgetItem(str(v)))

    def add_schedule(self) -> None:
        if self.locked_settings():
            QMessageBox.warning(self, "Locked", "Schedules cannot be changed while protection lock is active.")
            return
        s = {"enabled": True, "kind": self.s_kind.currentText(), "target": self.s_target.text().strip().lower(), "days": [x.strip().lower()[:3] for x in self.s_days.text().split(",") if x.strip()], "start": self.s_start.text().strip(), "end": self.s_end.text().strip(), "action": self.s_action.currentText()}
        self.cfg.setdefault("schedules", []).append(s); save_config(self.cfg); self.refresh_all()

    def save_schedules_table(self) -> None:
        schedules = []
        for r in range(self.sched_table.rowCount()):
            enabled = self.sched_table.cellWidget(r, 0).isChecked()
            vals = [self.sched_table.item(r, c).text().strip() if self.sched_table.item(r, c) else "" for c in range(1, 7)]
            schedules.append({"enabled": enabled, "kind": vals[0], "target": vals[1].lower(), "days": [x.strip().lower()[:3] for x in vals[2].split(",") if x.strip()], "start": vals[3], "end": vals[4], "action": vals[5]})
        self.cfg["schedules"] = schedules
        if self.save_cfg(): QMessageBox.information(self, "Saved", "Schedules saved.")

    def delete_selected_schedule(self) -> None:
        if self.locked_settings():
            QMessageBox.warning(self, "Locked", "Schedules cannot be changed while protection lock is active.")
            return
        rows = sorted({i.row() for i in self.sched_table.selectedIndexes()}, reverse=True)
        for r in rows: self.sched_table.removeRow(r)
        self.save_schedules_table()

    def populate_timers(self) -> None:
        st = self.cfg.get("session_timer", {})
        for attr, key, default in [("session_work", "work_minutes", 20), ("session_break", "break_minutes", 5), ("session_warn1", "warning_minutes_1", 5), ("session_warn2", "warning_minutes_2", 1), ("def_session_work", "work_minutes", 20), ("def_session_break", "break_minutes", 5), ("def_session_warn1", "warning_minutes_1", 5), ("def_session_warn2", "warning_minutes_2", 1)]:
            if hasattr(self, attr):
                getattr(self, attr).setValue(int(st.get(key, default)))

    def save_timers(self) -> None:
        self.cfg.setdefault("session_timer", {})["work_minutes"] = self.def_session_work.value()
        self.cfg.setdefault("session_timer", {})["break_minutes"] = self.def_session_break.value()
        self.cfg.setdefault("session_timer", {})["warning_minutes_1"] = self.def_session_warn1.value()
        self.cfg.setdefault("session_timer", {})["warning_minutes_2"] = self.def_session_warn2.value()
        if self.save_cfg():
            QMessageBox.information(self, "Saved", "Session timer defaults saved.")
            self.populate_timers()

    def start_session_gui(self) -> None:
        usage = load_usage()
        work = self.session_work.value() * 60
        warnings = [x for x in [self.session_warn1.value(), self.session_warn2.value()] if x > 0]
        usage["session_timer"] = {
            "active": True,
            "started_at": now_iso(),
            "work_seconds": work,
            "remaining_active_seconds": work,
            "break_seconds": self.session_break.value() * 60,
            "warning_minutes": sorted(set(warnings), reverse=True),
            "shown_warnings": [],
            "waiting_for_break": False,
            "cycle": 0,
        }
        save_usage(usage)
        QMessageBox.information(self, "Session started", f"Session runs for {self.session_work.value()} min of active use, then takes a {self.session_break.value()} min break and repeats.")

    def stop_session_gui(self) -> None:
        usage = load_usage()
        usage.setdefault("session_timer", {})["active"] = False
        save_usage(usage)
        QMessageBox.information(self, "Session stopped", "The active session timer was stopped.")

    def _update_long_mode_controls(self, *_args) -> None:
        by_count = self.long_mode.currentIndex() == 1
        self.long_after.setEnabled(not by_count)
        self.long_every_n.setEnabled(by_count)

    def populate_reminders(self) -> None:
        rem = self.cfg.get("reminders", {})
        self.rem_total_enabled.setChecked(bool(rem.get("total_enabled", True)))
        self.rem_per_enabled.setChecked(bool(rem.get("per_app_site_enabled", True)))
        self.rem_thresholds.setText(",".join(str(x) for x in parse_minutes_list(rem.get("threshold_minutes", [15, 30, 45, 60, 120]))))
        self.rem_popup_sec.setValue(int(rem.get("popup_seconds", 8)))
        lb = self.cfg.get("long_breaks", {})
        self.long_enabled.setChecked(bool(lb.get("enabled", True)))
        self.long_after.setValue(int(lb.get("after_minutes", 60)))
        self.long_mode.setCurrentIndex(1 if lb.get('schedule_mode') == 'every_n_short_breaks' else 0)
        self.long_every_n.setValue(int(lb.get('every_n_short_breaks', 3)))
        self._update_long_mode_controls()
        self.long_duration.setValue(int(lb.get("duration_minutes", 5)))
        self.long_warn.setValue(int(lb.get("pre_warning_minutes", 5)))
        ov = self.cfg.get("overuse", {})
        self.over_enabled.setChecked(bool(ov.get("enabled", False)))
        self.over_hard.setChecked(bool(ov.get("hard_block", False)))
        self.over_hours.setValue(int(float(ov.get("threshold_hours", 4.0))))
        self.over_flash.setValue(int(ov.get("flash_seconds", 5)))
        self.over_repeat.setValue(int(ov.get("repeat_seconds", 20)))
        self.over_msg.setText(str(ov.get("message", "You are over your screen-time cap. Close this and go offline.")))

    def save_reminders(self) -> None:
        self.cfg.setdefault("reminders", {})["total_enabled"] = self.rem_total_enabled.isChecked()
        self.cfg.setdefault("reminders", {})["per_app_site_enabled"] = self.rem_per_enabled.isChecked()
        self.cfg.setdefault("reminders", {})["threshold_minutes"] = parse_minutes_list(self.rem_thresholds.text()) or [15, 30, 45, 60, 120]
        self.cfg.setdefault("reminders", {})["popup_seconds"] = self.rem_popup_sec.value()
        self.cfg.setdefault("long_breaks", {})["enabled"] = self.long_enabled.isChecked()
        self.cfg.setdefault("long_breaks", {})["after_minutes"] = self.long_after.value()
        self.cfg['long_breaks']['schedule_mode'] = 'every_n_short_breaks' if self.long_mode.currentIndex() == 1 else 'after_minutes'
        self.cfg['long_breaks']['every_n_short_breaks'] = self.long_every_n.value()
        self.cfg.setdefault("long_breaks", {})["duration_minutes"] = self.long_duration.value()
        self.cfg.setdefault("long_breaks", {})["pre_warning_minutes"] = self.long_warn.value()
        self.cfg.setdefault("overuse", {})["enabled"] = self.over_enabled.isChecked()
        self.cfg.setdefault("overuse", {})["hard_block"] = self.over_hard.isChecked()
        self.cfg.setdefault("overuse", {})["threshold_hours"] = float(self.over_hours.value())
        self.cfg.setdefault("overuse", {})["flash_seconds"] = self.over_flash.value()
        self.cfg.setdefault("overuse", {})["repeat_seconds"] = self.over_repeat.value()
        self.cfg.setdefault("overuse", {})["message"] = self.over_msg.text()
        if self.save_cfg():
            QMessageBox.information(self, "Saved", "Reminders, long breaks, and overuse settings saved.")

    def populate_bypass(self) -> None:
        bp = self.cfg.get("bypass", {})
        self.bypass_enabled.setChecked(bool(bp.get("enabled", True)))
        self.override_minutes.setValue(int(bp.get("override_minutes", 10)))
        self.override_delay.setValue(int(bp.get("button_delay_seconds", 5)))
        self.override_cooldown.setValue(int(bp.get("cooldown_minutes", 5)))
        self.gate_grace.setValue(int(bp.get("gate_grace_minutes", 20)))
        self.password.setText(str(bp.get("password", "")))
        self.prompt_template.setPlainText(str(bp.get("prompt_template", DEFAULT_CONFIG["bypass"]["prompt_template"])))

    def save_bypass(self) -> None:
        self.cfg["bypass"]["enabled"] = self.bypass_enabled.isChecked()
        self.cfg["bypass"]["override_minutes"] = self.override_minutes.value()
        self.cfg["bypass"]["button_delay_seconds"] = self.override_delay.value()
        self.cfg["bypass"]["cooldown_minutes"] = self.override_cooldown.value()
        self.cfg["bypass"]["gate_grace_minutes"] = self.gate_grace.value()
        self.cfg["bypass"]["password"] = self.password.text()
        self.cfg["bypass"]["prompt_template"] = self.prompt_template.toPlainText()
        if self.save_cfg(): QMessageBox.information(self, "Saved", "Bypass settings saved.")

    def test_override_overlay(self) -> None:
        active = detect_active_window()
        rect = active.rect if not active.error else (100, 100, 800, 500)
        ov = OverrideOverlay(rect, self.cfg, "website", "youtube", "Test override prompt")
        ov.allowed.connect(lambda k, t, m: QMessageBox.information(self, "Override", f"Override granted for {t}."))
        self._test_override_overlay = ov
        ov.show()

    def refresh_diagnostics(self) -> None:
        active = detect_active_window()
        usage = load_usage(); day = ensure_today(usage)
        lines = [
            f"FocusFence version: {APP_VERSION}",
            f"Windows: {platform.platform()}",
            f"Config: {CONFIG_PATH}",
            f"Usage: {USAGE_PATH}",
            f"pywin32 loaded: {win32gui is not None}",
            f"psutil loaded: {psutil is not None}",
            f"pyautogui loaded: {pyautogui is not None}",
            f"Idle seconds: {idle_seconds():.1f}",
            f"Active error: {active.error or 'none'}",
            f"Active hwnd: {active.hwnd}",
            f"Active process: {active.process_name}",
            f"Active pid: {active.pid}",
            f"Active title: {active.title}",
            f"Active rect: {active.rect}",
            f"Matched website: {(matched_website(load_config(), active.title, active.app_key) or ['—'])[0]}",
            f"Total today: {fmt_seconds(day.get('total_seconds', 0))}",
            f"Background PID file: {PID_PATH if PID_PATH.exists() else 'not running'}",
        ]
        self.diag_text.setPlainText("\n".join(lines))

    def closeEvent(self, event) -> None:  # type: ignore[override]
        try:
            self.cfg = load_config()
            if self.cfg.get("background", {}).get("keep_running_after_close"):
                self.stop_monitor()
                start_background(silent=True)
        except Exception as e:
            log(f"close background failed: {e}")
        super().closeEvent(event)


# ------------------------- Pixel visual layer -------------------------
# The monitoring/blocking engine above is unchanged. This UI adapts the existing
# controls and settings; it does not launch a second tracking process.
if QT_AVAILABLE:
    from PySide6.QtGui import QColor, QPainter, QPixmap, QPen
    from PySide6.QtWidgets import QColorDialog, QStackedWidget, QSizePolicy

PIXEL_ASSET = ASSETS_DIR / "pixel_night.png"
# Preset swatches: key -> (label, accent). Full palettes live in focusfence_theme.
THEME_PRESETS = {key: (palette['label'], palette['accent']) for key, palette in THEME_PALETTES.items()}


def valid_hex(value: str) -> bool:
    return bool(re.fullmatch(r"#[0-9a-fA-F]{6}", str(value).strip()))


def hex_rgb(value: str):
    value = value.lstrip('#')
    return (int(value[:2], 16), int(value[2:4], 16), int(value[4:6], 16))


def theme_qss(theme: dict) -> str:
    """One flat-color palette for ALL interface controls; no gradients or shadows."""
    c = theme.get('accent', '#39EF94')
    if not valid_hex(c): c = '#39EF94'
    bg = theme.get('background', '#07111f')
    if not valid_hex(bg): bg = '#07111f'
    panel = theme.get('panel', '#0d1b2f')
    if not valid_hex(panel): panel = '#0d1b2f'
    text = theme.get('text', '#ecfff7')
    if not valid_hex(text): text = '#ecfff7'
    mut = theme.get('muted', '#9fb7c7')
    if not valid_hex(mut): mut = '#9fb7c7'
    rr, gg, bb = hex_rgb(panel)
    a = max(35, min(100, int(theme.get('glass_alpha', 86) or 86))) / 100
    # Native windows are individually opaque; glass effect is local to painted
    # background. Avoid Qt compositor transparency for screen blockers.
    panel_rgba = f'rgba({rr},{gg},{bb},{int(a*255)})'
    appearance = theme.get('appearance', {})
    # Pixel options are read from theme; legacy configs retain defaults.
    width = max(1, min(5, int(theme.get('border_width', 2))))
    font_choice = 'Consolas,monospace' if theme.get('font_style', 'pixel') == 'pixel' else '"Segoe UI",Arial'
    pad = '5px 8px' if theme.get('compact_mode', False) else '9px 13px'
    return f'''QWidget {{background-color: {bg};color:{text};font-family: {font_choice};font-size: 10pt;}}
    QWidget#PixelCanvas {{ background-color: transparent; }}
    QLabel {{ background: transparent; color:{text}; border:0; }}
    QFrame[card="true"],QGroupBox {{ background-color: {panel_rgba};border: {width}px solid #34506b;border-radius:0px;padding:11px; }}
    QGroupBox::title {{subcontrol-origin: margin; left:12px;padding:0 7px;color:{c};}}
    QScrollArea {{background:transparent;border:none;}}
    QScrollArea > QWidget > QWidget {{background:transparent;}}
    QFrame#SideBar {{background-color:{panel};border-right:2px solid {c};}}
    QPushButton {{background-color:{panel};border:{width}px solid #45627d;border-radius:0px;padding:{pad};color:{text};font-weight:600;}}
    QPushButton:hover {{background-color:#213650;border:1px solid {c};color:{c};}}
    QPushButton:pressed {{background-color:{c};color:{bg};}}
    QPushButton:disabled {{color:#748698;border-color:#304052;}}
    QPushButton[nav="true"] {{background-color:transparent;border:1px solid transparent;text-align:left;padding:13px 10px;font-family:Consolas,monospace;}}
    QPushButton[nav="true"]:checked {{background-color:#1d3044;border-left:4px solid {c};color:{c};}}
    QPushButton[preset="true"] {{padding:0;border:2px solid #45627d;border-radius:0px;}}
    QPushButton[preset="true"]:checked {{border:3px solid {text};}}
    QLineEdit,QTextEdit,QSpinBox,QComboBox {{background-color:#081a2d;color:{text};border:1px solid #466583;border-radius:0px;padding:7px;selection-background-color:{c};selection-color:{bg};}}
    QLineEdit:focus,QTextEdit:focus,QSpinBox:focus,QComboBox:focus {{border:2px solid {c};}}
    QCheckBox {{spacing:9px;}}
    QCheckBox::indicator {{width:15px;height:15px;border:1px solid {c};background-color:#091b2d;}}
    QCheckBox::indicator:checked {{background-color:{c};}}
    QTabWidget::pane {{border:1px solid #47647b;background-color:{panel_rgba};}}
    QTabBar::tab {{background-color:{panel};border:1px solid #3d5672;padding:10px 18px;}}
    QTabBar::tab:selected {{color:{c};border-bottom:2px solid {c};}}
    QTableWidget {{background-color:#091a2c;alternate-background-color:#11263c;gridline-color:#344e69;}}
    QHeaderView::section {{background-color:{panel};color:{text};padding:7px;border:1px solid #344e69;}}
    QScrollBar:vertical {{background:{bg};width:11px;}}
    QScrollBar::handle:vertical {{background:#38526b;min-height:28px;}}
    QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {{height:0;}}
    '''


def get_desktop_wallpaper() -> str:
    if not IS_WINDOWS: return ''
    buf = ctypes.create_unicode_buffer(2048)
    ok = ctypes.windll.user32.SystemParametersInfoW(0x0073, len(buf), buf, 0)
    return buf.value if ok else ''


def set_desktop_wallpaper(path: str) -> bool:
    if not IS_WINDOWS or not Path(path).is_file(): return False
    # Windows SPI_SETDESKWALLPAPER; SPIF_UPDATEINIFILE | SPIF_SENDCHANGE.
    return bool(ctypes.windll.user32.SystemParametersInfoW(0x0014, 0, str(Path(path).resolve()), 0x03))


class PixelCanvas(QWidget):
    """Pixel backdrop only inside FocusFence; not an opaque blocker overlay."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('PixelCanvas')
        self._pix = QPixmap(str(PIXEL_ASSET))
        self._cached_size = None
        self._scaled = None
        self._enabled = True

    def set_pixel_background(self, enabled: bool) -> None:
        self._enabled = bool(enabled)
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        if self._enabled and not self._pix.isNull():
            # Cache once per resize. FastTransformation keeps every pixel crisp.
            size = self.size()
            if size != self._cached_size:
                self._scaled = self._pix.scaled(size, Qt.IgnoreAspectRatio, Qt.FastTransformation)
                self._cached_size = size
            p.drawPixmap(0, 0, self._scaled)
            p.fillRect(self.rect(), QColor(5, 14, 30, 90))
        else:
            p.fillRect(self.rect(), QColor(7, 17, 31))
        p.end()


class PixelUsageGraph(QWidget):
    """A genuine by-hour chart of the tracked active time, no invented data."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.values = [0.0] * 24
        self.accent = '#39EF94'
        self.setMinimumHeight(122)
        self.setMaximumHeight(158)

    def refresh(self, day: dict, accent: str):
        vals = day.get('hourly_seconds', {})
        new = [float(vals.get(str(h), 0)) for h in range(24)]
        if self.values != new or self.accent != accent:
            self.values = new
            self.accent = accent
            self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, False)
        r = self.rect().adjusted(8, 11, -8, -18)
        peak = max(1.0, max(self.values))
        count = len(self.values)
        slot = max(2, r.width() / count)
        c = QColor(self.accent)
        for h, v in enumerate(self.values):
            x = int(r.left() + h * slot + 2)
            width = max(2, int(slot - 5))
            bh = max(2, int((v / peak) * r.height())) if v else 2
            p.fillRect(x, r.bottom()-bh, width, bh, c if v else QColor(39, 64, 83))
        p.setPen(QColor(153, 178, 199))
        p.setFont(QFont('Consolas', 8))
        for h,txt in [(0,'00'),(6,'06'),(12,'12'),(18,'18'),(23,'23')]:
            p.drawText(int(r.left() + h*slot), self.height()-2, txt)
        p.end()


def pixel_card(title: str, value: QLabel, details: Optional[QWidget] = None) -> QFrame:
    card = QFrame()
    card.setProperty('card', True)
    lay = QVBoxLayout(card)
    lay.setSpacing(7)
    title_lbl = QLabel(title.upper())
    font = QFont('Consolas', 11, QFont.Bold)
    title_lbl.setFont(font)
    lay.addWidget(title_lbl)
    value.setFont(QFont('Consolas', 21, QFont.Bold))
    lay.addWidget(value)
    if details: lay.addWidget(details)
    return card


class PixelFocusFenceWindow(FocusFenceWindow):
    """Present the legacy features in a simple, independent page structure."""
    def __init__(self):
        self._last_usage_view = 0.0
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.resize(1160, 790)
        self._setup_navigation()
        self.setup_tray()
        self.apply_theme()
        self._clock = QTimer(self)
        self._clock.timeout.connect(self.refresh_clock)
        self._clock.start(20000)
        self.refresh_clock()

    def scroll_page(self):
        area = QScrollArea()
        area.setWidgetResizable(True)
        page = PixelCanvas()
        page.set_pixel_background(bool(self.cfg.get('theme', {}).get('app_pixel_background', True)))
        ly = QVBoxLayout(page)
        ly.setContentsMargins(26, 26, 26, 26)
        ly.setSpacing(17)
        area.setWidget(page)
        return area, page, ly

    def build_dashboard(self):
        scroll, page, ly = self.scroll_page()
        hero = QHBoxLayout()
        self.greeting = QLabel('GOOD EVENING!')
        self.greeting.setFont(QFont('Consolas', 26, QFont.Bold))
        self.clock_label = QLabel('')
        self.clock_label.setFont(QFont('Consolas', 12, QFont.Bold))
        self.clock_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        hero.addWidget(self.greeting, 1)
        hero.addWidget(self.clock_label)
        ly.addLayout(hero)
        subtitle = QLabel('Less noise. More time for what matters.')
        ly.addWidget(subtitle)

        row = QHBoxLayout()
        row.setSpacing(16)
        self.total_label = QLabel('0m')
        self.break_next_label = QLabel('—')
        self.session_status_label = QLabel('Inactive')
        row.addWidget(pixel_card('Total screen time', self.total_label), 1)
        row.addWidget(pixel_card('Next break', self.break_next_label), 1)
        row.addWidget(pixel_card('Session timer', self.session_status_label), 1)
        ly.addLayout(row)

        usage_card = QFrame()
        usage_card.setProperty('card', True)
        ul = QVBoxLayout(usage_card)
        graph_title = QLabel('SCREEN TIME TODAY  /  BY HOUR')
        graph_title.setFont(QFont('Consolas', 13, QFont.Bold))
        ul.addWidget(graph_title)
        self.usage_graph = PixelUsageGraph()
        ul.addWidget(self.usage_graph)
        ly.addWidget(usage_card)

        activity = QFrame()
        activity.setProperty('card', True)
        vl = QVBoxLayout(activity)
        label = QLabel('WHAT YOU USED')
        label.setFont(QFont('Consolas', 14, QFont.Bold))
        vl.addWidget(label)
        self.used_labels = [QLabel('—') for _ in range(6)]
        for lab in self.used_labels:
            lab.setFont(QFont('Consolas', 11))
            vl.addWidget(lab)
        ly.addWidget(activity)
        ly.addStretch(1)
        # Retained as a nonvisual control reference for existing mini-timer code.
        self.mini_toggle_btn = QPushButton()
        self.tabs.addTab(scroll, 'Dashboard')

    def build_schedules(self):
        super().build_schedules()
        sched = self.tabs.widget(self.tabs.count() - 1)
        lay = sched.widget().layout()
        force = QGroupBox('Focus lockdown')
        g = QGridLayout(force)
        self.force_minutes = WheelTimeSpinBox();self.force_minutes.setRange(1, 480);self.force_minutes.setValue(60)
        self.force_targets = QLineEdit('youtube,reddit,discord.exe,steam.exe')
        self.force_lock_settings = SwitchControl('Lock settings during downtime')
        self.force_lock_settings.setChecked(True)
        btn = QPushButton('Lock entertainment now')
        btn.clicked.connect(self.force_lock_now)
        g.addWidget(QLabel('Duration'),0,0);g.addWidget(self.force_minutes,0,1)
        g.addWidget(QLabel('Targets'),1,0);g.addWidget(self.force_targets,1,1)
        g.addWidget(self.force_lock_settings,2,1);g.addWidget(btn,3,1)
        lay.insertWidget(1,force)

    def build_timers(self):
        super().build_timers()
        scroll = self.tabs.widget(self.tabs.count() - 1)
        ly = scroll.widget().layout()
        setup = QGroupBox('Start a focus session')
        gl = QGridLayout(setup)
        self.session_work = WheelTimeSpinBox();self.session_work.setRange(1,480);self.session_work.setSuffix(' min')
        self.session_break = WheelTimeSpinBox();self.session_break.setRange(1,120);self.session_break.setSuffix(' min')
        self.session_warn1 = WheelTimeSpinBox();self.session_warn1.setRange(0,120)
        self.session_warn2 = WheelTimeSpinBox();self.session_warn2.setRange(0,120)
        start = QPushButton('Start session');start.clicked.connect(self.start_session_gui)
        stop = QPushButton('Stop session');stop.clicked.connect(self.stop_session_gui)
        for i,(title,widget) in enumerate([('Work',self.session_work),('Break',self.session_break),('Warning 1 (min before)',self.session_warn1),('Warning 2 (min before)',self.session_warn2)]):
            gl.addWidget(QLabel(title),i,0);gl.addWidget(widget,i,1)
        gl.addWidget(start,4,0);gl.addWidget(stop,4,1)
        ly.insertWidget(1,setup)

    def build_diagnostics(self):
        # Original diagnostic controls remain accessible under Settings.
        super().build_diagnostics()
        scroll = self.tabs.widget(self.tabs.count() - 1)
        ly = scroll.widget().layout()
        ctrl = QGroupBox('Monitor controls')
        grid = QGridLayout(ctrl)
        self.start_btn = QPushButton('Start monitor')
        self.stop_btn = QPushButton('Stop monitor')
        self.bg_start_btn = QPushButton('Start background')
        self.bg_stop_btn = QPushButton('Stop background')
        self.reset_today_btn = QPushButton('Reset today')
        self.restore_btn = QPushButton('Restore access')
        for b,func in [(self.start_btn,self.start_monitor),(self.stop_btn,self.stop_monitor),
                       (self.bg_start_btn,self.start_background_gui),(self.bg_stop_btn,self.stop_background_gui),
                       (self.reset_today_btn,self.reset_today_gui),(self.restore_btn,self.restore_gui)]:
            b.clicked.connect(func)
        for i,b in enumerate([self.start_btn,self.stop_btn,self.bg_start_btn,self.bg_stop_btn,self.reset_today_btn,self.restore_btn]):
            grid.addWidget(b,i//2,i%2)
        ly.insertWidget(0,ctrl)
        self.tabs.setTabText(self.tabs.count()-1,'Settings')

    def _setup_navigation(self):
        # QTabWidget ownership is deliberately transferred to nested page tabs;
        # the visible navigation is a fixed-width, readable sidebar.
        originals = {self.tabs.tabText(i):self.tabs.widget(i) for i in range(self.tabs.count())}
        self.tabs.clear()
        rules = QTabWidget(); rules.addTab(originals['Apps'],'Applications');rules.addTab(originals['Websites'],'Websites')
        breaks = QTabWidget();breaks.addTab(originals['Breaks'],'Regular breaks');breaks.addTab(originals['Reminders'],'Long breaks + reminders')
        nav_order = [('Dashboard',originals['Dashboard']), ('Timeline',self.build_timeline_page()),
                     ('Breaks',breaks),('Rules',rules),('Budgets',self.build_budgets_page()),
                     ('Schedules',originals['Schedules']),('Session',originals['Session']),
                     ('Bypass',originals['Bypass'])]
        shell=QWidget();outer=QHBoxLayout(shell);outer.setContentsMargins(0,0,0,0);outer.setSpacing(0)
        side = QFrame();side.setObjectName('SideBar');side.setFixedWidth(194)
        sv=QVBoxLayout(side);sv.setContentsMargins(13,25,13,20);sv.setSpacing(8)
        logo=QLabel('FOCUS\nFENCE')
        logo.setFont(QFont('Consolas', 19,QFont.Bold));logo.setWordWrap(True)
        sv.addWidget(logo)
        tiny=QLabel('STAY INTENTIONAL.');tiny.setFont(QFont('Consolas',8));sv.addWidget(tiny)
        sv.addSpacing(25)
        self.stack=QStackedWidget();self.nav_buttons={}
        for ix,(title,widget) in enumerate(nav_order):
            self.stack.addWidget(widget)
            b=QPushButton(title.upper());b.setProperty('nav',True);b.setCheckable(True)
            b.clicked.connect(lambda checked=False, i=ix: self.select_page(i))
            sv.addWidget(b);self.nav_buttons[title]=b
        sv.addStretch(1)
        self.add_recovery_and_browser_settings(originals['Settings'])
        for title, widget in [('Theme',self.build_theme_page()),('Settings',originals['Settings'])]:
            index=self.stack.addWidget(widget)
            b=QPushButton(title.upper());b.setProperty('nav',True);b.setCheckable(True)
            b.clicked.connect(lambda checked=False,i=index:self.select_page(i))
            sv.addWidget(b);self.nav_buttons[title]=b
        outer.addWidget(side);outer.addWidget(self.stack,1)
        self.setCentralWidget(shell)
        self.select_page(0)

    def build_timeline_page(self):
        scroll, page, ly = self.scroll_page()
        ly.setSpacing(14)
        ly.setContentsMargins(22,20,22,30)
        head, hl = self._settings_card('ACTIVITY HISTORY', 'Nearby visits to the same app or site combine into sessions, even if you briefly switch windows.')
        chooser=QHBoxLayout(); chooser.addWidget(QLabel('Date'))
        self.timeline_date=QComboBox();self.timeline_date.currentTextChanged.connect(self.refresh_timeline)
        chooser.addWidget(self.timeline_date)
        chooser.addStretch(1)
        refresh=QPushButton('Refresh');refresh.clicked.connect(self.refresh_timeline)
        chooser.addWidget(refresh)
        hl.addLayout(chooser)
        self.timeline_summary=QLabel(''); self.timeline_summary.setObjectName('ArcadeSupport'); self.timeline_summary.setWordWrap(True)
        hl.addWidget(self.timeline_summary)
        ly.addWidget(head)

        card, cl = self._settings_card('TIMELINE', 'Grouped sessions displayed as cleaner activity cards.')
        self.timeline_table=QTableWidget(0,3)
        self.timeline_table.setObjectName('TimelineCardsTable')
        self.timeline_table.setHorizontalHeaderLabels(['', 'Activity', 'Duration'])
        self.timeline_table.setAlternatingRowColors(False)
        self.timeline_table.setEditTriggers(QTableWidget.NoEditTriggers)
        vh = self.timeline_table.verticalHeader() if hasattr(self.timeline_table, 'verticalHeader') else None
        if vh is not None and hasattr(vh, 'setVisible'):
            vh.setVisible(False)
        hh = self.timeline_table.horizontalHeader() if hasattr(self.timeline_table, 'horizontalHeader') else None
        if hh is not None and hasattr(hh, 'setVisible'):
            hh.setVisible(False)
        if hasattr(self.timeline_table, 'setShowGrid'): self.timeline_table.setShowGrid(False)
        if hasattr(self.timeline_table, 'setColumnWidth'): self.timeline_table.setColumnWidth(0,48)
        if hasattr(self.timeline_table, 'setColumnWidth'): self.timeline_table.setColumnWidth(1,420)
        if hasattr(self.timeline_table, 'setColumnWidth'): self.timeline_table.setColumnWidth(2,90)
        cl.addWidget(self.timeline_table)
        ly.addWidget(card)
        self.timeline_date.addItem(today_key());self.refresh_timeline()
        return scroll

    def refresh_timeline(self,*_signal_args):
        usage=load_usage()
        selected=self.timeline_date.currentText() or today_key()
        dates=sorted(usage.get('days',{}).keys(),reverse=True)
        if today_key() not in dates: dates.insert(0,today_key())
        if [self.timeline_date.itemText(i) for i in range(self.timeline_date.count())]!=dates:
            self.timeline_date.blockSignals(True)
            self.timeline_date.clear();self.timeline_date.addItems(dates)
            if selected in dates:self.timeline_date.setCurrentText(selected)
            self.timeline_date.blockSignals(False)
        selected=self.timeline_date.currentText()
        entries=usage.get('days',{}).get(selected,{}).get('timeline',[])
        archived=CONFIG_DIR/'timeline_archive'/f'{selected}.json'
        if not entries and archived.exists():
            try:entries=json.loads(archived.read_text(encoding='utf-8'))
            except (OSError, json.JSONDecodeError):entries=[]
        grouped=coalesce_history(entries, gap_seconds=300, min_seconds=20)
        shown=list(reversed(grouped[-250:]))
        self.timeline_table.setUpdatesEnabled(False)
        self.timeline_table.setRowCount(len(shown))
        total=sum(x['seconds'] for x in grouped)
        for r,item in enumerate(shown):
            try:
                st=dt.datetime.fromtimestamp(item['start']).strftime('%H:%M')
                et=dt.datetime.fromtimestamp(item['end']).strftime('%H:%M')
                time_range=f'{st} – {et}'
            except (TypeError, ValueError, OSError):
                time_range='—'
            mins = max(1, int(round(item['seconds']/60.0)))
            dur = f'{mins} min' if mins != 1 else '1 min'
            title = self._brand_title(item.get('site') or item.get('app') or '')
            subtitle = f"{item['kind']}  ·  {time_range}"
            vals=[self._timeline_icon(item.get('app',''), item.get('site','')), f"{title}\n{subtitle}", dur]
            for j,value in enumerate(vals):
                cell=QTableWidgetItem(str(value))
                if j==0:
                    cell.setTextAlignment(Qt.AlignCenter)
                if j == 0 and hasattr(cell, 'setData'):
                    cell.setData(Qt.UserRole, item.get('site') or item.get('app') or '')
                self.timeline_table.setItem(r,j,cell)
            if hasattr(self.timeline_table, 'setRowHeight'): self.timeline_table.setRowHeight(r, 92)
        self.timeline_table.setUpdatesEnabled(True)
        total_min = max(1, int(round(total/60.0))) if total else 0
        self.timeline_summary.setText(f'{len(grouped)} sessions · {total_min} min tracked on {selected}. Gaps up to five minutes can join nearby visits, but do not count as usage.')

    def build_budgets_page(self):
        scroll,page,ly=self.scroll_page()
        title=QLabel('Shared time budgets');title.setObjectName('NocturnePageTitle');ly.addWidget(title)
        note=QLabel('One daily pool shared by several apps and sites. Example: youtube, reddit, steam.exe → 90 minutes combined. '
                    'Website time is not counted twice with your browser.')
        note.setObjectName('StudioMuted');note.setWordWrap(True);ly.addWidget(note)
        self.budget_table=QTableWidget(0,4)
        self.budget_table.setHorizontalHeaderLabels(['Enabled','Budget name','Members (comma-separated)','Minutes/day'])
        self.budget_table.setColumnWidth(1,170)
        self.budget_table.setColumnWidth(2,340)
        ly.addWidget(self.budget_table)
        row=QHBoxLayout()
        for label,fn in [('Add budget',self.add_budget),('Delete selected',self.remove_budget),('Save budgets',self.save_budgets)]:
            btn=QPushButton(label);btn.clicked.connect(fn);row.addWidget(btn)
        ly.addLayout(row)
        self.budget_usage_label=QLabel('');ly.addWidget(self.budget_usage_label)
        self.refresh_budgets()
        return scroll

    def add_budget(self):
        r=self.budget_table.rowCount();self.budget_table.insertRow(r)
        enabled=SwitchControl();enabled.setChecked(True);self.budget_table.setCellWidget(r,0,enabled)
        for c,val in enumerate(['Social & games','youtube, reddit, steam.exe','90'],1):
            self.budget_table.setItem(r,c,QTableWidgetItem(val))

    def remove_budget(self):
        for row in sorted({item.row() for item in self.budget_table.selectedIndexes()},reverse=True):
            self.budget_table.removeRow(row)

    def save_budgets(self):
        if self.locked_settings():
            QMessageBox.warning(self,'Locked','Shared budgets are locked.');return
        budgets={}
        for r in range(self.budget_table.rowCount()):
            def value(c):
                item=self.budget_table.item(r,c)
                return item.text().strip() if item else ''
            name=value(1);members=[v.strip().lower() for v in value(2).split(',') if v.strip()]
            try:limit=float(value(3))
            except ValueError:limit=0
            if not name or not members or not 0<limit<=1440:
                QMessageBox.warning(self,'Invalid budget',f'Row {r+1}: use a name, members and 1–1440 minutes.');return
            if name in budgets:
                QMessageBox.warning(self,'Duplicate','Budget names must be unique.');return
            cb=self.budget_table.cellWidget(r,0)
            budgets[name]={'enabled':cb.isChecked() if cb else True,'members':members,'limit_minutes':limit}
        self.cfg['budgets']=budgets
        if self.save_cfg(): self.refresh_budgets()

    def refresh_budgets(self):
        self.budget_table.setRowCount(0)
        self.cfg=load_config();day=ensure_today(load_usage())
        lines=[]
        for name,rule in self.cfg.get('budgets',{}).items():
            r=self.budget_table.rowCount();self.budget_table.insertRow(r)
            chk=SwitchControl();chk.setChecked(rule.get('enabled',True));self.budget_table.setCellWidget(r,0,chk)
            members=rule.get('members',[])
            for c,val in enumerate([name,', '.join(members),str(rule.get('limit_minutes',0))],1):
                self.budget_table.setItem(r,c,QTableWidgetItem(val))
            spent=budget_usage_seconds(day,members)/60
            lines.append(f'{name}: {spent:.1f}/{rule.get("limit_minutes",0)} min used')
        self.budget_usage_label.setText('  |  '.join(lines) or 'No shared budgets yet.')

    def add_recovery_and_browser_settings(self,settings_scroll):
        layout=settings_scroll.widget().layout()
        bridge=QGroupBox('Browser companion · exact URL detection');bl=QVBoxLayout(bridge)
        note=QLabel('Optional, but needed for reliable website blocking. In Chrome or Edge, open the extensions page, turn on Developer mode, choose Load unpacked and select the browser_extension folder. Then paste the pairing token into the extension options.')
        note.setWordWrap(True);bl.addWidget(note)
        row=QHBoxLayout()
        token_btn=QPushButton('Copy pairing token');token_btn.clicked.connect(self.copy_bridge_token)
        folder_btn=QPushButton('Open extension folder');folder_btn.clicked.connect(self.open_extension_folder)
        row.addWidget(token_btn);row.addWidget(folder_btn);bl.addLayout(row)
        self.bridge_status=QLabel(f"Connects only to this computer (127.0.0.1:{int(self.cfg.get('browser_bridge', {}).get('port', 43847))})");bl.addWidget(self.bridge_status)
        layout.addWidget(bridge)
        recovery=QGroupBox('Recovery & backups');rl=QVBoxLayout(recovery)
        description=QLabel('Back up or restore both rules and usage. Safe mode suspends blocking and breaks for one hour if the app is trapping you.')
        description.setWordWrap(True);rl.addWidget(description)
        row2=QHBoxLayout()
        for label,fn in [('Back up now',self.backup_gui),('Restore newest backup',self.restore_backup_gui),('Emergency safe mode (1h)',self.safe_mode_gui)]:
            b=QPushButton(label);b.clicked.connect(fn);row2.addWidget(b)
        rl.addLayout(row2)
        layout.addWidget(recovery)

    def copy_bridge_token(self):
        QApplication.clipboard().setText(load_config()['browser_bridge']['token'])
        self.bridge_status.setText('Token copied. Paste it into the extension Options page.')

    def open_extension_folder(self):
        folder=APP_DIR / 'browser_extension'
        if IS_WINDOWS:os.startfile(str(folder))
        else:QMessageBox.information(self,'Extension folder',str(folder))

    def backup_gui(self):
        try:
            loc=make_backup(CONFIG_PATH, USAGE_PATH, CONFIG_DIR/'backups')
            QMessageBox.information(self,'Backup created',str(loc))
        except Exception as exc:QMessageBox.warning(self,'Backup failed',str(exc))

    def restore_backup_gui(self):
        base=CONFIG_DIR/'backups'
        folders=sorted([p for p in base.iterdir() if p.is_dir()],reverse=True) if base.exists() else []
        if not folders:QMessageBox.information(self,'Restore','No backups yet.');return
        answer=QMessageBox.question(self,'Restore backup?',f'Restore from {folders[0].name}? Current settings and usage will be overwritten.')
        if answer!=QMessageBox.Yes:return
        try:
            make_backup(CONFIG_PATH,USAGE_PATH,base)
            restore_backup(folders[0],CONFIG_PATH,USAGE_PATH,base)
            self.refresh_all()
            if self.monitor:self.monitor.reload()
            QMessageBox.information(self,'Restored','Backup restored successfully.')
        except Exception as exc:QMessageBox.warning(self,'Restore failed',str(exc))

    def safe_mode_gui(self):
        if QMessageBox.question(self,'Emergency safe mode','Suspend rule enforcement and timed breaks for one hour?') != QMessageBox.Yes:
            return
        enable_safe_mode(60)
        if self.monitor:self.monitor.reload()
        QMessageBox.information(self,'Safe mode','Blocking and breaks are suspended for one hour.')

    def setup_tray(self):
        self.tray=None
        if QSystemTrayIcon is None or not QSystemTrayIcon.isSystemTrayAvailable():return
        pix=QPixmap(32,32);pix.fill(QColor('#07111f'))
        painter=QPainter(pix);painter.setPen(QPen(QColor('#39EF94'),3));painter.drawRect(6,6,19,19)
        painter.drawText(12,22,'F');painter.end()
        studio_icon=ASSETS_DIR / 'studio_icon.png'
        self.tray=QSystemTrayIcon(QIcon(str(studio_icon)) if studio_icon.exists() else QIcon(pix),self)
        QApplication.instance().setQuitOnLastWindowClosed(False)
        menu=QMenu(self)
        show=QAction('Open FocusFence',self);show.triggered.connect(self.open_from_tray);menu.addAction(show)
        timer=QAction('Show / hide floating timer',self);timer.triggered.connect(self.toggle_mini_timer);menu.addAction(timer)
        start=QAction('Start focus session',self);start.triggered.connect(self.start_session_gui);menu.addAction(start)
        report=QAction('Open Timeline',self);report.triggered.connect(lambda: self.open_page_named('Timeline'));menu.addAction(report)
        menu.addSeparator()
        exit_action=QAction('Quit FocusFence',self);exit_action.triggered.connect(self.quit_from_tray);menu.addAction(exit_action)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(lambda reason:self.open_from_tray() if reason==QSystemTrayIcon.DoubleClick else None)
        self.tray.show()

    def open_from_tray(self):
        self.showNormal();self.raise_();self.activateWindow()

    def open_page_named(self,name):
        self.open_from_tray()
        b=self.nav_buttons.get(name)
        if b:b.click()

    def quit_from_tray(self):
        self._quit_explicitly=True
        stop_background(silent=True)
        if self.tray:self.tray.hide()
        self.stop_monitor()
        QApplication.instance().quit()

    def closeEvent(self,event):
        if getattr(self,'tray',None) is not None and not getattr(self,'_quit_explicitly',False):
            self.hide();event.ignore()
            return
        super().closeEvent(event)

    def select_page(self, index):
        self.stack.setCurrentIndex(index)
        for i,b in enumerate(self.nav_buttons.values()): b.setChecked(i==index)
        names=list(self.nav_buttons)
        if index < len(names):
            if names[index]=='Timeline':self.refresh_timeline()
            if names[index]=='Budgets':self.refresh_budgets()

    def build_theme_page(self):
        scroll,page,ly=self.scroll_page()
        heading=QLabel('THEME CUSTOMIZER')
        heading.setFont(QFont('Consolas',23,QFont.Bold));ly.addWidget(heading)
        ly.addWidget(QLabel('Choose a flat color. The desktop artwork and app background are separate options.'))
        preset=QGroupBox('Solid-color presets');pl=QHBoxLayout(preset)
        self.theme_swatches={}
        for key,(name,color) in THEME_PRESETS.items():
            col=QVBoxLayout()
            b=QPushButton('');b.setMinimumSize(64,64);b.setMaximumWidth(80)
            b.setCheckable(True)
            b.setToolTip(name)
            # Solid swatch only; deliberately no gradients, glows, or shadows.
            b.setStyleSheet(f'QPushButton {{background-color:{color};border:2px solid #778ba1;border-radius:0;}} QPushButton:checked {{border:4px solid white;}}')
            b.clicked.connect(lambda checked=False,k=key:self.select_preset(k))
            col.addWidget(b)
            lab=QLabel(name);lab.setAlignment(Qt.AlignCenter);col.addWidget(lab)
            pl.addLayout(col);self.theme_swatches[key]=b
        ly.addWidget(preset)
        custom=QGroupBox('Custom colors');gl=QGridLayout(custom)
        self.theme_inputs={}
        for i,(k,label) in enumerate([('accent','Accent / borders'),('background','Background'),('panel','Glass boxes'),('text','Text')]):
            box=QLineEdit(); box.setMaxLength(7)
            pick=QPushButton('Pick color')
            pick.clicked.connect(lambda checked=False,key=k:self.pick_theme_color(key))
            self.theme_inputs[k]=box
            gl.addWidget(QLabel(label),i,0);gl.addWidget(box,i,1);gl.addWidget(pick,i,2)
        self.theme_opacity=QSpinBox();self.theme_opacity.setRange(35,100);self.theme_opacity.setSuffix('% opacity')
        gl.addWidget(QLabel('Glass opacity'),4,0);gl.addWidget(self.theme_opacity,4,1)
        save=QPushButton('Apply and save colors');save.clicked.connect(self.save_theme)
        gl.addWidget(save,5,1,1,2)
        restore=QPushButton('↺  Restore default colors')
        restore.setToolTip('Resets only the color palette and glass opacity. Rules, wallpaper and timers are kept.')
        restore.clicked.connect(self.restore_default_colors)
        gl.addWidget(restore,6,1,1,2)
        ly.addWidget(custom)
        bg=QGroupBox('Pixel-art background');bl=QVBoxLayout(bg)
        self.theme_app_pixel=SwitchControl('Show pixel night wallpaper inside FocusFence')
        self.theme_wallpaper=SwitchControl('Use pixel night wallpaper on my Windows desktop')
        self.theme_wallpaper.setToolTip('Optional: changes your Windows desktop wallpaper behind all application windows. Can restore previous wallpaper.')
        bl.addWidget(self.theme_app_pixel);bl.addWidget(self.theme_wallpaper)
        set_bg=QPushButton('Apply background settings');set_bg.clicked.connect(self.save_background_choices)
        bl.addWidget(set_bg)
        note=QLabel('Desktop wallpaper changes only when you click Apply. Turning it off restores the previously saved wallpaper if it is still ours.')
        note.setWordWrap(True);bl.addWidget(note)
        ly.addWidget(bg)
        detail=QGroupBox('Pixel UI controls');d=QGridLayout(detail)
        a=self.cfg.get('appearance',{})
        self.pixel_font_choice=QComboBox();self.pixel_font_choice.addItems(['pixel','system'])
        self.pixel_font_choice.setCurrentText(a.get('font_style','pixel'))
        self.pixel_compact=SwitchControl('Compact spacing');self.pixel_compact.setChecked(bool(a.get('compact_mode',False)))
        self.pixel_borders=QSpinBox();self.pixel_borders.setRange(1,5);self.pixel_borders.setValue(int(a.get('border_width',2)))
        self.pixel_widget_scale=QSpinBox();self.pixel_widget_scale.setRange(70,150)
        self.pixel_widget_scale.setSuffix('% size')
        self.pixel_widget_scale.setValue(int(a.get('widget_scale_percent',100)))
        d.addWidget(QLabel('Font'),0,0);d.addWidget(self.pixel_font_choice,0,1)
        d.addWidget(QLabel('Border pixels'),1,0);d.addWidget(self.pixel_borders,1,1)
        d.addWidget(self.pixel_compact,2,0,1,2)
        d.addWidget(QLabel('Floating timer size'),3,0);d.addWidget(self.pixel_widget_scale,3,1)
        self.pixel_cat_animation=SwitchControl('Animate the window cat')
        self.pixel_cat_animation.setChecked(bool(a.get('cat_animation_enabled', True)))
        d.addWidget(self.pixel_cat_animation,4,0,1,2)
        apply=QPushButton('Save pixel preferences');apply.clicked.connect(self.save_pixel_options)
        d.addWidget(apply,5,0,1,2);ly.addWidget(detail)
        self.theme_status=QLabel('');ly.addWidget(self.theme_status)
        ly.addStretch(1)
        self.fill_theme_controls()
        return scroll

    def save_pixel_options(self):
        if self.locked_settings():return
        options=self.cfg.setdefault('appearance',{})
        options['font_style']=self.pixel_font_choice.currentText()
        options['border_width']=self.pixel_borders.value()
        options['compact_mode']=self.pixel_compact.isChecked()
        options['animations']=False  # zero animation: avoids compositor stutter
        options['widget_scale_percent']=self.pixel_widget_scale.value()
        options['cat_animation_enabled']=self.pixel_cat_animation.isChecked()
        save_config(self.cfg)
        self.apply_theme()
        if self.monitor and self.monitor.mini_timer:
            self.monitor.mini_timer.apply_theme(self.cfg)
        self.theme_status.setText('Display preferences saved.')

    def fill_theme_controls(self):
        th=self.cfg.get('theme',{})
        for key,edit in self.theme_inputs.items(): edit.setText(str(th.get(key,DEFAULT_CONFIG['theme'][key])))
        self.theme_opacity.setValue(int(th.get('glass_alpha',86)))
        self.theme_app_pixel.setChecked(bool(th.get('app_pixel_background',True)))
        self.theme_wallpaper.setChecked(bool(th.get('wallpaper_enabled',False)))
        for k,b in self.theme_swatches.items(): b.setChecked(k==th.get('preset'))

    def restore_default_colors(self):
        """Restore only palette keys, without touching wallpaper or rules."""
        if self.locked_settings():
            QMessageBox.warning(self, 'Locked', 'Appearance settings are locked while protection is active.')
            return
        th=self.cfg.setdefault('theme',{})
        defaults=DEFAULT_CONFIG['theme']
        for key in ('preset','accent','accent2','background','panel','text','muted','glass_alpha'):
            th[key]=copy.deepcopy(defaults[key])
        save_config(self.cfg)
        self.apply_theme()
        self.fill_theme_controls()
        self.theme_status.setText('Default colors restored. Wallpaper, rules and timers are unchanged.')

    def pick_theme_color(self,key):
        current=QColor(self.theme_inputs[key].text())
        selected=QColorDialog.getColor(current,self, f'Choose {key} color')
        if selected.isValid(): self.theme_inputs[key].setText(selected.name().upper())

    def select_preset(self, key):
        if self.locked_settings():
            QMessageBox.warning(self,'Locked','Appearance settings are locked while protection is active.')
            return
        color=THEME_PRESETS[key][1]
        self.theme_inputs['accent'].setText(color)
        self.cfg.setdefault('theme',{})['preset']=key
        self.save_theme()

    def save_theme(self):
        if self.locked_settings():
            QMessageBox.warning(self,'Locked','Appearance settings are locked while protection is active.')
            return
        values={k:edit.text().strip() for k,edit in self.theme_inputs.items()}
        bad=[k for k,v in values.items() if not valid_hex(v)]
        if bad:
            QMessageBox.warning(self,'Invalid color',f'Use #RRGGBB for: {", ".join(bad)}')
            return
        th=self.cfg.setdefault('theme',{})
        th.update(values);th['glass_alpha']=self.theme_opacity.value()
        th['preset']=next((key for key,(_,c) in THEME_PRESETS.items() if c.lower()==values['accent'].lower()),'custom')
        save_config(self.cfg)
        self.apply_theme()
        self.fill_theme_controls()
        self.theme_status.setText('Theme applied and saved.')

    def save_background_choices(self):
        if self.locked_settings():
            QMessageBox.warning(self,'Locked','Background settings are locked while protection is active.')
            return
        th=self.cfg.setdefault('theme',{})
        th['app_pixel_background']=self.theme_app_pixel.isChecked()
        new_wall=self.theme_wallpaper.isChecked()
        was_wall=bool(th.get('wallpaper_enabled',False))
        if new_wall != was_wall:
            if not IS_WINDOWS:
                QMessageBox.warning(self,'Windows required','Desktop wallpaper control only works on Windows.')
                self.theme_wallpaper.setChecked(was_wall)
            elif new_wall:
                prev=get_desktop_wallpaper()
                dest=CONFIG_DIR/'focusfence_pixel_wallpaper.png'
                CONFIG_DIR.mkdir(parents=True,exist_ok=True)
                shutil.copy2(PIXEL_ASSET,dest)
                if set_desktop_wallpaper(str(dest)):
                    th['wallpaper_original']=prev
                    th['wallpaper_enabled']=True
                else:
                    QMessageBox.warning(self,'Wallpaper error','Windows refused to set the desktop wallpaper.')
                    self.theme_wallpaper.setChecked(False)
            else:
                own=str(CONFIG_DIR/'focusfence_pixel_wallpaper.png')
                original=th.get('wallpaper_original','')
                # Avoid clobbering a wallpaper changed elsewhere after FocusFence.
                if original and Path(original).exists() and Path(get_desktop_wallpaper())==Path(own):
                    if not set_desktop_wallpaper(original):
                        QMessageBox.warning(self,'Restore failed','Could not restore the previous wallpaper.')
                        self.theme_wallpaper.setChecked(True)
                        return
                th['wallpaper_enabled']=False
        save_config(self.cfg)
        self.apply_theme()
        self.theme_status.setText('Background preferences saved.')

    def _set_app_stylesheet(self, css):
        """Apply one stylesheet app-wide (popups created later inherit it too)."""
        global WINDOWS_QSS
        WINDOWS_QSS=css
        app=QApplication.instance()
        if app: app.setStyleSheet(css)
        self.setStyleSheet(css)

    def apply_theme(self):
        th=self.cfg.get('theme',{})
        palette = dict(th)
        palette.update(self.cfg.get('appearance',{}))
        self._set_app_stylesheet(theme_qss(palette))
        for page in self.findChildren(PixelCanvas):
            page.set_pixel_background(bool(th.get('app_pixel_background',True)))
        if getattr(self,'monitor',None):
            self.monitor.cfg=self.cfg
            # Future overlays are created with the latest global theme QSS.
            if self.monitor.mini_timer is not None:
                self.monitor.mini_timer.refresh(next_break_countdown(self.cfg,self.monitor.usage)[0])
        if hasattr(self,'usage_graph'):
            self.usage_graph.accent=str(th.get('accent','#39EF94'))
            self.usage_graph.update()

    def refresh_clock(self):
        hour=dt.datetime.now().hour
        greeting='GOOD MORNING!' if hour<12 else 'GOOD AFTERNOON!' if hour<18 else 'GOOD EVENING!'
        self.greeting.setText(greeting)
        self.clock_label.setText(dt.datetime.now().strftime('%a, %d %b %Y\n%H:%M'))

    def update_dashboard(self, data: Dict[str, Any]):
        # Keep 1s countdown labels cheap. Refresh the chart/usage rows only
        # once every 8s to avoid rebuilding Qt elements on every monitor tick.
        self.usage = self.monitor.usage if self.monitor is not None else load_usage()
        day=ensure_today(self.usage)
        self.total_label.setText(fmt_seconds(data.get('total_seconds',day.get('total_seconds',0))))
        current_cfg = self.monitor.cfg if self.monitor is not None else self.cfg
        next_text,_=next_break_countdown(current_cfg,self.usage,in_break=bool(self.monitor and self.monitor.break_block))
        self.break_next_label.setText(next_text.replace('Next break in ','').replace('Next ','').strip())
        if getattr(self,'tray',None): self.tray.setToolTip(f'FocusFence · {next_text}')
        sess=self.usage.get('session_timer',{})
        if sess.get('active'):
            self.session_status_label.setText(fmt_seconds(sess.get('remaining_active_seconds',0)))
        elif sess.get('waiting_for_break'):
            self.session_status_label.setText('Break now')
        else:
            self.session_status_label.setText('Not running')
        ts=time.monotonic()
        if ts-self._last_usage_view>=8:
            self._last_usage_view=ts
            self.usage_graph.refresh(day,str(self.cfg.get('theme',{}).get('accent','#39EF94')))
            # Websites count as a subset of browser app time, not additional
            # total time; show them separately with honest labeling.
            apps=sorted(day.get('apps',{}).items(),key=lambda x:-x[1])[:4]
            sites=sorted(day.get('websites',{}).items(),key=lambda x:-x[1])[:2]
            rows=[f'APP   {key:<24}  {fmt_seconds(v)}' for key,v in apps]
            rows.extend(f'SITE  {key:<24}  {fmt_seconds(v)}' for key,v in sites)
            for lab,txt in zip(self.used_labels,rows+['—']*6):lab.setText(txt)


# ------------------------- Studio visual layer -------------------------
# No additional runtime packages; this is still the same Qt monitoring engine.
if QT_AVAILABLE:
    from PySide6.QtWidgets import QProgressBar

STUDIO_SCENE = ASSETS_DIR / 'studio_city.png'
STUDIO_SIDEBAR = ASSETS_DIR / 'studio_sidebar.png'
STUDIO_COZY = ASSETS_DIR / 'studio_cozy.png'


def studio_stylesheet(theme: dict, appearance: dict) -> str:
    """Readable, unified theme; paints are flat (no QGraphicsDropShadowEffect)."""
    def clr(key, fallback):
        candidate = str(theme.get(key, fallback))
        return candidate if valid_hex(candidate) else fallback
    accent = clr('accent', '#AD86FF')
    bg = clr('background', '#07111F')
    panel = clr('panel', '#0D1B2F')
    ink = clr('text', '#ECFFF7')
    muted = clr('muted', '#9FB7C7')
    rgb = hex_rgb(panel)
    opacity = max(35, min(100, int(theme.get('glass_alpha', 86))))
    surface = f'rgba({rgb[0]},{rgb[1]},{rgb[2]},{round(opacity*2.55)})'
    border = int(max(1, min(5, appearance.get('border_width', 2))))
    compact = bool(appearance.get('compact_mode', False))
    padding = '8px 13px' if compact else '11px 16px'
    font = '"Segoe UI Variable", "Segoe UI", sans-serif'
    display_font = 'Consolas,monospace' if appearance.get('font_style','pixel') == 'pixel' else '"Bahnschrift", "Segoe UI"'
    return f'''
    QWidget {{ color: {ink}; font-family: {font}; font-size:10pt; }}
    QMainWindow, QWidget#StudioShell {{ background-color: {bg}; }}
    QFrame#SideBar {{ background-color: #0B1327; border-right:1px solid #263454; }}
    QLabel {{ background:transparent; border:0; }}
    QLabel#StudioEyebrow {{ color:{muted}; font:600 9pt "Segoe UI"; letter-spacing:1px; }}
    QLabel#StudioValue {{ color:{ink}; font:700 25pt "Bahnschrift", "Segoe UI"; }}
    QLabel#StudioHeroTitle {{ color:#FEF9FF; font:700 29pt {display_font}; }}
    QLabel#StudioLogo {{ color:{ink}; font:700 17pt "Bahnschrift", "Segoe UI"; }}
    QLabel#StudioLogoMark {{ color:{accent}; font:700 18pt Consolas; }}
    QLabel#StudioMuted {{ color:{muted}; }}
    QLabel#StudioSectionTitle {{ font:700 14pt "Bahnschrift", "Segoe UI"; }}
    QWidget#PixelCanvas, QScrollArea, QScrollArea > QWidget, QScrollArea > QWidget > QWidget {{ border:0; background:transparent; }}
    QFrame[card="true"],QFrame[studioCard="true"],QGroupBox {{ background-color:{surface}; border:1px solid #344467; border-radius:13px; padding:12px; }}
    QGroupBox {{ margin-top:14px; padding-top:20px; font-weight:600; }}
    QGroupBox::title {{ subcontrol-origin:margin; left:18px; top:0px; padding:0 6px; color:{accent}; }}
    QFrame#StudioHero {{ background:transparent; border:1px solid #344467; border-radius:14px; }}
    QFrame#StudioUsageRow {{ background-color:transparent; border:0; border-bottom:1px solid #263453; border-radius:0px; }}
    QFrame#StudioIllustration {{ background:transparent; border:0; }}
    QPushButton {{ background-color:#1A2441; border:1px solid #46567F; border-radius:9px; padding:{padding}; font-weight:600; text-align:center; }}
    QPushButton:hover {{ color:{ink}; border:1px solid {accent}; background-color:#29345C; }}
    QPushButton:pressed {{ background-color:{accent}; color:#081322; }}
    QPushButton:disabled {{ color:#7C8299; border:1px solid #384055; }}
    QPushButton[nav="true"] {{ color:#BFC5E0; background:transparent; text-align:left; border:1px solid transparent; border-radius:10px; font:600 11pt "Segoe UI"; padding:12px 13px; }}
    QPushButton[nav="true"]:hover {{ background-color:#1D2244; border:1px solid #343C62; }}
    QPushButton[nav="true"]:checked {{ background-color:#272653; color:{accent}; border:1px solid #5E4C99; }}
    QPushButton[primary="true"] {{ background-color:{accent}; color:#091224; border:0; }}
    QPushButton[primary="true"]:hover {{ background-color:{accent}; color:#091224; border:1px solid #FAF9FF; }}
    QPushButton[preset="true"] {{ padding:0px; border:2px solid #596581; border-radius:8px; }}
    QPushButton[preset="true"]:checked {{ border:3px solid #FFF; }}
    QLineEdit,QTextEdit,QSpinBox,QComboBox {{ background-color:#0B1730; color:{ink}; border:1px solid #4B587B; border-radius:7px; padding:9px; selection-background-color:{accent}; selection-color:#081322; }}
    QLineEdit:focus,QTextEdit:focus,QSpinBox:focus,QComboBox:focus {{ border:2px solid {accent}; }}
    QComboBox::drop-down {{ border:none; width:24px; }}
    QCheckBox {{ spacing:11px; color:{ink}; }}
    QCheckBox::indicator {{ width:16px; height:16px; border:1px solid #7984A3; border-radius:4px; background:#101B34; }}
    QCheckBox::indicator:checked {{ background:{accent}; border-color:{accent}; }}
    QTabWidget::pane {{ background-color:transparent; border:none; }}
    QTabBar::tab {{ background:#151E38; border:1px solid #334363; padding:10px 17px; color:#AEB8D6; border-radius:7px; margin-right:4px; }}
    QTabBar::tab:selected {{ background:#272653; color:{accent}; border:1px solid {accent}; }}
    QTableWidget {{ color:{ink}; background-color:#101C33; alternate-background-color:#16243D; border:1px solid #30415C; border-radius:9px; gridline-color:#2C3C59; selection-background-color:#3A3766; }}
    QHeaderView::section {{ background-color:#1C2846; color:{muted}; font-weight:600; border:none; border-bottom:1px solid #485578; padding:10px; }}
    QProgressBar {{ border:0px; background-color:#253252; border-radius:5px; height:9px; text-align:center; }}
    QProgressBar::chunk {{ background-color:{accent}; border-radius:5px; }}
    QScrollBar:vertical {{ background:transparent; width:10px; margin:2px; }}
    QScrollBar::handle:vertical {{ background:#435174; border-radius:5px; min-height:28px; }}
    QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {{ height:0; }}
    QMessageBox {{ background-color:#10182D; }}
    QWidget#MiniBreakTimer {{ background-color:#121932; border:2px solid {accent}; border-radius:8px; }}
    '''


class StudioHero(QFrame):
    """An illustrated, cached hero. Text remains native, selectable Qt widgets."""
    def __init__(self, accent='#AD86FF', parent=None):
        super().__init__(parent)
        self.setObjectName('StudioHero')
        self.art = QPixmap(str(STUDIO_SCENE))
        self.accent = accent
        self.setMinimumHeight(171)
        self.setMaximumHeight(197)
        ly = QVBoxLayout(self)
        ly.setContentsMargins(26,22,25,20)
        ly.setSpacing(5)
        self.eyebrow = QLabel('✦  YOUR LITTLE CORNER OF FOCUS')
        self.eyebrow.setObjectName('StudioEyebrow')
        self.title = QLabel('Good evening  ✦')
        self.title.setObjectName('StudioHeroTitle')
        self.subtitle = QLabel('Make room for what matters today.')
        self.subtitle.setObjectName('StudioMuted')
        self.date = QLabel('')
        self.date.setObjectName('StudioMuted')
        ly.addWidget(self.eyebrow)
        ly.addSpacing(3)
        ly.addWidget(self.title)
        ly.addWidget(self.subtitle)
        ly.addStretch(1)
        ly.addWidget(self.date)

    def paintEvent(self, event):
        p=QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform, False)
        p.fillRect(self.rect(), QColor('#121B38'))
        if not self.art.isNull():
            right = self.rect().adjusted(int(self.width()*.38),0,0,0)
            p.drawPixmap(right,self.art,self.art.rect())
            p.fillRect(self.rect().adjusted(0,0,-int(self.width()*.36),0),QColor(11,16,36,215))
        pen=QPen(QColor(self.accent)); pen.setWidth(1)
        p.setPen(pen)
        p.drawRect(self.rect().adjusted(0,0,-1,-1))
        p.end()


class StudioGraph(PixelUsageGraph):
    """Real hourly data with a readable grid and active-hour indicator."""
    def __init__(self,parent=None):
        super().__init__(parent)
        self.setMinimumHeight(194)
        self.setMaximumHeight(224)

    def paintEvent(self,event):
        p=QPainter(self)
        p.setRenderHint(QPainter.Antialiasing,False)
        pad_left, pad_right, pad_top, pad_bottom = 44,12,15,25
        r=self.rect().adjusted(pad_left,pad_top,-pad_right,-pad_bottom)
        if r.width()<60 or r.height()<30:
            p.end();return
        peak=max(60.0,max(self.values))
        ymax=max(60, int(math.ceil(peak/900)*900))
        for fraction in (0,.25,.5,.75,1):
            y=int(r.bottom()-fraction*r.height())
            p.setPen(QPen(QColor('#34415D'),1))
            p.drawLine(r.left(),y,r.right(),y)
            p.setPen(QColor('#A2AFC9'))
            p.setFont(QFont('Segoe UI',8))
            p.drawText(0,y-8,39,18,Qt.AlignRight|Qt.AlignVCenter,f'{int(ymax*fraction/60)}m')
        slot=r.width()/24
        accent=QColor(self.accent)
        for h,v in enumerate(self.values):
            bh=int(max(2,(v/ymax)*r.height())) if v else 2
            width=max(4,int(slot*.58))
            x=int(r.left()+h*slot+(slot-width)/2)
            y=int(r.bottom()-bh)
            color=accent if v else QColor('#2B3B5D')
            p.fillRect(x,y,width,bh,color)
            if v:
                p.fillRect(x,y,width,min(4,bh),QColor('#FBFCFF'))
        p.setPen(QColor('#9DAACA'))
        p.setFont(QFont('Segoe UI',8))
        for h in (0,3,6,9,12,15,18,21):
            p.drawText(int(r.left()+h*slot-11),self.height()-4,f'{h:02d}')
        p.end()


class StudioSectionBanner(QFrame):
    """Small art banner shared by utility pages, not a graphic replacement for controls."""
    def __init__(self, title, subtitle, symbol='✦', parent=None):
        super().__init__(parent)
        self.setObjectName('StudioHero')
        self.setMinimumHeight(96)
        self.setMaximumHeight(112)
        self.art=QPixmap(str(STUDIO_COZY))
        layout=QVBoxLayout(self)
        layout.setContentsMargins(22,17,20,13)
        layout.setSpacing(5)
        h=QLabel(f'{symbol}   {title}')
        h.setObjectName('StudioSectionTitle')
        sub=QLabel(subtitle)
        sub.setObjectName('StudioMuted')
        sub.setWordWrap(True)
        layout.addWidget(h)
        layout.addWidget(sub)
        layout.addStretch()

    def paintEvent(self,event):
        painter=QPainter(self)
        painter.setRenderHint(QPainter.SmoothPixmapTransform,False)
        painter.fillRect(self.rect(),QColor('#151F3B'))
        if not self.art.isNull():
            rect=self.rect().adjusted(int(self.width()*.60),0,0,0)
            painter.drawPixmap(rect,self.art,self.art.rect())
            painter.fillRect(self.rect().adjusted(0,0,-int(self.width()*.39),0),QColor(13,21,43,195))
        painter.setPen(QPen(QColor('#3D4B73'),1))
        painter.drawRect(self.rect().adjusted(0,0,-1,-1))
        painter.end()


class StudioFocusFenceWindow(PixelFocusFenceWindow):
    """Premium visual shell; all actions are the original tested monitor methods."""
    SECTION_BANNER = StudioSectionBanner
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(QIcon(str(ASSETS_DIR / 'studio_icon.png')))
        self.resize(1350,895)
        self.setMinimumSize(1000,700)
        self.apply_theme()

    def scroll_page(self):
        area,page,ly = super().scroll_page()
        ly.setContentsMargins(30,28,30,36)
        ly.setSpacing(19)
        return area,page,ly

    def _panel(self,title,icon='✦'):
        frame=QFrame();frame.setProperty('studioCard',True)
        outer=QVBoxLayout(frame)
        outer.setContentsMargins(18,16,18,16);outer.setSpacing(11)
        name=QLabel(f'{icon}  {title}')
        name.setObjectName('StudioSectionTitle')
        outer.addWidget(name)
        return frame,outer

    def _metric(self, title, icon, start, subtitle):
        frame,content=self._panel(title,icon)
        value=QLabel(start);value.setObjectName('StudioValue')
        content.addWidget(value)
        note=QLabel(subtitle);note.setObjectName('StudioMuted');content.addWidget(note)
        content.addStretch()
        frame.setMinimumHeight(136)
        return frame,value

    def build_dashboard(self):
        scroll,page,lay=self.scroll_page()
        self.hero=StudioHero()
        self.greeting=self.hero.title
        self.clock_label=self.hero.date
        lay.addWidget(self.hero)
        stats=QHBoxLayout();stats.setSpacing(15)
        total,self.total_label=self._metric('TOTAL SCREEN TIME','▣','0m','Active screen time today')
        brk,self.break_next_label=self._metric('NEXT BREAK','◷','—','Pauses while you are idle')
        session,self.session_status_label=self._metric('FOCUS SESSION','✧','Not running','A little progress at a time')
        for card in (total,brk,session):stats.addWidget(card,1)
        lay.addLayout(stats)
        graph_card,graph_layout=self._panel('TODAY’S ACTIVITY','▥')
        tiny=QLabel('ACTIVITY BY HOUR')
        tiny.setObjectName('StudioEyebrow')
        graph_layout.addWidget(tiny)
        self.usage_graph=StudioGraph()
        graph_layout.addWidget(self.usage_graph)
        lay.addWidget(graph_card)
        used, ul=self._panel('MOST USED TODAY','◈')
        label=QLabel('Applications and visited sites  •  website use is included in browser time')
        label.setObjectName('StudioMuted');ul.addWidget(label)
        self.usage_rows=[]
        self.used_labels=[]
        for i in range(6):
            rr=QFrame();rr.setObjectName('StudioUsageRow')
            rv=QVBoxLayout(rr);rv.setContentsMargins(4,8,4,8);rv.setSpacing(7)
            head=QHBoxLayout()
            n=QLabel('—');n.setFont(QFont('Segoe UI',10,QFont.Bold))
            amount=QLabel('');amount.setObjectName('StudioMuted')
            head.addWidget(n,1);head.addWidget(amount)
            bar=QProgressBar();bar.setRange(0,100);bar.setTextVisible(False);bar.setFixedHeight(8)
            rv.addLayout(head);rv.addWidget(bar)
            ul.addWidget(rr)
            self.usage_rows.append((rr,n,amount,bar))
            self.used_labels.append(n)
        lay.addWidget(used)
        # This retains compatibility with the original widget-toggle command.
        self.mini_toggle_btn=QPushButton()
        lay.addStretch(1)
        self.tabs.addTab(scroll,'Dashboard')

    def _setup_navigation(self):
        originals={self.tabs.tabText(i):self.tabs.widget(i) for i in range(self.tabs.count())}
        self.tabs.clear()
        rules=QTabWidget();rules.addTab(originals['Apps'],'Applications');rules.addTab(originals['Websites'],'Websites')
        breaks=QTabWidget();breaks.addTab(originals['Breaks'],'Regular breaks');breaks.addTab(originals['Reminders'],'Long breaks + reminders')
        nav=[('Dashboard','⌂',originals['Dashboard']),('Timeline','▥',self.build_timeline_page()),
             ('Breaks','◷',breaks),('Rules','◇',rules),('Budgets','▤',self.build_budgets_page()),
             ('Schedules','▦',originals['Schedules']),('Session','◎',originals['Session']),
             ('Bypass','◈',originals['Bypass'])]
        shell=QWidget();shell.setObjectName('StudioShell')
        outer=QHBoxLayout(shell);outer.setContentsMargins(0,0,0,0);outer.setSpacing(0)
        sidebar=QFrame();sidebar.setObjectName('SideBar');sidebar.setFixedWidth(227)
        sl=QVBoxLayout(sidebar);sl.setContentsMargins(15,28,15,16);sl.setSpacing(7)
        brand=QHBoxLayout();brand.setSpacing(4)
        mark=QLabel('◈');mark.setObjectName('StudioLogoMark')
        logo=QLabel('FocusFence');logo.setObjectName('StudioLogo')
        brand.addWidget(mark);brand.addWidget(logo,1);sl.addLayout(brand)
        tag=QLabel(f'SMART BREAKS  ·  v{APP_VERSION}');tag.setObjectName('StudioEyebrow');sl.addWidget(tag)
        sl.addSpacing(27)
        self.stack=QStackedWidget();self.nav_buttons={}
        for name,symbol,w in nav:
            ix=self.stack.addWidget(w)
            b=QPushButton(f' {symbol}    {name}')
            b.setProperty('nav',True);b.setCheckable(True)
            b.clicked.connect(lambda checked=False,i=ix:self.select_page(i))
            b.setMinimumHeight(44)
            sl.addWidget(b);self.nav_buttons[name]=b
        sl.addStretch(1)
        self._build_sidebar_footer(sl)
        self.add_recovery_and_browser_settings(originals['Settings'])
        for name,symbol,w in [('Theme','✧',self.build_theme_page()),('Settings','⚙',originals['Settings'])]:
            ix=self.stack.addWidget(w)
            b=QPushButton(f' {symbol}    {name}')
            b.setProperty('nav',True);b.setCheckable(True)
            b.clicked.connect(lambda checked=False,i=ix:self.select_page(i))
            sl.addWidget(b);self.nav_buttons[name]=b
        outer.addWidget(sidebar);outer.addWidget(self.stack,1)
        self.setCentralWidget(shell)
        self.select_page(0)
        # Decorative headlines throughout legacy feature pages without moving controls.
        descriptions={
            'Apps':('YOUR APPLICATION RULES','Give your attention a little breathing room.','◇'),
            'Websites':('WEBSITE RULES','Only block the site, not the homework tab.','◉'),
            'Breaks':('REST AND RESET','Design breaks that actually fit your rhythm.','◷'),
            'Reminders':('SMART REMINDERS','Little nudges at the right moments.','✦'),
            'Schedules':('PLANNED DOWNTIME','You planned this in advance. Trust that decision.','▦'),
            'Session':('FOCUS SESSIONS','Settle in. Make something good.','◎'),
            'Bypass':('INTENTIONAL OVERRIDES','Pause before you choose a distraction.','◈'),
            'Settings':('PREFERENCES','Keep the engine working your way.','⚙')}
        for key,(title,sub,symbol) in descriptions.items():
            w=originals.get(key)
            if not isinstance(w,QScrollArea):continue
            box=w.widget(); ly=box.layout() if box else None
            if ly:
                ly.insertWidget(0,self.SECTION_BANNER(title,sub,symbol))

    def _build_sidebar_footer(self, sl):
        """Artwork under the navigation; later design layers replace it."""
        city=QLabel()
        city.setObjectName('StudioIllustration')
        pix=QPixmap(str(STUDIO_SIDEBAR))
        if not pix.isNull(): city.setPixmap(pix.scaled(193,209,Qt.KeepAspectRatioByExpanding,Qt.FastTransformation))
        city.setFixedHeight(210);city.setAlignment(Qt.AlignCenter)
        sl.addWidget(city)
        quote=QLabel('"A more focused tomorrow\n starts with today."')
        quote.setObjectName('StudioMuted');quote.setWordWrap(True);sl.addWidget(quote)
        sl.addSpacing(15)

    def refresh_clock(self):
        now=dt.datetime.now()
        greeting='Good morning' if now.hour<12 else 'Good afternoon' if now.hour<18 else 'Good evening'
        self.greeting.setText(greeting + '  ✦')
        self.clock_label.setText(now.strftime('%A, %B %d   ·   %I:%M %p'))

    def apply_theme(self):
        # Use the inherited save/load behavior; apply one stylesheet at the end.
        super().apply_theme()
        th=self.cfg.get('theme',{})
        self._set_app_stylesheet(studio_stylesheet(th,self.cfg.get('appearance',{})))
        if hasattr(self,'hero'):
            self.hero.accent=str(th.get('accent','#AD86FF'));self.hero.update()
        if getattr(self,'monitor',None) and self.monitor.mini_timer:
            self.monitor.mini_timer.apply_theme(self.cfg)

    def update_dashboard(self,data):
        # One cheap label update per monitor tick; graphs/rows only every 8s.
        self.usage=self.monitor.usage if self.monitor is not None else load_usage()
        day=ensure_today(self.usage)
        self.total_label.setText(fmt_seconds(data.get('total_seconds',day.get('total_seconds',0))))
        cfg=self.monitor.cfg if self.monitor else self.cfg
        countdown,_=next_break_countdown(cfg,self.usage,in_break=bool(self.monitor and self.monitor.break_block))
        self.break_next_label.setText(countdown.replace('Next break in ','').replace('Next ','').strip())
        if getattr(self,'tray',None):self.tray.setToolTip(f'FocusFence  ·  {countdown}')
        sess=self.usage.get('session_timer',{})
        self.session_status_label.setText(
            fmt_seconds(sess.get('remaining_active_seconds',0)) if sess.get('active')
            else 'Break now' if sess.get('waiting_for_break') else 'Not running')
        ts=time.monotonic()
        if ts-self._last_usage_view>=8:
            self._last_usage_view=ts
            self.usage_graph.refresh(day,str(self.cfg.get('theme',{}).get('accent','#AD86FF')))
            apps=sorted(day.get('apps',{}).items(),key=lambda x:-x[1])[:4]
            sites=sorted(day.get('websites',{}).items(),key=lambda x:-x[1])[:2]
            pairs=[('APP',key,v) for key,v in apps]+[('SITE',key,v) for key,v in sites]
            peak=max(1,max((v for _,_,v in pairs),default=1))
            for i,(row,name,amount,bar) in enumerate(self.usage_rows):
                if i<len(pairs):
                    typ,key,val=pairs[i]
                    name.setText(f'{"▣" if typ=="APP" else "◈"}   {key}')
                    amount.setText(f'{fmt_seconds(val)}  ·  {typ.lower()}')
                    bar.setValue(max(0,min(100,round(val/peak*100))))
                    row.show()
                else:
                    row.hide()


# ------------------------- Arcade visual layer (current look) -------------------------
# Composed native Qt widgets; all data, buttons and progress bars are live.
# A crop of the generated reference supplies atmosphere ONLY: no screenshot of
# pre-rendered UI or fake usage numbers are painted into interactive panels.
ARCADE_BANNER = ASSETS_DIR / 'arcade_banner.png'
ARCADE_BANNER_EMPTY = ASSETS_DIR / 'arcade_banner_empty.png'
ARCADE_CAT_SPRITE = ASSETS_DIR / 'cat_sprite.png'


def arcade_stylesheet(theme: dict, appearance: dict) -> str:
    """Pixel-game bevels + studio color tokens; entirely flat, no blur/shadows."""
    base = studio_stylesheet(theme, appearance)
    accent = theme.get('accent', '#AD86FF')
    if not valid_hex(str(accent)):
        accent = '#AD86FF'
    r, g, b = hex_rgb(accent)
    panel = theme.get('panel', '#0D1B2F')
    panel = panel if valid_hex(str(panel)) else '#0D1B2F'
    pr, pg, pb = hex_rgb(panel)
    alpha = int(max(45,min(100,int(theme.get('glass_alpha',86))))*2.55)
    muted = theme.get('muted','#AFBEDF')
    muted = muted if valid_hex(str(muted)) else '#AFBEDF'
    ink = theme.get('text','#FAF5FF')
    ink = ink if valid_hex(str(ink)) else '#FAF5FF'
    display = '"Cascadia Code", "Consolas"' if appearance.get('font_style','pixel')=='pixel' else '"Bahnschrift", "Segoe UI"'
    tint = f'rgba({r},{g},{b},38)'
    medium = f'rgba({r},{g},{b},80)'
    bright = f'rgba({r},{g},{b},150)'
    return base + f'''
    QLabel#ArcadeHeroTitle {{ font: 900 33pt {display}; color:#FFF8FD; }}
    QLabel#ArcadeHeroDate {{ font: 600 11pt {display}; color:#F3E4FF; }}
    QLabel#ArcadeKicker {{ color:{accent}; font:700 9pt {display}; letter-spacing:1px; }}
    QLabel#ArcadeSectionHeading {{ color:#FAF3FF; font:700 13pt {display}; }}
    QLabel#ArcadeBigNumber {{ color:{ink}; font:800 23pt {display}; }}
    QLabel#ArcadeSupport {{ color:{muted}; font:500 10pt "Segoe UI"; }}
    QLabel#ArcadeIcon {{ color:{accent}; font:800 18pt "Segoe UI Symbol", "Segoe UI"; }}
    QFrame#ArcadeHero {{ background-color: #10152F; border:2px solid #5960A4; border-radius:13px; }}
    QFrame#ArcadeCard {{ background-color:rgba({pr},{pg},{pb},{alpha}); border:1px solid #3A4775; border-bottom:3px solid #26365A; border-radius:12px; }}
    QFrame#ArcadeCard:hover {{ border-color:{bright}; }}
    QFrame#ArcadeInset {{ background-color:rgba({pr},{pg},{pb},{max(60,alpha-30)}); border:1px solid #344572; border-radius:10px; }}
    QFrame#ArcadeInset:hover {{ border-color:{medium}; }}
    QFrame#ArcadeDivider {{ background-color:#34416B; border:none; max-height:1px; }}
    QFrame#ArcadeUsageRow {{ background:transparent; border:0; }}
    QSpinBox {{min-height:26px;padding:10px 16px;border-radius:10px;}}
    QSpinBox:focus {{border:2px solid {accent};}}
    QPushButton:focus {{outline:none;border:2px solid {accent};}}
    QPushButton[arcade="true"] {{ background:{tint}; border:1px solid {accent}; border-bottom:3px solid {accent}; border-radius:9px; padding:11px 15px; font:700 10pt {display}; color:#F5EBFF; }}
    QPushButton[arcade="true"]:hover {{ background:{medium}; border-color:#F7E8FF; color:#FFFFFF; }}
    QPushButton[arcade="true"]:pressed {{ background:{accent}; border-bottom:1px solid {accent}; color:#0E1230; }}
    QPushButton[arcade="quiet"] {{ background:#182346; border:1px solid #445685; border-bottom:3px solid #27375F; color:#D0D9FA; border-radius:8px; padding:9px 12px; }}
    QPushButton[arcade="quiet"]:hover {{ background:#293C6A; border:1px solid {accent}; }}
    QPushButton[nav="true"] {{ background:transparent; color:#B6BFE2; border:1px solid transparent; font:700 10pt {display}; border-radius:8px; padding:11px 12px; }}
    QPushButton[nav="true"]:hover {{ background:#25315C; color:#FFFFFF; border-color:#546395; }}
    QPushButton[nav="true"]:checked {{ background:{tint}; color:#FEF9FF; border-left:4px solid {accent}; border-top:1px solid {accent}; border-right:1px solid {accent}; border-bottom:1px solid {accent}; }}
    QFrame#SideBar {{ background:#0B1128; border-right:1px solid #4C517F; }}
    QLabel#StudioLogo {{ font:900 18pt {display}; color:#F6EDFF; }}
    QFrame#StudioUsageRow {{ background:transparent; border:none; }}
    QProgressBar {{ height:10px; background-color:#202D55; border:1px solid #344674; border-radius:4px; }}
    QProgressBar::chunk {{ background:{accent}; border-radius:3px; }}
    QScrollBar::handle:vertical {{ background-color:#475586; }}
    QTableWidget#RuleCardsTable, QTableWidget#WebsiteRuleCards, QTableWidget#TimelineCardsTable {{ background-color:transparent; border:none; color:{ink}; selection-background-color:transparent; outline:none; }}
    QTableWidget#RuleCardsTable::item, QTableWidget#WebsiteRuleCards::item, QTableWidget#TimelineCardsTable::item {{ background-color:transparent; border:none; padding:0; margin:0; }}
    QLabel#ArcadeCategoryChip {{ color:#C1D3F4; font:700 8pt "Segoe UI"; background-color:#283757; border:1px solid #465D86; border-radius:7px; padding:3px 7px; }}
    QPushButton[arcade="true"]:disabled, QPushButton[arcade="quiet"]:disabled {{ background:#141B33; border:1px solid #2E3A5C; border-bottom:3px solid #222C48; color:#6F7894; }}
    QLineEdit:disabled, QTextEdit:disabled, QSpinBox:disabled, QComboBox:disabled {{ color:#6F7894; border-color:#2E3A5C; }}
    QComboBox QAbstractItemView {{ background-color:#0F1630; color:{ink}; border:1px solid {accent}; outline:none; padding:4px; selection-background-color:{medium}; selection-color:#FFFFFF; }}
    QToolTip {{ background-color:#0F1630; color:{ink}; border:1px solid {accent}; border-radius:6px; padding:6px 9px; font:500 9pt "Segoe UI"; }}
    QMenu {{ background-color:#0F1630; color:{ink}; border:1px solid #445685; border-radius:8px; padding:6px; }}
    QMenu::item {{ padding:7px 22px 7px 14px; border-radius:6px; }}
    QMenu::item:selected {{ background:{medium}; color:#FFFFFF; }}
    QMenu::separator {{ height:1px; background:#34416B; margin:5px 8px; }}
    QMessageBox QLabel {{ color:{ink}; font:500 10pt "Segoe UI"; }}
    QScrollBar:horizontal {{ background:transparent; height:10px; margin:2px; }}
    QScrollBar::handle:horizontal {{ background-color:#475586; border-radius:5px; min-width:28px; }}
    QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width:0; }}
    QScrollBar::add-page, QScrollBar::sub-page {{ background:transparent; }}
    '''


class ArcadeHero(StudioHero):
    """Stationary night city + independently moving pixel-art cat sprite.

    The source background and cat are separate PNG assets. Both are painted in
    the same source-image coordinate system; the crop preserves aspect ratio.
    Only the cat moves, so the lantern/window never slide around.
    """
    CAT_SRC_X = 408
    CAT_SRC_Y = 109
    ANIM_FRAME_COUNT = 64

    def __init__(self, accent='#AD86FF', parent=None):
        super().__init__(accent, parent)
        self.setObjectName('ArcadeHero')
        art_path = ARCADE_BANNER_EMPTY if ARCADE_BANNER_EMPTY.is_file() else ARCADE_BANNER
        self.art = QPixmap(str(art_path))
        self.cat_sprite = QPixmap(str(ARCADE_CAT_SPRITE))
        self.setMinimumHeight(190)
        self.setMaximumHeight(220)
        self.title.setObjectName('ArcadeHeroTitle')
        self.date.setObjectName('ArcadeHeroDate')
        self.eyebrow.setObjectName('ArcadeKicker')
        self.eyebrow.setText('✦   YOUR COZY CORNER OF FOCUS')
        self.subtitle.setText('One focused block at a time.')
        self.layout().setContentsMargins(27, 21, 25, 19)
        self._anim_tick = 0
        self._motion_enabled = True
        self._anim = QTimer(self)
        self._anim.timeout.connect(self._step_anim)
        self._anim.start(230)

    def set_motion_enabled(self, enabled):
        self._motion_enabled = bool(enabled)
        if self._motion_enabled:
            if not self._anim.isActive():
                self._anim.start(230)
        else:
            self._anim.stop()
            self._anim_tick = 0
            self.update()

    def _step_anim(self):
        if not self._motion_enabled or not self.isVisible():
            return
        self._anim_tick = (self._anim_tick + 1) % self.ANIM_FRAME_COUNT
        self.update()

    @staticmethod
    def _ease(value):
        value = max(0.0, min(1.0, value))
        return value * value * (3.0 - 2.0 * value)

    def _cat_pose(self, tick):
        """Source-pixel position, bob and stretch across a ~15s loop."""
        f = int(tick) % self.ANIM_FRAME_COUNT
        if f < 12:                    # curled up, asleep
            return (0, 0, 1.0, False)
        if f < 19:                    # stand up and stretch
            t = self._ease((f - 12) / 7)
            return (-round(t * 5), -round(t * 5), 1.0 + 0.05*t, False)
        if f < 32:                    # walk to the left across the windowsill
            t = self._ease((f - 19) / 13)
            return (-5 - round(t * 24), -3 + (f % 4)//2, 1.05, True)
        if f < 39:                    # look out of the window
            return (-29, -3, 1.02, False)
        if f < 54:                    # pad back to the warm lantern
            t = self._ease((f - 39) / 15)
            return (-29 + round(t * 29), -3 + (f % 4)//2, 1.05, True)
        if f < 59:                    # settle into the cushion
            t = self._ease((f - 54) / 5)
            return (0, -round((1.0-t)*3), 1.05 - 0.05*t, False)
        return (0, 0, 1.0, False)

    def _cover_crop(self, src_size, dst_rect):
        sw, sh = src_size.width(), src_size.height()
        dw, dh = max(1, dst_rect.width()), max(1, dst_rect.height())
        src_ratio = sw / max(1, sh)
        dst_ratio = dw / max(1, dh)
        if src_ratio > dst_ratio:
            crop_h = sh
            crop_w = int(sh * dst_ratio)
            crop_x = max(0, sw - crop_w - 8)
            crop_y = 0
        else:
            crop_w = sw
            crop_h = int(sw / max(0.01, dst_ratio))
            crop_x = 0
            crop_y = max(0, (sh - crop_h) // 2)
        return QRect(crop_x, crop_y, crop_w, crop_h)

    def _map_source_point(self, src_rect, dst_rect, sx, sy):
        dx = dst_rect.x() + int((sx - src_rect.x()) / max(1, src_rect.width()) * dst_rect.width())
        dy = dst_rect.y() + int((sy - src_rect.y()) / max(1, src_rect.height()) * dst_rect.height())
        return dx, dy

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform, False)  # preserve pixel edges
        p.fillRect(self.rect(), QColor('#10142E'))
        if not self.art.isNull():
            dst = self.rect().adjusted(int(self.width()*0.30), 0, 0, 0)
            src = self._cover_crop(self.art.size(), dst)
            p.save()
            p.setClipRect(dst)
            p.drawPixmap(dst, self.art, src)
            if not self.cat_sprite.isNull():
                mx, my, stretch, walking = self._cat_pose(self._anim_tick)
                scale_x = dst.width() / max(1, src.width())
                scale_y = dst.height() / max(1, src.height())
                w = max(1, round(self.cat_sprite.width() * scale_x * stretch))
                h = max(1, round(self.cat_sprite.height() * scale_y * (1.04 if walking else 1.0)))
                x, y = self._map_source_point(src, dst, self.CAT_SRC_X + mx, self.CAT_SRC_Y + my)
                p.drawPixmap(QRect(x, y, w, h), self.cat_sprite, self.cat_sprite.rect())
                # Small pixel stepping motion near the feet, tied to real cat movement.
                if walking:
                    paw_x = x + round(28 * scale_x)
                    paw_y = y + h - max(2, round(7 * scale_y))
                    p.fillRect(paw_x, paw_y + ((self._anim_tick // 2) % 2),
                               max(2, round(7 * scale_x)), max(2, round(3 * scale_y)), QColor('#363148'))
            p.restore()
            # Dark-to-art transition for legibility, independent of sprite movement.
            p.fillRect(self.rect().adjusted(0,0,-int(self.width()*0.46),0),QColor(10,15,40,220))
            p.fillRect(self.rect().adjusted(int(self.width()*0.30),0,0,0),QColor(7,11,29,14))
            # The lantern flickers softly but neither it nor the background moves.
            flicker = (32,37,43,45,42,37,35,40)[self._anim_tick % 8]
            lx, ly = self._map_source_point(src, dst, 518, 88)
            p.fillRect(lx-8, ly-8, 16, 16, QColor(255, 193, 92, flicker))
        p.setPen(QPen(QColor(self.accent),2))
        p.drawRect(self.rect().adjusted(1,1,-2,-2))
        p.end()


class ArcadePixelChart(StudioGraph):
    """An accurately scaled chart; tiny pixel caps emulate a retro game HUD."""
    def __init__(self,parent=None):
        super().__init__(parent)
        self.setMinimumHeight(235)
        self.setMaximumHeight(270)

    def paintEvent(self,event):
        p=QPainter(self)
        p.setRenderHint(QPainter.Antialiasing,False)
        plot=self.rect().adjusted(48,13,-12,-27)
        if plot.height() < 30 or plot.width() < 60:
            p.end();return
        peak = max(3600.0, max(self.values) if self.values else 0)
        ytop = max(3600, int(math.ceil(peak/900)*900))
        p.setPen(QColor('#91A4CF'))
        for tick in range(5):
            y=int(plot.bottom()-tick/4*plot.height())
            p.fillRect(plot.left(),y,plot.width(),1,QColor(54,67,109))
            p.setPen(QColor('#AAB5DE'))
            p.setFont(QFont('Consolas',8))
            p.drawText(0,y-9,42,18,Qt.AlignRight|Qt.AlignVCenter,f'{int(ytop*tick/4/60)}m')
        w=plot.width()/24
        col=QColor(self.accent)
        for hour,v in enumerate(self.values):
            x=int(plot.left()+hour*w+w*.17)
            barw=max(4,int(w*.65))
            barh=max(2,int(min(ytop,v)/ytop*plot.height())) if v else 2
            top=int(plot.bottom()-barh)
            p.fillRect(x,top,barw,barh,QColor('#253A66') if not v else col)
            if v:
                p.fillRect(x,top,barw,max(2,barh//9),QColor('#DAE5FF'))
                # Pixel-checker glints stay inside the actually-recorded bar.
                for y in range(top+11,int(plot.bottom()-3),21):
                    p.fillRect(x+max(1,barw-4),y,2,3,QColor('#D0CDFF'))
        p.setPen(QColor('#BBC6EA'))
        p.setFont(QFont('Consolas',8))
        for i in (0,3,6,9,12,15,18,21):
            p.drawText(int(plot.left()+i*w-7),self.height()-7,f'{i:02d}')
        p.end()


class ArcadeFocusFenceWindow(StudioFocusFenceWindow):
    """50–75% reference-inspired arcade shell, with functional native controls."""
    def __init__(self):
        self._last_arcade_preview = 0
        # Base constructor applies theme before arcade UI initialization.
        self._tile_delegates = []
        self._icon_cache = {}
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.resize(1410,930)
        self.setMinimumSize(1030,720)
        self._tile_delegates = []
        self._install_tile_delegates()
        self._icon_cache = {}
        self.apply_theme()
        self._polished_hover = None
        if HoverStyler is not None:
            self._polished_hover = HoverStyler(self, self.cfg.get('theme'),
                        motion=not bool(self.cfg.get('appearance',{}).get('reduced_motion',False)))
            self._polished_hover.apply_to(self)
            # Always-on by default for short, lightweight hover transitions.
            self._polished_hover.motion = not bool(self.cfg.get('appearance',{}).get('reduced_motion',False))
        if WheelTimeSpinBox is not QSpinBox:
            for input_widget in self.findChildren(WheelTimeSpinBox):
                input_widget._picker_theme = self.cfg.get('theme')
                input_widget._motion = not bool(self.cfg.get('appearance',{}).get('reduced_motion',False))

    def _install_tile_delegates(self):
        try:
            from focusfence_visuals import PixelTileDelegate
            if PixelTileDelegate is None:
                return
            accent = str(self.cfg.get('theme',{}).get('accent','#AD86FF'))
            for table, kind in ((self.apps_table,'rule'), (self.web_table,'rule'),
                                (self.timeline_table,'timeline')):
                delegate = PixelTileDelegate(kind, table, accent)
                table.setItemDelegate(delegate)
                if hasattr(table, 'setWordWrap'):
                    table.setWordWrap(False)
                if hasattr(table, 'setMouseTracking'):
                    table.setMouseTracking(True)
                self._tile_delegates.append(delegate)
        except (ImportError, AttributeError):
            # The source-level mock GUI has no painter delegate support.
            return

    def _pixel_icon(self, key: str, px=27):
        slug = brand_profile(key)['slug']
        cache_key = (slug,px)
        if cache_key not in self._icon_cache:
            path = BRAND_ICON_ASSETS / (slug + '.png')
            if not path.is_file():
                path = BRAND_ICON_ASSETS / 'generic.png'
            try:
                pix = QPixmap(str(path))
                self._icon_cache[cache_key] = pix.scaled(px,px,Qt.KeepAspectRatio,Qt.FastTransformation)
            except Exception:
                self._icon_cache[cache_key] = None
        return self._icon_cache[cache_key]

    def _arcade_card(self,title,icon='✦'):
        card=QFrame();card.setObjectName('ArcadeCard')
        l=QVBoxLayout(card)
        l.setContentsMargins(18,15,18,17);l.setSpacing(10)
        heading=QHBoxLayout();heading.setSpacing(9)
        symbol=QLabel(icon);symbol.setObjectName('ArcadeIcon')
        label=QLabel(title);label.setObjectName('ArcadeSectionHeading')
        heading.addWidget(symbol);heading.addWidget(label,1)
        l.addLayout(heading)
        return card,l

    def _arcade_number(self,label,symbol,initial,caption):
        card,l=self._arcade_card(label,symbol)
        value=QLabel(initial);value.setObjectName('ArcadeBigNumber')
        note=QLabel(caption);note.setObjectName('ArcadeSupport')
        l.addWidget(value);l.addWidget(note);l.addStretch(1)
        card.setMinimumHeight(128)
        return card,value

    def _arcade_button(self,caption,method,quiet=False):
        button=QPushButton(caption)
        button.setProperty('arcade','quiet' if quiet else 'true')
        button.clicked.connect(method)
        return button

    def _go(self,name):
        if name in self.nav_buttons:
            self.select_page(list(self.nav_buttons).index(name))

    def _settings_card(self, title, subtitle=''):
        card = QFrame(); card.setObjectName('ArcadeCard')
        lay = QVBoxLayout(card)
        lay.setContentsMargins(18,16,18,16); lay.setSpacing(10)
        head = QLabel(title); head.setObjectName('ArcadeSectionHeading')
        lay.addWidget(head)
        if subtitle:
            note = QLabel(subtitle); note.setObjectName('ArcadeSupport'); note.setWordWrap(True)
            lay.addWidget(note)
        return card, lay

    def _expand_rule_columns(self, table):
        try:
            from PySide6.QtWidgets import QHeaderView
            header = table.horizontalHeader()
            if header is not None and hasattr(header, 'setSectionResizeMode'):
                header.setSectionResizeMode(0, QHeaderView.Stretch)
                header.setSectionResizeMode(1, QHeaderView.Fixed)
                table.setColumnWidth(1, 132)
                header.setStretchLastSection(False)
            table.setMinimumHeight(360)
            table.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        except (ImportError, AttributeError, TypeError):
            pass  # Mocked Qt has no real header API.

    def _switch_row(self, switch):
        """Compact settings row: caption occupies flexible space, switch stays visible."""
        title = switch.text() if hasattr(switch, 'text') else ''
        if hasattr(switch, 'setText'):
            switch.setText('')
        if hasattr(switch, 'setFixedWidth'):
            switch.setFixedWidth(66)
        row = QFrame()
        row.setObjectName('ArcadeUsageRow')
        line = QHBoxLayout(row)
        line.setContentsMargins(2,6,2,6)
        line.setSpacing(12)
        caption = QLabel(title)
        caption.setObjectName('ArcadeSupport')
        caption.setWordWrap(True)
        line.addWidget(caption, 1)
        line.addWidget(switch, 0)
        return row

    def _labeled_row(self, label, widget, help_text=''):
        wrap = QFrame(); wrap.setObjectName('ArcadeUsageRow')
        g = QGridLayout(wrap); g.setContentsMargins(0,2,0,2); g.setHorizontalSpacing(14); g.setVerticalSpacing(2)
        title = QLabel(label); title.setObjectName('ArcadeSupport'); title.setStyleSheet('font-weight:700;')
        g.addWidget(title,0,0)
        if help_text:
            sub = QLabel(help_text); sub.setObjectName('ArcadeSupport'); sub.setWordWrap(True)
            g.addWidget(sub,1,0)
            g.addWidget(widget,0,1,2,1)
        else:
            g.addWidget(widget,0,1)
        g.setColumnStretch(0,1)
        return wrap

    def _entity_subtitle(self, app='', site=''):
        if site:
            key = site.replace('https://','').replace('http://','').split('/')[0]
            return key
        app = app.replace('.exe','')
        return app or 'Application'

    def _brand_meta(self, key: str) -> Dict[str, str]:
        profile = brand_profile(key)
        # Keep the familiar text fallback when pixel artwork is unavailable.
        symbol = {'youtube':'▶','discord':'◎','spotify':'♫','steam':'▣',
                  'vscode':'⌘','minecraft':'▦','instagram':'◐','tiktok':'♪',
                  'reddit':'●','terminal':'>','python':'Py','generic':'•'}
        return {**profile, 'icon':symbol.get(profile['slug'], profile['slug'][:1].upper())}

    def _brand_icon(self, key: str) -> str:
        return self._brand_meta(key).get('icon', '•')

    def _brand_color(self, key: str) -> str:
        return self._brand_meta(key).get('color', '#A9B6D9')

    def _brand_category(self, key: str) -> str:
        return self._brand_meta(key).get('category', 'General')

    def _brand_title(self, key: str, rule: Optional[Dict[str, Any]]=None, kind: str='website') -> str:
        if rule is not None:
            return self._pretty_rule_name(key, rule, kind)
        text = (key or '').replace('www.','').replace('.com','').replace('.ca','').replace('.net','')
        text = text.replace('.exe','')
        return text.upper() or 'UNKNOWN'

    def _apply_item_colors(self, item, fg='#F7FAFF', bg=None, align_center=False):
        if item is None:
            return
        try:
            if align_center and hasattr(item, 'setTextAlignment'):
                item.setTextAlignment(Qt.AlignCenter)
            if hasattr(item, 'setData'):
                item.setData(Qt.ForegroundRole, QColor(fg))
                if bg:
                    if isinstance(bg, QColor):
                        item.setData(Qt.BackgroundRole, bg)
                    else:
                        item.setData(Qt.BackgroundRole, QColor(bg))
        except Exception:
            pass

    def _tile_bg(self, key: str, alpha: int = 56) -> QColor:
        c = QColor(self._brand_color(key))
        try:
            c.setAlpha(alpha)
        except Exception:
            pass
        return c

    def _timeline_icon(self, app, site):
        return self._brand_icon(site or app or '')

    def build_dashboard(self):
        scroll,page,lay=self.scroll_page()
        lay.setSpacing(15)
        lay.setContentsMargins(23,21,23,29)
        self.hero=ArcadeHero()
        self.greeting=self.hero.title;self.clock_label=self.hero.date
        lay.addWidget(self.hero)
        metrics=QHBoxLayout();metrics.setSpacing(11)
        total,self.total_label=self._arcade_number('SCREEN TIME','▣','0m','Your active time today')
        brk,self.break_next_label=self._arcade_number('NEXT BREAK','◷','—','A little rest goes a long way')
        session,self.session_status_label=self._arcade_number('FOCUS SESSION','◎','Not running','Intentional time, protected')
        for card in (total,brk,session):metrics.addWidget(card,1)
        lay.addLayout(metrics)

        middle=QHBoxLayout();middle.setSpacing(12)
        graphcard,gl=self._arcade_card("TODAY'S ACTIVITY",'▥')
        h=QHBoxLayout(); kicker=QLabel('SCREEN TIME BY HOUR')
        kicker.setObjectName('ArcadeKicker')
        h.addWidget(kicker,1)
        open_timeline=self._arcade_button('Full timeline  ›',lambda:self._go('Timeline'),True)
        h.addWidget(open_timeline);gl.addLayout(h)
        self.usage_graph=ArcadePixelChart()
        gl.addWidget(self.usage_graph)
        middle.addWidget(graphcard,7)
        right=QVBoxLayout();right.setSpacing(12)
        focuscard,fl=self._arcade_card('QUICK FOCUS','✧')
        self.arcade_focus_note=QLabel('Start a timed session to protect your focus.')
        self.arcade_focus_note.setObjectName('ArcadeSupport');self.arcade_focus_note.setWordWrap(True)
        fl.addWidget(self.arcade_focus_note)
        fl.addWidget(self._arcade_button('▶  Start focus session',lambda:self.start_session_gui()))
        fl.addWidget(self._arcade_button('Manage sessions',lambda:self._go('Session'),True))
        right.addWidget(focuscard)
        breakcard,bl=self._arcade_card('BREAKS & TIMER','☕')
        self.arcade_break_status=QLabel('Your next break is scheduled.')
        self.arcade_break_status.setObjectName('ArcadeSupport');self.arcade_break_status.setWordWrap(True)
        bl.addWidget(self.arcade_break_status)
        self.arcade_break_progress=QProgressBar();self.arcade_break_progress.setRange(0,100)
        self.arcade_break_progress.setTextVisible(False)
        bl.addWidget(self.arcade_break_progress)
        bl.addWidget(self._arcade_button('Break settings  ›',lambda:self._go('Breaks'),True))
        right.addWidget(breakcard)
        middle.addLayout(right,4)
        lay.addLayout(middle)

        bottom=QHBoxLayout();bottom.setSpacing(12)
        used,ul=self._arcade_card('MOST USED TODAY','✦')
        self.usage_rows=[];self.used_labels=[]
        self.usage_icon_labels=[];self.usage_chip_labels=[]
        for i in range(5):
            row=QFrame();row.setObjectName('ArcadeUsageRow')
            rv=QVBoxLayout(row);rv.setContentsMargins(2,3,2,6);rv.setSpacing(4)
            top=QHBoxLayout();top.setSpacing(8)
            icon_label=QLabel();icon_label.setFixedSize(28,28)
            name=QLabel('—');name.setObjectName('ArcadeSupport')
            chip=QLabel('');chip.setObjectName('ArcadeCategoryChip')
            duration=QLabel('');duration.setObjectName('ArcadeSupport')
            top.addWidget(icon_label);top.addWidget(name,1);top.addWidget(chip);top.addWidget(duration)
            self.usage_icon_labels.append(icon_label);self.usage_chip_labels.append(chip)
            bar=QProgressBar();bar.setTextVisible(False);bar.setFixedHeight(9);bar.setRange(0,100)
            rv.addLayout(top);rv.addWidget(bar)
            ul.addWidget(row)
            self.usage_rows.append((row,name,duration,bar));self.used_labels.append(name)
        bottom.addWidget(used,5)
        budgets,bu=self._arcade_card('SHARED BUDGETS','▤')
        self.arcade_budget_rows=[]
        for _ in range(3):
            wrap=QFrame();wrap.setObjectName('ArcadeUsageRow')
            row=QVBoxLayout(wrap);row.setContentsMargins(2,4,2,5);row.setSpacing(4)
            hdr=QHBoxLayout();name=QLabel('—');name.setObjectName('ArcadeSupport')
            amount=QLabel('');amount.setObjectName('ArcadeSupport')
            hdr.addWidget(name,1);hdr.addWidget(amount)
            progress=QProgressBar();progress.setRange(0,100);progress.setTextVisible(False);progress.setFixedHeight(9)
            row.addLayout(hdr);row.addWidget(progress);bu.addWidget(wrap)
            self.arcade_budget_rows.append((wrap,name,amount,progress))
        bu.addStretch(1)
        bu.addWidget(self._arcade_button('Edit budgets  ›',lambda:self._go('Budgets'),True))
        bottom.addWidget(budgets,4)
        lay.addLayout(bottom)

        footer=QFrame();footer.setObjectName('ArcadeInset')
        f=QHBoxLayout(footer);f.setContentsMargins(16,12,16,12);f.setSpacing(10)
        message=QLabel('✦  SMALL STEPS, BIG WINS.');message.setObjectName('ArcadeKicker')
        f.addWidget(message,1)
        f.addWidget(self._arcade_button('▣  Rules',lambda:self._go('Rules'),True))
        f.addWidget(self._arcade_button('◎  Session',lambda:self._go('Session'),True))
        f.addWidget(self._arcade_button('✧  Theme',lambda:self._go('Theme'),True))
        lay.addWidget(footer)
        lay.addStretch(1)
        self.mini_toggle_btn=QPushButton() # compatibility with the monitor GUI
        self.tabs.addTab(scroll,'Dashboard')

    def _setup_navigation(self):
        super()._setup_navigation()
        sidebar=self.findChild(QFrame,'SideBar')
        if sidebar:
            sidebar.setFixedWidth(238)
        for name,btn in self.nav_buttons.items():
            btn.setMinimumHeight(43)
            btn.setToolTip(f'Open {name}')

    def apply_theme(self):
        # Preserve the existing save/persistence + overlay pipeline, then apply
        # the arcade-specific layer as the LAST stylesheet in the cascade.
        super().apply_theme()
        self._set_app_stylesheet(arcade_stylesheet(self.cfg.get('theme',{}),self.cfg.get('appearance',{})))
        if getattr(self,'_polished_hover',None) is not None:
            self._polished_hover.accent = accent_color(self.cfg.get('theme'))
            self._polished_hover.motion = not bool(self.cfg.get('appearance',{}).get('reduced_motion',False))
        if WheelTimeSpinBox is not QSpinBox:
            for field in self.findChildren(WheelTimeSpinBox):
                field._picker_theme = self.cfg.get('theme')
                field._motion = not bool(self.cfg.get('appearance',{}).get('reduced_motion',False))
        if hasattr(self,'hero'):
            self.hero.accent=self.cfg.get('theme',{}).get('accent','#AD86FF')
            self.hero.set_motion_enabled(bool(self.cfg.get('appearance',{}).get('cat_animation_enabled',True))
                                         and not bool(self.cfg.get('appearance',{}).get('reduced_motion',False)))
            self.hero.update()
        if getattr(self,'monitor',None):
            self.monitor._last_theme_signature = json.dumps({'theme':self.cfg.get('theme',{}),'appearance':self.cfg.get('appearance',{})}, sort_keys=True)
        if hasattr(self,'usage_graph'):
            self.usage_graph.accent=self.cfg.get('theme',{}).get('accent','#AD86FF')
            self.usage_graph.update()
        for delegate in getattr(self, '_tile_delegates', []):
            delegate.accent = self.cfg.get('theme',{}).get('accent','#AD86FF')
        for table_name in ('apps_table','web_table','timeline_table'):
            table = getattr(self,table_name,None)
            if table is not None and hasattr(table, 'viewport'):
                try:
                    table.viewport().update()
                except Exception:
                    pass

    def update_dashboard(self,data):
        super().update_dashboard(data)
        ts=time.monotonic()
        if ts-self._last_arcade_preview < 8:
            return
        self._last_arcade_preview=ts
        if hasattr(self,'usage_icon_labels'):
            day_now = ensure_today(self.usage)
            top_apps = sorted(day_now.get('apps',{}).items(),key=lambda x:-x[1])[:4]
            top_sites = sorted(day_now.get('websites',{}).items(),key=lambda x:-x[1])[:2]
            entries = [('APP',k,v) for k,v in top_apps]+[('SITE',k,v) for k,v in top_sites]
            for i,(icon,chip) in enumerate(zip(self.usage_icon_labels,self.usage_chip_labels)):
                if i < len(entries):
                    key = entries[i][1]
                    profile = brand_profile(key)
                    icon_pix = self._pixel_icon(key)
                    if icon_pix is not None:
                        icon.setPixmap(icon_pix)
                    chip.setText(profile['category'].upper())
                    chip.setStyleSheet('color:%s; border:0; background:%s; border-radius:8px; padding:2px 8px;' %
                                       (profile['color'], rgba(profile['color'], .14)))
                    icon.show();chip.show()
                else:
                    icon.hide();chip.hide()
        day=ensure_today(self.usage)
        cfg=self.monitor.cfg if self.monitor else self.cfg
        br=cfg.get('breaks',{})
        state=self.usage.get('break_state',{})
        threshold=max(60,int(br.get('first_after_minutes',45) if not state.get('breaks_shown_today') else br.get('repeat_every_minutes',45))*60)
        spent=max(0,float(state.get('active_since_break_seconds',0)))
        self.arcade_break_progress.setValue(int(min(100,spent/threshold*100)) if br.get('enabled',True) else 0)
        self.arcade_break_status.setText('Paused while idle · active-use timer' if br.get('enabled',True) else 'Breaks currently disabled')
        if self.usage.get('session_timer',{}).get('active'):
            self.arcade_focus_note.setText('Focus session in progress.')
        else:
            self.arcade_focus_note.setText('Start a session with your saved settings.')
        budgets= [(name,rule) for name,rule in cfg.get('budgets',{}).items() if rule.get('enabled',True)]
        for i,(row,name,amount,bar) in enumerate(self.arcade_budget_rows):
            if i>=len(budgets):
                if i==0 and not budgets:
                    row.show();name.setText('No shared budgets yet');amount.setText('');bar.setValue(0)
                else:row.hide()
                continue
            title,rule=budgets[i]
            limit=max(1,float(rule.get('limit_minutes',1))*60)
            used=budget_usage_seconds(day,rule.get('members',[]))
            name.setText(title);amount.setText(f'{int(used/60)} / {int(limit/60)}m')
            bar.setValue(min(100,max(0,int(used/limit*100))))
            row.show()



# ------------------------- Nocturne design (v8, current look) -------------------------
# A complete, self-contained stylesheet: every widget in the app is styled here,
# from the shared palette in focusfence_theme. Older layers above remain only as
# the structural base the pages are built from.

def nocturne_stylesheet(theme: dict, appearance: dict) -> str:
    p = resolve_palette(theme)
    a = appearance or {}
    body, display, numbers = theme_fonts(a.get('font_style', 'modern'))
    R = CORNER_STYLES.get(a.get('corner_style', 'round'), CORNER_STYLES['round'])[1]
    r = max(3, R - 5)
    line = max(1, min(3, int(a.get('border_width', 1) or 1)))
    compact = bool(a.get('compact_mode', False))
    pad = '8px 14px' if compact else '10px 18px'
    glow = bool(a.get('glow_effects', True))
    accent, accent2 = p['accent'], p['accent2']
    surface = rgba(p['panel'], max(35, min(100, int(theme.get('glass_alpha', 100) or 100))) / 100)
    primary = (f'qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 {accent}, stop:1 {accent2})'
               if glow else accent)
    primary_hover = (f'qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 {mix(accent, "#FFFFFF", .14)}, '
                     f'stop:1 {mix(accent2, "#FFFFFF", .14)})' if glow else mix(accent, '#FFFFFF', .14))
    hero_bg = (f'qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 {p["panel"]}, stop:1 {mix(p["panel"], accent, .16)})'
               if glow else p['panel'])
    return f'''
    QWidget {{ color:{p['text']}; font-family:{body}; font-size:10pt; }}
    QMainWindow, QWidget#StudioShell, QStackedWidget {{ background-color:{p['background']}; }}
    QLabel {{ background:transparent; border:0; }}
    QWidget#PixelCanvas, QScrollArea, QScrollArea > QWidget, QScrollArea > QWidget > QWidget {{ background:transparent; border:0; }}

    /* Sidebar */
    QFrame#SideBar {{ background-color:{mix(p['background'], p['panel'], .55)}; border:0; border-right:1px solid {p['border']}; }}
    QLabel#StudioLogo {{ font:700 16pt {display}; color:{p['text']}; }}
    QLabel#StudioLogoMark {{ font:700 17pt {display}; color:{accent}; }}
    QLabel#StudioEyebrow {{ color:{p['muted']}; font:600 8pt {body}; }}
    QPushButton[nav="true"] {{ background:transparent; color:{p['muted']}; text-align:left; border:0;
        border-radius:{r}px; padding:11px 14px; font:600 11pt {body}; }}
    QPushButton[nav="true"]:hover {{ background-color:{p['surface2']}; color:{p['text']}; }}
    QPushButton[nav="true"]:checked {{ background-color:{rgba(accent, .16)}; color:{p['text']};
        border-left:3px solid {accent}; padding-left:11px; }}

    /* Text roles */
    QLabel#StudioMuted, QLabel#ArcadeSupport {{ color:{p['muted']}; font:400 9pt {body}; }}
    QLabel#StudioValue, QLabel#ArcadeBigNumber {{ color:{p['text']}; font:600 24pt {numbers}; }}
    QLabel#StudioSectionTitle, QLabel#ArcadeSectionHeading {{ color:{p['text']}; font:600 12pt {display}; }}
    QLabel#ArcadeKicker {{ color:{accent}; font:700 8pt {body}; }}
    QLabel#ArcadeIcon {{ color:{accent}; font:600 13pt "Segoe UI Symbol", {body}; }}
    QLabel#StudioHeroTitle, QLabel#ArcadeHeroTitle, QLabel#NocturneHeroTitle {{ color:{p['text']}; font:600 28pt {display}; }}
    QLabel#ArcadeHeroDate, QLabel#NocturneHeroDate {{ color:{p['muted']}; font:500 11pt {body}; }}
    QLabel#NocturneEyebrow {{ color:{accent}; font:700 8pt {body}; }}
    QLabel#NocturneHeroSub {{ color:{mix(p['text'], p['muted'], .4)}; font:400 11pt {body}; }}
    QLabel#NocturnePageTitle {{ color:{p['text']}; font:600 20pt {display}; }}
    QLabel#ArcadeCategoryChip {{ color:{p['muted']}; font:700 7pt {body}; background-color:{p['surface2']};
        border:1px solid {p['border']}; border-radius:8px; padding:2px 8px; }}

    /* Surfaces */
    QFrame#ArcadeCard, QFrame[card="true"], QFrame[studioCard="true"] {{ background-color:{surface};
        border:{line}px solid {p['border']}; border-radius:{R}px; }}
    QFrame#ArcadeCard:hover {{ border-color:{p['border_strong']}; }}
    QFrame#ArcadeInset {{ background-color:{p['surface2']}; border:1px solid {p['border']}; border-radius:{max(4, R-4)}px; }}
    QFrame#ArcadeUsageRow, QFrame#StudioUsageRow {{ background:transparent; border:0; }}
    QFrame#ArcadeDivider {{ background-color:{p['border']}; border:0; max-height:1px; }}
    QFrame#ArcadeHero, QFrame#StudioHero, QFrame#NocturneHero {{ background:{hero_bg};
        border:{line}px solid {p['border']}; border-radius:{R}px; }}
    QFrame#StudioIllustration {{ background:transparent; border:0; }}
    QGroupBox {{ background-color:{surface}; border:{line}px solid {p['border']}; border-radius:{R}px;
        margin-top:18px; padding:18px 14px 14px 14px; font:600 10pt {display}; }}
    QGroupBox::title {{ subcontrol-origin:margin; left:16px; top:2px; padding:0 6px; color:{p['muted']}; }}

    /* Buttons */
    QPushButton {{ background-color:{p['surface2']}; color:{p['text']}; border:1px solid {p['border']};
        border-radius:{r}px; padding:{pad}; font:600 9pt {body}; }}
    QPushButton:hover {{ background-color:{p['surface3']}; border-color:{p['border_strong']}; }}
    QPushButton:pressed {{ background-color:{rgba(accent, .25)}; border-color:{accent}; }}
    QPushButton:focus {{ outline:none; border-color:{accent}; }}
    QPushButton:disabled {{ color:{p['faint']}; background-color:{mix(p['panel'], p['background'], .4)}; border-color:{p['border']}; }}
    QPushButton[arcade="true"], QPushButton[primary="true"] {{ background:{primary}; color:{p['on_accent']}; border:0;
        border-radius:{r}px; padding:{pad}; font:700 9pt {body}; }}
    QPushButton[arcade="true"]:hover, QPushButton[primary="true"]:hover {{ background:{primary_hover}; }}
    QPushButton[arcade="true"]:pressed, QPushButton[primary="true"]:pressed {{ background:{accent}; }}
    QPushButton[arcade="true"]:disabled {{ background:{p['surface2']}; color:{p['faint']}; }}
    QPushButton[arcade="quiet"] {{ background:transparent; color:{p['text']}; border:1px solid {p['border']};
        border-radius:{r}px; padding:{pad}; font:600 9pt {body}; }}
    QPushButton[arcade="quiet"]:hover {{ background:{p['surface2']}; border-color:{accent}; color:{p['text']}; }}
    QPushButton[arcade="quiet"]:disabled {{ color:{p['faint']}; }}
    QPushButton[preset="true"] {{ padding:0; border:2px solid {p['border']}; border-radius:{r}px; }}
    QPushButton[preset="true"]:checked {{ border:2px solid {accent}; }}

    /* Inputs */
    QLineEdit, QTextEdit, QSpinBox, QComboBox {{ background-color:{mix(p['background'], p['panel'], .5)}; color:{p['text']};
        border:1px solid {p['border']}; border-radius:{r}px; padding:8px 11px;
        selection-background-color:{accent}; selection-color:{p['on_accent']}; }}
    QLineEdit:hover, QTextEdit:hover, QSpinBox:hover, QComboBox:hover {{ border-color:{p['border_strong']}; }}
    QLineEdit:focus, QTextEdit:focus, QSpinBox:focus, QComboBox:focus {{ border:1px solid {accent}; }}
    QLineEdit:disabled, QTextEdit:disabled, QSpinBox:disabled, QComboBox:disabled {{ color:{p['faint']}; }}
    QComboBox::drop-down {{ border:0; width:26px; }}
    QComboBox QAbstractItemView {{ background-color:{p['panel']}; color:{p['text']}; border:1px solid {p['border_strong']};
        outline:none; padding:4px; selection-background-color:{rgba(accent, .28)}; selection-color:{p['text']}; }}
    QSpinBox::up-button, QSpinBox::down-button {{ background:transparent; border:0; width:18px; }}
    QCheckBox {{ spacing:10px; color:{p['text']}; }}
    QCheckBox::indicator {{ width:18px; height:18px; border:1px solid {p['border_strong']}; border-radius:5px; background:{p['surface2']}; }}
    QCheckBox::indicator:checked {{ background:{accent}; border-color:{accent}; }}

    /* Tabs: underline style */
    QTabWidget::pane {{ background:transparent; border:0; border-top:1px solid {p['border']}; top:-1px; }}
    QTabBar {{ background:transparent; }}
    QTabBar::tab {{ background:transparent; color:{p['muted']}; border:0; border-bottom:2px solid transparent;
        padding:10px 18px; margin-right:6px; font:600 10pt {body}; }}
    QTabBar::tab:hover {{ color:{p['text']}; }}
    QTabBar::tab:selected {{ color:{p['text']}; border-bottom:2px solid {accent}; }}

    /* Tables and lists */
    QTableWidget {{ background-color:{surface}; alternate-background-color:{p['surface2']}; color:{p['text']};
        border:1px solid {p['border']}; border-radius:{R}px; gridline-color:{p['border']};
        selection-background-color:{rgba(accent, .22)}; selection-color:{p['text']}; }}
    QTableWidget#RuleCardsTable, QTableWidget#WebsiteRuleCards, QTableWidget#TimelineCardsTable {{
        background-color:transparent; border:0; selection-background-color:transparent; outline:none; }}
    QTableWidget#RuleCardsTable::item, QTableWidget#WebsiteRuleCards::item, QTableWidget#TimelineCardsTable::item {{
        background-color:transparent; border:0; padding:0; margin:0; }}
    QHeaderView::section {{ background-color:transparent; color:{p['muted']}; font:700 8pt {body};
        border:0; border-bottom:1px solid {p['border']}; padding:9px 10px; }}

    /* Progress */
    QProgressBar {{ background-color:{p['surface3']}; border:0; border-radius:4px; max-height:8px; text-align:center; }}
    QProgressBar::chunk {{ background:{primary}; border-radius:4px; }}

    /* Scrollbars */
    QScrollBar:vertical {{ background:transparent; width:10px; margin:4px 2px; }}
    QScrollBar::handle:vertical {{ background:{p['border_strong']}; border-radius:3px; min-height:36px; }}
    QScrollBar::handle:vertical:hover {{ background:{p['muted']}; }}
    QScrollBar:horizontal {{ background:transparent; height:10px; margin:2px 4px; }}
    QScrollBar::handle:horizontal {{ background:{p['border_strong']}; border-radius:3px; min-width:36px; }}
    QScrollBar::add-line, QScrollBar::sub-line {{ width:0; height:0; }}
    QScrollBar::add-page, QScrollBar::sub-page {{ background:transparent; }}

    /* Floating and system surfaces */
    QToolTip {{ background-color:{p['panel']}; color:{p['text']}; border:1px solid {p['border_strong']};
        border-radius:6px; padding:6px 10px; font:500 9pt {body}; }}
    QMenu {{ background-color:{p['panel']}; color:{p['text']}; border:1px solid {p['border_strong']}; border-radius:10px; padding:6px; }}
    QMenu::item {{ padding:8px 22px 8px 14px; border-radius:6px; }}
    QMenu::item:selected {{ background:{rgba(accent, .22)}; }}
    QMenu::separator {{ height:1px; background:{p['border']}; margin:5px 8px; }}
    QMessageBox, QDialog, QInputDialog {{ background-color:{p['panel']}; }}
    QMessageBox QLabel {{ color:{p['text']}; font:400 10pt {body}; }}
    QWidget#MiniBreakTimer {{ background-color:{p['panel']}; border:1px solid {p['border_strong']}; border-radius:{r}px; }}
    '''



def _qcolor(value: str, alpha: int = 255):
    color = QColor(value)
    color.setAlpha(max(0, min(255, int(alpha))))
    return color


def _corner_radius(appearance: Optional[dict] = None) -> int:
    style = (appearance if appearance is not None else theme_appearance()).get('corner_style', 'round')
    return CORNER_STYLES.get(style, CORNER_STYLES['round'])[1]


class NocturneHero(QFrame):
    """Dashboard header: slow aurora ribbons, twinkling stars and a moon (sun by day).

    Everything is painted from the active palette, so it follows the theme. The
    animation runs at about 20 frames a second only while the header is visible,
    and stops entirely when motion is turned off.
    """
    FRAME_MS = 50

    def __init__(self, accent=None, parent=None):
        super().__init__(parent)
        self.setObjectName('NocturneHero')
        self.accent = accent or active_palette()['accent']
        self.setMinimumHeight(200)
        self.setMaximumHeight(226)
        ly = QVBoxLayout(self)
        ly.setContentsMargins(34, 28, 34, 24)
        ly.setSpacing(4)
        self.eyebrow = QLabel('')
        self.eyebrow.setObjectName('NocturneEyebrow')
        self.title = QLabel('Good evening')
        self.title.setObjectName('NocturneHeroTitle')
        self.subtitle = QLabel('One focused block at a time.')
        self.subtitle.setObjectName('NocturneHeroSub')
        self.date = QLabel('')
        self.date.setObjectName('NocturneHeroDate')
        ly.addWidget(self.eyebrow)
        ly.addSpacing(2)
        ly.addWidget(self.title)
        ly.addWidget(self.subtitle)
        ly.addStretch(1)
        ly.addWidget(self.date)
        rng = random.Random(11)
        self._stars = [(rng.random(), rng.random(), rng.choice((0.8, 1.0, 1.0, 1.4, 1.8)), rng.random() * 6.283)
                       for _ in range(54)]
        self._t = 0.0
        self._motion = True
        self._anim = QTimer(self)
        self._anim.timeout.connect(self._step)
        self._anim.start(self.FRAME_MS)

    def set_motion_enabled(self, enabled):
        self._motion = bool(enabled)
        if self._motion:
            if not self._anim.isActive():
                self._anim.start(self.FRAME_MS)
        else:
            self._anim.stop()
        self.update()

    def _step(self):
        if self._motion and self.isVisible():
            self._t += self.FRAME_MS / 1000.0
            self.update()

    def paintEvent(self, event):
        pal = active_palette()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        w, h = float(self.width()), float(self.height())
        rect = QRectF(0.5, 0.5, w - 1, h - 1)
        radius = _corner_radius()
        shape = QPainterPath()
        shape.addRoundedRect(rect, radius, radius)
        p.setClipPath(shape)
        accent, accent2 = pal['accent'], pal['accent2']
        sky = QLinearGradient(rect.topLeft(), rect.bottomRight())
        sky.setColorAt(0, QColor(mix(pal['panel'], pal['background'], .35)))
        sky.setColorAt(1, QColor(mix(pal['panel'], accent, .16)))
        p.fillRect(rect, QBrush(sky))
        t = self._t
        # Stars across the right two thirds.
        p.setPen(Qt.NoPen)
        for sx, sy, size, phase in self._stars:
            twinkle = 0.5 + 0.5 * math.sin(t * 1.6 + phase)
            p.setBrush(_qcolor(pal['text'], 40 + 120 * twinkle))
            p.drawEllipse(QPointF(w * (0.34 + 0.66 * sx), 8 + (h * 0.72) * sy), size, size)
        # Aurora ribbons.
        ribbons = ((accent, 0.66, 0.15, 1.5, 0.30, 95), (accent2, 0.76, 0.11, 2.2, -0.24, 80),
                   (mix(accent, accent2, .5), 0.58, 0.08, 3.0, 0.42, 55))
        x0 = w * 0.26
        for index, (color, base, amp, freq, speed, alpha) in enumerate(ribbons):
            path = QPainterPath()
            path.moveTo(x0, h)
            for k in range(57):
                u = k / 56
                y = h * (base + amp * math.sin(u * freq * math.pi + t * speed + index * 1.7)
                         + 0.035 * math.sin(u * 9 + t * 0.7 + index))
                path.lineTo(x0 + (w - x0) * u, y)
            path.lineTo(w, h)
            path.closeSubpath()
            fill = QLinearGradient(0, h * (base - amp), 0, h)
            fill.setColorAt(0, _qcolor(color, alpha))
            fill.setColorAt(0.55, _qcolor(color, alpha * 0.35))
            fill.setColorAt(1, _qcolor(color, 0))
            p.fillPath(path, QBrush(fill))
        # Moon at night, sun by day, with a soft halo.
        cx, cy, r = w * 0.87, h * 0.34, h * 0.13
        halo = QRadialGradient(QPointF(cx, cy), r * 3.4)
        halo.setColorAt(0, _qcolor(accent2, 70 if glow_enabled() else 30))
        halo.setColorAt(1, _qcolor(accent2, 0))
        p.setBrush(QBrush(halo))
        p.drawEllipse(QPointF(cx, cy), r * 3.4, r * 3.4)
        hour = dt.datetime.now().hour
        p.setBrush(QColor(mix(pal['text'], accent2, 0.18)))
        p.drawEllipse(QPointF(cx, cy), r, r)
        if hour >= 18 or hour < 6:
            p.setBrush(QColor(mix(pal['panel'], accent, .13)))
            p.drawEllipse(QPointF(cx + r * 0.42, cy - r * 0.22), r * 0.9, r * 0.9)
        # Keep the text side calm and readable.
        veil = QLinearGradient(0, 0, w, 0)
        veil.setColorAt(0, _qcolor(pal['panel'], 235))
        veil.setColorAt(0.40, _qcolor(pal['panel'], 175))
        veil.setColorAt(0.68, _qcolor(pal['panel'], 0))
        p.fillRect(rect, QBrush(veil))
        p.setClipping(False)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(pal['border']), 1))
        p.drawPath(shape)
        if glow_enabled():
            p.setPen(QPen(_qcolor(accent, 110), 1))
            p.drawLine(QPointF(radius, 1.0), QPointF(w * 0.45, 1.0))
        p.end()


class NocturneChart(StudioGraph):
    """Hour-by-hour screen time: rounded gradient bars, the current hour highlighted."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(232)
        self.setMaximumHeight(272)

    @staticmethod
    def _hour_label(hour: int) -> str:
        return f"{12 if hour % 12 == 0 else hour % 12}{'a' if hour < 12 else 'p'}"

    def paintEvent(self, event):
        pal = active_palette()
        body_family = first_family(theme_fonts()[0])
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        plot = QRectF(self.rect()).adjusted(42, 26, -6, -26)
        if plot.width() < 80 or plot.height() < 40:
            p.end()
            return
        peak = max(1800.0, max(self.values) if self.values else 0.0)
        ymax = int(math.ceil(peak / 1800.0) * 1800)
        small = QFont(body_family, 8)
        p.setFont(small)
        for fraction in (0.0, 0.5, 1.0):
            y = plot.bottom() - fraction * plot.height()
            pen = QPen(QColor(pal['border']), 1)
            if fraction:
                pen.setStyle(Qt.DashLine)
            p.setPen(pen)
            p.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
            p.setPen(QColor(pal['faint']))
            p.drawText(QRectF(0, y - 9, 36, 18), Qt.AlignRight | Qt.AlignVCenter, f'{int(ymax * fraction / 60)}m')
        slot = plot.width() / 24
        bar_w = max(4.0, slot * 0.56)
        now_hour = dt.datetime.now().hour
        for hour, value in enumerate(self.values):
            x = plot.left() + hour * slot + (slot - bar_w) / 2
            p.setPen(Qt.NoPen)
            if value <= 0:
                p.setBrush(QColor(pal['surface3']))
                p.drawRoundedRect(QRectF(x, plot.bottom() - 3, bar_w, 3), 1.5, 1.5)
                continue
            bar_h = max(5.0, min(ymax, value) / ymax * plot.height())
            bar = QRectF(x, plot.bottom() - bar_h, bar_w, bar_h)
            fill = QLinearGradient(bar.topLeft(), bar.bottomLeft())
            strong = 255 if hour == now_hour else 200
            fill.setColorAt(0, _qcolor(pal['accent'], strong))
            fill.setColorAt(1, _qcolor(pal['accent2'] if glow_enabled() else pal['accent'], strong * 0.55))
            p.setBrush(QBrush(fill))
            radius = min(bar_w / 2, 6)
            p.drawRoundedRect(bar, radius, radius)
            if hour == now_hour:
                p.setPen(QColor(pal['text']))
                p.setFont(QFont(body_family, 8, QFont.DemiBold))
                p.drawText(QRectF(x - 20, bar.top() - 20, bar_w + 40, 16), Qt.AlignCenter, f'{max(1, round(value / 60))}m')
                p.setFont(small)
        p.setPen(QColor(pal['faint']))
        for hour in range(0, 24, 3):
            p.setPen(QColor(pal['accent'] if hour <= now_hour < hour + 3 else pal['faint']))
            p.drawText(QRectF(plot.left() + hour * slot - 10, plot.bottom() + 7, slot + 20, 16),
                       Qt.AlignHCenter | Qt.AlignTop, self._hour_label(hour))
        p.end()


class NocturneRing(QWidget):
    """Sidebar ring: today's screen time against your daily limit."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(180, 196)
        self.setMaximumHeight(206)
        self.seconds = 0.0
        self.cap = 4 * 3600.0
        self.caption = 'of a 4h day'

    def set_values(self, seconds: float, cap_seconds: float, caption: str) -> None:
        values = (float(seconds), max(60.0, float(cap_seconds)), caption)
        if values != (self.seconds, self.cap, self.caption):
            self.seconds, self.cap, self.caption = values
            self.update()

    def paintEvent(self, event):
        pal = active_palette()
        body, display, _ = theme_fonts()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        side = min(self.width() - 20, self.height() - 46)
        ring = QRectF((self.width() - side) / 2, 8, side, side)
        width = 10.0
        inner = ring.adjusted(width / 2, width / 2, -width / 2, -width / 2)
        track = QPen(QColor(pal['surface3']), width)
        track.setCapStyle(Qt.RoundCap)
        p.setPen(track)
        p.drawArc(inner, 0, 360 * 16)
        fraction = max(0.0, min(1.0, self.seconds / self.cap))
        if fraction > 0:
            if glow_enabled() and QConicalGradient is not None:
                grad = QConicalGradient(inner.center(), 90)
                grad.setColorAt(0, QColor(pal['accent']))
                grad.setColorAt(1, QColor(pal['accent2']))
                brush = QBrush(grad)
            else:
                brush = QBrush(QColor(pal['accent']))
            over = self.seconds >= self.cap
            pen = QPen(QBrush(QColor(pal['danger'])) if over else brush, width)
            pen.setCapStyle(Qt.RoundCap)
            p.setPen(pen)
            p.drawArc(inner, 90 * 16, -int(360 * 16 * fraction))
        p.setPen(QColor(pal['text']))
        p.setFont(QFont(first_family(display), 15, QFont.DemiBold))
        p.drawText(ring.adjusted(0, -10, 0, -10), Qt.AlignCenter, fmt_seconds(self.seconds).replace(' 00s', ''))
        p.setPen(QColor(pal['muted']))
        p.setFont(QFont(first_family(body), 8))
        p.drawText(ring.adjusted(0, 26, 0, 26), Qt.AlignCenter, 'screen time')
        p.drawText(QRectF(0, ring.bottom() + 8, self.width(), 18), Qt.AlignCenter, self.caption)
        p.end()


class NocturneBanner(QFrame):
    """Page header used at the top of each settings page."""
    def __init__(self, title, subtitle, symbol='✦', parent=None):
        super().__init__(parent)
        self.setObjectName('NocturneBanner')
        self.symbol = symbol
        self.setMinimumHeight(104)
        self.setMaximumHeight(120)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 20, 26, 18)
        layout.setSpacing(4)
        heading = QLabel(str(title).title() if str(title).isupper() else str(title))
        heading.setObjectName('NocturnePageTitle')
        sub = QLabel(subtitle)
        sub.setObjectName('StudioMuted')
        sub.setWordWrap(True)
        layout.addWidget(heading)
        layout.addWidget(sub)
        layout.addStretch(1)

    def paintEvent(self, event):
        pal = active_palette()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        w, h = float(self.width()), float(self.height())
        rect = QRectF(0.5, 0.5, w - 1, h - 1)
        radius = _corner_radius()
        shape = QPainterPath()
        shape.addRoundedRect(rect, radius, radius)
        p.setClipPath(shape)
        fill = QLinearGradient(rect.topLeft(), rect.topRight())
        fill.setColorAt(0, QColor(pal['panel']))
        fill.setColorAt(1, QColor(mix(pal['panel'], pal['accent'], .12)))
        p.fillRect(rect, QBrush(fill))
        glow = QRadialGradient(QPointF(w * 0.92, h * 0.2), h * 1.6)
        glow.setColorAt(0, _qcolor(pal['accent2'], 60 if glow_enabled() else 20))
        glow.setColorAt(1, _qcolor(pal['accent2'], 0))
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(glow))
        p.drawEllipse(QPointF(w * 0.92, h * 0.2), h * 1.6, h * 1.6)
        p.setPen(_qcolor(pal['text'], 34))
        p.setFont(QFont('Segoe UI Symbol', int(h * 0.42)))
        p.drawText(QRectF(w - h * 1.6, 0, h * 1.3, h), Qt.AlignCenter, self.symbol)
        p.setClipping(False)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(pal['border']), 1))
        p.drawPath(shape)
        p.end()


class PaletteSwatch(QPushButton):
    """Theme picker card: a miniature of the palette's background, card and accents."""
    def __init__(self, key: str, parent=None):
        super().__init__(parent)
        self.key = key
        self.setCheckable(True)
        self.setProperty('themeCard', True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(150, 100)
        self.setToolTip(THEME_PALETTES[key]['label'])

    def paintEvent(self, event):
        swatch = THEME_PALETTES[self.key]
        current = active_palette()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        outer = QRectF(self.rect()).adjusted(2, 2, -2, -2)
        p.setPen(QPen(QColor(current['accent'] if self.isChecked() else current['border']), 2 if self.isChecked() else 1))
        p.setBrush(QColor(swatch['background']))
        p.drawRoundedRect(outer, 12, 12)
        card = QRectF(outer.left() + 12, outer.top() + 12, outer.width() - 24, 34)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(swatch['panel']))
        p.drawRoundedRect(card, 7, 7)
        bar = QLinearGradient(card.topLeft(), card.topRight())
        bar.setColorAt(0, QColor(swatch['accent']))
        bar.setColorAt(1, QColor(swatch['accent2']))
        p.setBrush(QBrush(bar))
        p.drawRoundedRect(QRectF(card.left() + 9, card.top() + 9, card.width() * 0.55, 6), 3, 3)
        p.setBrush(QColor(swatch['muted']))
        p.drawRoundedRect(QRectF(card.left() + 9, card.top() + 21, card.width() * 0.35, 4), 2, 2)
        p.setPen(QColor(swatch['text']))
        p.setFont(QFont(first_family(theme_fonts()[0]), 9, QFont.DemiBold))
        p.drawText(QRectF(outer.left() + 12, outer.bottom() - 34, outer.width() - 24, 26),
                   Qt.AlignLeft | Qt.AlignVCenter, swatch['label'])
        if self.isChecked():
            p.setBrush(QColor(current['accent']))
            p.setPen(Qt.NoPen)
            p.drawEllipse(QPointF(outer.right() - 16, outer.bottom() - 21), 6, 6)
        p.end()


class NocturneFocusFenceWindow(ArcadeFocusFenceWindow):
    """The v8 look: dark palettes, aurora header, smooth page transitions.

    Built on the earlier layers, so every page, control and saved setting keeps
    working; this class changes how things look and move, not what they do.
    """
    SECTION_BANNER = NocturneBanner

    def __init__(self):
        self._page_anim = None
        set_active_palette(load_config().get('theme'), load_config().get('appearance'))
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.resize(1380, 900)
        self.setMinimumSize(1060, 720)
        self.apply_theme()

    # ------------------------------ helpers ------------------------------

    def _motion(self) -> bool:
        return not bool(self.cfg.get('appearance', {}).get('reduced_motion', False))

    def _card(self, title: str, kicker: str = '', action: Optional[Tuple[str, Any]] = None):
        card = QFrame(); card.setObjectName('ArcadeCard')
        lay = QVBoxLayout(card)
        lay.setContentsMargins(22, 18, 22, 20); lay.setSpacing(10)
        head = QHBoxLayout(); head.setSpacing(10)
        titles = QVBoxLayout(); titles.setSpacing(1)
        if kicker:
            k = QLabel(kicker.upper()); k.setObjectName('ArcadeKicker'); titles.addWidget(k)
        t = QLabel(title); t.setObjectName('ArcadeSectionHeading'); titles.addWidget(t)
        head.addLayout(titles, 1)
        if action:
            head.addWidget(self._arcade_button(action[0], action[1], True), 0)
        lay.addLayout(head)
        return card, lay

    def _stat(self, kicker: str, initial: str, caption: str):
        card = QFrame(); card.setObjectName('ArcadeCard')
        lay = QVBoxLayout(card)
        lay.setContentsMargins(22, 18, 22, 18); lay.setSpacing(4)
        k = QLabel(kicker.upper()); k.setObjectName('ArcadeKicker')
        value = QLabel(initial); value.setObjectName('ArcadeBigNumber')
        note = QLabel(caption); note.setObjectName('ArcadeSupport')
        lay.addWidget(k); lay.addWidget(value); lay.addWidget(note); lay.addStretch(1)
        card.setMinimumHeight(122)
        return card, value

    # ------------------------------ dashboard ------------------------------

    def build_dashboard(self):
        scroll, page, lay = self.scroll_page()
        lay.setSpacing(16)
        lay.setContentsMargins(28, 24, 28, 30)
        self.hero = NocturneHero()
        self.greeting = self.hero.title
        self.clock_label = self.hero.date
        lay.addWidget(self.hero)

        stats = QHBoxLayout(); stats.setSpacing(14)
        total, self.total_label = self._stat('Screen time', '0m', 'Active use today')
        brk, self.break_next_label = self._stat('Next break', '—', 'Counts only active time')
        session, self.session_status_label = self._stat('Focus session', 'Not running', 'Protected, timed work')
        for card in (total, brk, session):
            stats.addWidget(card, 1)
        lay.addLayout(stats)

        middle = QHBoxLayout(); middle.setSpacing(14)
        graph, gl = self._card('Activity', 'Today, by hour', ('Timeline  ›', lambda: self._go('Timeline')))
        self.usage_graph = NocturneChart()
        gl.addWidget(self.usage_graph)
        middle.addWidget(graph, 7)
        right = QVBoxLayout(); right.setSpacing(14)
        focus, fl = self._card('Focus session', 'Deep work')
        self.arcade_focus_note = QLabel('Start a timed session to protect your focus.')
        self.arcade_focus_note.setObjectName('ArcadeSupport'); self.arcade_focus_note.setWordWrap(True)
        fl.addWidget(self.arcade_focus_note)
        fl.addWidget(self._arcade_button('Start focus session', lambda: self.start_session_gui()))
        fl.addWidget(self._arcade_button('Session settings', lambda: self._go('Session'), True))
        right.addWidget(focus)
        breaks, bl = self._card('Breaks', 'Rest rhythm')
        self.arcade_break_status = QLabel('Your next break is scheduled.')
        self.arcade_break_status.setObjectName('ArcadeSupport'); self.arcade_break_status.setWordWrap(True)
        bl.addWidget(self.arcade_break_status)
        self.arcade_break_progress = QProgressBar(); self.arcade_break_progress.setRange(0, 100)
        self.arcade_break_progress.setTextVisible(False)
        bl.addWidget(self.arcade_break_progress)
        bl.addWidget(self._arcade_button('Break settings', lambda: self._go('Breaks'), True))
        right.addWidget(breaks)
        right.addStretch(1)
        middle.addLayout(right, 4)
        lay.addLayout(middle)

        bottom = QHBoxLayout(); bottom.setSpacing(14)
        used, ul = self._card('Most used', 'Apps and sites today')
        self.usage_rows = []; self.used_labels = []
        self.usage_icon_labels = []; self.usage_chip_labels = []
        for _ in range(5):
            row = QFrame(); row.setObjectName('ArcadeUsageRow')
            rv = QVBoxLayout(row); rv.setContentsMargins(0, 4, 0, 6); rv.setSpacing(6)
            top = QHBoxLayout(); top.setSpacing(10)
            icon_label = QLabel(); icon_label.setFixedSize(28, 28)
            name = QLabel('—'); name.setObjectName('ArcadeSupport')
            chip = QLabel(''); chip.setObjectName('ArcadeCategoryChip')
            duration = QLabel(''); duration.setObjectName('ArcadeSupport')
            top.addWidget(icon_label); top.addWidget(name, 1); top.addWidget(chip); top.addWidget(duration)
            self.usage_icon_labels.append(icon_label); self.usage_chip_labels.append(chip)
            bar = QProgressBar(); bar.setTextVisible(False); bar.setFixedHeight(6); bar.setRange(0, 100)
            rv.addLayout(top); rv.addWidget(bar)
            ul.addWidget(row)
            self.usage_rows.append((row, name, duration, bar)); self.used_labels.append(name)
        bottom.addWidget(used, 5)
        budgets, bu = self._card('Shared budgets', 'Pooled limits', ('Edit  ›', lambda: self._go('Budgets')))
        self.arcade_budget_rows = []
        for _ in range(3):
            wrap = QFrame(); wrap.setObjectName('ArcadeUsageRow')
            row = QVBoxLayout(wrap); row.setContentsMargins(0, 4, 0, 6); row.setSpacing(6)
            hdr = QHBoxLayout(); name = QLabel('—'); name.setObjectName('ArcadeSupport')
            amount = QLabel(''); amount.setObjectName('ArcadeSupport')
            hdr.addWidget(name, 1); hdr.addWidget(amount)
            progress = QProgressBar(); progress.setRange(0, 100); progress.setTextVisible(False); progress.setFixedHeight(6)
            row.addLayout(hdr); row.addWidget(progress); bu.addWidget(wrap)
            self.arcade_budget_rows.append((wrap, name, amount, progress))
        bu.addStretch(1)
        bottom.addWidget(budgets, 4)
        lay.addLayout(bottom)
        lay.addStretch(1)
        self.mini_toggle_btn = QPushButton()  # compatibility with the monitor GUI
        self.tabs.addTab(scroll, 'Dashboard')

    def update_dashboard(self, data):
        super().update_dashboard(data)
        cfg = self.monitor.cfg if self.monitor else self.cfg
        countdown, _ = next_break_countdown(cfg, self.usage, in_break=bool(self.monitor and self.monitor.break_block))
        if hasattr(self, 'arcade_break_status'):
            self.arcade_break_status.setText(countdown if cfg.get('breaks', {}).get('enabled', True)
                                             else 'Breaks are turned off.')
        ring = getattr(self, 'sidebar_ring', None)
        if ring is not None:
            total = float(ensure_today(self.usage).get('total_seconds', 0))
            ov = cfg.get('overuse', {})
            if ov.get('enabled', False):
                hours = float(ov.get('threshold_hours', 4.0))
                ring.set_values(total, hours * 3600, f'of your {hours:g}h limit')
            else:
                ring.set_values(total, 4 * 3600, 'of a 4h day')

    def refresh_clock(self):
        now = dt.datetime.now()
        greeting = ('Good morning' if 5 <= now.hour < 12 else 'Good afternoon' if now.hour < 17
                    else 'Good evening' if now.hour < 22 else 'Winding down')
        self.greeting.setText(greeting)
        if hasattr(self, 'hero') and hasattr(self.hero, 'eyebrow'):
            self.hero.eyebrow.setText(now.strftime('%A  ·  %B %d').upper().replace(' 0', ' '))
        self.clock_label.setText(now.strftime('%I:%M %p').lstrip('0'))

    # ------------------------------ navigation ------------------------------

    def _setup_navigation(self):
        super()._setup_navigation()
        sidebar = self.findChild(QFrame, 'SideBar')
        if sidebar:
            sidebar.setFixedWidth(236)
        for btn in self.nav_buttons.values():
            btn.setMinimumHeight(42)

    def _build_sidebar_footer(self, sl):
        self.sidebar_ring = NocturneRing()
        sl.addWidget(self.sidebar_ring)
        sl.addSpacing(10)

    def select_page(self, index):
        super().select_page(index)
        appearance = self.cfg.get('appearance', {}) if hasattr(self, 'cfg') else {}
        if (QGraphicsOpacityEffect is None or QPropertyAnimation is None or not hasattr(self, 'stack')
                or appearance.get('reduced_motion', False) or not appearance.get('page_transitions', True)):
            return
        page = self.stack.currentWidget()
        if page is None or not self.isVisible():
            return
        if self._page_anim is not None:
            self._page_anim.stop()
        effect = QGraphicsOpacityEffect(page)
        page.setGraphicsEffect(effect)
        anim = QPropertyAnimation(effect, b'opacity', self)
        anim.setDuration(200)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.setEasingCurve(QEasingCurve.OutCubic)
        # Remove the effect afterwards: a lingering opacity effect slows scrolling.
        anim.finished.connect(lambda pg=page: pg.setGraphicsEffect(None))
        self._page_anim = anim
        anim.start()

    # ------------------------------ theme ------------------------------

    def _set_app_stylesheet(self, css):
        # Earlier layers call this during apply_theme; only the v8 stylesheet is applied.
        pass

    def apply_theme(self):
        theme = self.cfg.get('theme', {})
        appearance = self.cfg.get('appearance', {})
        set_active_palette(theme, appearance)
        super().apply_theme()
        PixelFocusFenceWindow._set_app_stylesheet(self, nocturne_stylesheet(theme, appearance))
        motion = self._motion()
        if hasattr(self, 'hero'):
            self.hero.set_motion_enabled(bool(appearance.get('cat_animation_enabled', True)) and motion)
        for canvas in self.findChildren(PixelCanvas):
            canvas.set_pixel_background(False)
        if WheelTimeSpinBox is not QSpinBox:
            for field in self.findChildren(WheelTimeSpinBox):
                if hasattr(field, 'refresh_style'):
                    field.refresh_style()
        if getattr(self, '_polished_hover', None) is not None:
            self._polished_hover.motion = motion
        for widget in self.findChildren(QWidget):
            widget.update()  # painted controls pick up the new palette
        if getattr(self, 'monitor', None) is not None:
            self.monitor._last_theme_signature = None  # re-sync popups on the next tick

    def build_theme_page(self):
        scroll, page, ly = self.scroll_page()
        ly.setSpacing(16)
        ly.addWidget(NocturneBanner('Appearance', 'Themes, typography and motion. Every theme is dark, '
                                    'with light text and colour accents.', '✧'))
        a = self.cfg.get('appearance', {})

        themes, tl = self._settings_card('Theme', 'Pick a palette. Colours apply instantly to every screen and popup.')
        grid = QGridLayout(); grid.setHorizontalSpacing(12); grid.setVerticalSpacing(12)
        self.theme_swatches = {}
        for i, key in enumerate(THEME_PALETTES):
            swatch = PaletteSwatch(key)
            swatch.clicked.connect(lambda checked=False, k=key: self.select_preset(k))
            grid.addWidget(swatch, i // 4, i % 4)
            self.theme_swatches[key] = swatch
        tl.addLayout(grid)
        ly.addWidget(themes)

        custom, cl = self._settings_card('Custom colours', 'Fine-tune any palette with #RRGGBB values. '
                                         'Very bright backgrounds are darkened automatically.')
        g = QGridLayout(); g.setHorizontalSpacing(12); g.setVerticalSpacing(10)
        self.theme_inputs = {}
        fields = [('accent', 'Accent'), ('accent2', 'Second accent'), ('background', 'Background'),
                  ('panel', 'Cards'), ('text', 'Text')]
        for i, (key, label) in enumerate(fields):
            box = QLineEdit(); box.setMaxLength(7)
            pick = QPushButton('Pick')
            pick.clicked.connect(lambda checked=False, k=key: self.pick_theme_color(k))
            self.theme_inputs[key] = box
            g.addWidget(QLabel(label), i, 0); g.addWidget(box, i, 1); g.addWidget(pick, i, 2)
        self.theme_opacity = QSpinBox(); self.theme_opacity.setRange(35, 100); self.theme_opacity.setSuffix('%')
        g.addWidget(QLabel('Card opacity'), len(fields), 0); g.addWidget(self.theme_opacity, len(fields), 1)
        cl.addLayout(g)
        buttons = QHBoxLayout()
        save = self._arcade_button('Apply colours', self.save_theme)
        restore = self._arcade_button('Restore default theme', self.restore_default_colors, True)
        buttons.addWidget(save); buttons.addWidget(restore); buttons.addStretch(1)
        cl.addLayout(buttons)
        ly.addWidget(custom)

        type_card, tyl = self._settings_card('Typography and layout')
        self.pixel_font_choice = QComboBox()
        self.pixel_font_choice.addItems([label for label, *_ in FONT_STYLES.values()])
        self.corner_choice = QComboBox()
        self.corner_choice.addItems([label for label, _ in CORNER_STYLES.values()])
        self.pixel_borders = QSpinBox(); self.pixel_borders.setRange(1, 3); self.pixel_borders.setSuffix(' px')
        self.pixel_widget_scale = QSpinBox(); self.pixel_widget_scale.setRange(70, 150); self.pixel_widget_scale.setSuffix('%')
        self.pixel_compact = SwitchControl('Compact spacing')
        tyl.addWidget(self._labeled_row('Font', self.pixel_font_choice, 'Modern (Segoe UI Variable), Geometric (Bahnschrift) or Mono (Cascadia Code).'))
        tyl.addWidget(self._labeled_row('Corners', self.corner_choice))
        tyl.addWidget(self._labeled_row('Outline width', self.pixel_borders))
        tyl.addWidget(self._labeled_row('Floating timer size', self.pixel_widget_scale))
        tyl.addWidget(self._switch_row(self.pixel_compact))
        ly.addWidget(type_card)

        motion, ml = self._settings_card('Motion and effects')
        self.pixel_cat_animation = SwitchControl('Animated dashboard header')
        self.motion_transitions = SwitchControl('Fade between pages')
        self.motion_glow = SwitchControl('Gradients and glow')
        self.motion_reduced = SwitchControl('Reduce all motion')
        for switch in (self.pixel_cat_animation, self.motion_transitions, self.motion_glow, self.motion_reduced):
            ml.addWidget(self._switch_row(switch))
        apply_row = QHBoxLayout()
        apply_row.addWidget(self._arcade_button('Save appearance', self.save_pixel_options)); apply_row.addStretch(1)
        ml.addLayout(apply_row)
        ly.addWidget(motion)

        wall, wl = self._settings_card('Desktop wallpaper', 'Optional: sets the night-city artwork as your Windows '
                                       'wallpaper. Turning it off restores your previous wallpaper.')
        self.theme_app_pixel = SwitchControl('Pixel background inside FocusFence')
        self.theme_app_pixel.hide()  # retired in v8; kept so older settings still load
        self.theme_wallpaper = SwitchControl('Use the night-city wallpaper on my desktop')
        wl.addWidget(self._switch_row(self.theme_wallpaper))
        wall_row = QHBoxLayout()
        wall_row.addWidget(self._arcade_button('Apply wallpaper setting', self.save_background_choices, True)); wall_row.addStretch(1)
        wl.addLayout(wall_row)
        ly.addWidget(wall)

        self.theme_status = QLabel(''); self.theme_status.setObjectName('ArcadeSupport')
        ly.addWidget(self.theme_status)
        ly.addStretch(1)
        self.fill_theme_controls()
        return scroll

    def fill_theme_controls(self):
        super().fill_theme_controls()
        a = self.cfg.get('appearance', {})
        if hasattr(self, 'corner_choice'):
            self.pixel_font_choice.setCurrentText(FONT_STYLES.get(a.get('font_style', 'modern'), FONT_STYLES['modern'])[0])
            self.corner_choice.setCurrentText(CORNER_STYLES.get(a.get('corner_style', 'round'), CORNER_STYLES['round'])[0])
            self.pixel_borders.setValue(max(1, min(3, int(a.get('border_width', 1) or 1))))
            self.pixel_widget_scale.setValue(int(a.get('widget_scale_percent', 100)))
            self.pixel_compact.setChecked(bool(a.get('compact_mode', False)))
            self.pixel_cat_animation.setChecked(bool(a.get('cat_animation_enabled', True)))
            self.motion_transitions.setChecked(bool(a.get('page_transitions', True)))
            self.motion_glow.setChecked(bool(a.get('glow_effects', True)))
            self.motion_reduced.setChecked(bool(a.get('reduced_motion', False)))
        for swatch in getattr(self, 'theme_swatches', {}).values():
            swatch.update()

    def select_preset(self, key):
        if self.locked_settings():
            QMessageBox.warning(self, 'Locked', 'Appearance settings are locked while protection is active.')
            return
        palette = THEME_PALETTES[key]
        for field, box in self.theme_inputs.items():
            if field in palette:
                box.setText(palette[field])
        self.cfg.setdefault('theme', {})['preset'] = key
        self.cfg['theme']['muted'] = palette['muted']
        self.save_theme()

    def save_pixel_options(self):
        if self.locked_settings():
            return
        options = self.cfg.setdefault('appearance', {})
        by_label = {label: key for key, (label, *_rest) in FONT_STYLES.items()}
        corners = {label: key for key, (label, _r) in CORNER_STYLES.items()}
        options['font_style'] = by_label.get(self.pixel_font_choice.currentText(), options.get('font_style', 'modern'))
        options['corner_style'] = corners.get(self.corner_choice.currentText(), options.get('corner_style', 'round'))
        options['border_width'] = self.pixel_borders.value() or 1
        options['widget_scale_percent'] = self.pixel_widget_scale.value() or 100
        options['compact_mode'] = self.pixel_compact.isChecked()
        options['cat_animation_enabled'] = self.pixel_cat_animation.isChecked()
        options['page_transitions'] = self.motion_transitions.isChecked()
        options['glow_effects'] = self.motion_glow.isChecked()
        options['reduced_motion'] = self.motion_reduced.isChecked()
        options['animations'] = not options['reduced_motion']
        save_config(self.cfg)
        self.apply_theme()
        if self.monitor and self.monitor.mini_timer:
            self.monitor.mini_timer.apply_theme(self.cfg)
        self.theme_status.setText('Appearance saved.')


FocusFenceWindow = NocturneFocusFenceWindow
# Popups created before the first theme sync use the v8 default look.
WINDOWS_QSS = nocturne_stylesheet(DEFAULT_CONFIG['theme'], DEFAULT_CONFIG['appearance'])


# ----------------------------- Command-line entry points -----------------------------

def require_qt() -> None:
    if not QT_AVAILABLE:
        print("FocusFence needs PySide6 for its window and monitor.\n"
              "Run install.bat, or: py -m pip install -r requirements.txt", file=sys.stderr)
        sys.exit(2)


def init() -> None:
    cfg = load_config(); usage = load_usage()
    save_config(cfg); save_usage(usage)
    print(f"Initialized FocusFence at {CONFIG_DIR}")


def gui() -> None:
    require_qt()
    init()
    app = QApplication(sys.argv)
    win = FocusFenceWindow()
    win.show()
    def write_gui_heartbeat():
        try:
            CONFIG_DIR.mkdir(parents=True,exist_ok=True)
            GUI_ACTIVE_PATH.write_text(json.dumps({'pid':os.getpid(), 'ts':time.time()}),encoding='utf-8')
        except OSError:
            pass
    write_gui_heartbeat()
    gui_heartbeat=QTimer(win)
    gui_heartbeat.timeout.connect(write_gui_heartbeat)
    gui_heartbeat.start(2000)
    def remove_gui_heartbeat():
        try:
            data=json.loads(GUI_ACTIVE_PATH.read_text(encoding='utf-8'))
            if data.get('pid')==os.getpid(): GUI_ACTIVE_PATH.unlink()
        except (OSError,ValueError,TypeError): pass
    app.aboutToQuit.connect(remove_gui_heartbeat)
    sys.exit(app.exec())


def monitor() -> None:
    require_qt()
    init()
    app = QApplication(sys.argv)
    # The mini timer may be the only visible window in background mode.
    # Hiding it (or ending a break overlay) must NOT stop the monitor.
    app.setQuitOnLastWindowClosed(False)
    m = Monitor(headless=True)
    # Keep the event loop and monitor alive even with no visible windows.
    sys.exit(app.exec())


def pythonw_path() -> str:
    exe = sys.executable
    if exe.lower().endswith("python.exe"):
        candidate = exe[:-10] + "pythonw.exe"
        if Path(candidate).exists():
            return candidate
    return exe


def pid_alive(pid: int) -> bool:
    if psutil is not None:
        try:
            return psutil.pid_exists(pid) and psutil.Process(pid).is_running()
        except Exception:
            return False
    try:
        os.kill(pid, 0)
        return True
    except Exception:
        return False


def start_background(silent: bool = False) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    if PID_PATH.exists():
        try:
            pid = int(PID_PATH.read_text().strip())
            if pid_alive(pid):
                if not silent: print(f"Background monitor already running: PID {pid}")
                return
        except Exception:
            pass
    exe = pythonw_path()
    args = [exe, str(Path(__file__).resolve()), "monitor"]
    p = subprocess.Popen(args, creationflags=subprocess.CREATE_NO_WINDOW if IS_WINDOWS and hasattr(subprocess, "CREATE_NO_WINDOW") else 0)
    PID_PATH.write_text(str(p.pid), encoding="utf-8")
    if not silent: print(f"Started background monitor: PID {p.pid}")


def stop_background(silent: bool = False) -> None:
    if not PID_PATH.exists():
        if not silent: print("No background monitor PID file.")
        return
    try:
        pid = int(PID_PATH.read_text().strip())
        if psutil is not None and pid_alive(pid):
            psutil.Process(pid).terminate()
        elif IS_WINDOWS:
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try: PID_PATH.unlink()
        except Exception: pass
        if not silent: print("Stopped background monitor.")
    except Exception as e:
        if not silent: print(f"Could not stop background monitor: {e}")


def diagnose() -> None:
    cfg = load_config(); usage = load_usage(); day = ensure_today(usage); active = detect_active_window()
    website = matched_website(cfg, active.title, active.app_key) if not active.error else None
    pause, reason = should_pause_tracking(cfg, active, 1)
    print(f"FocusFence {APP_VERSION}")
    print(f"Config: {CONFIG_PATH}")
    print(f"Usage: {USAGE_PATH}")
    print(f"pywin32 loaded: {win32gui is not None}")
    print(f"psutil loaded: {psutil is not None}")
    print(f"pyautogui loaded: {pyautogui is not None}")
    print(f"Active error: {active.error or 'none'}")
    print(f"Active process: {active.process_name}")
    print(f"Active title: {active.title}")
    print(f"Active rect: {active.rect}")
    print(f"Matched website (title fallback): {website[0] if website else 'none'}")
    print(f"Browser extension URL bridge enabled: {cfg.get('browser_bridge',{}).get('enabled',False)}")
    port = int(cfg.get('browser_bridge', {}).get('port', 43847))
    print(f"Browser extension endpoint: 127.0.0.1:{port} (requires a running monitor and a paired extension)")
    print(f"Idle seconds: {idle_seconds():.1f}")
    print(f"Pause tracking: {pause} {reason}")
    print(f"Total today: {fmt_seconds(day.get('total_seconds', 0))}")


def export_csv() -> None:
    import csv
    usage = load_usage()
    out = CONFIG_DIR / f"focusfence_usage_{today_key()}.csv"
    day = ensure_today(usage)
    with out.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["type", "name", "seconds", "pretty"])
        writer.writerow(["total", "all", day.get("total_seconds", 0), fmt_seconds(day.get("total_seconds", 0))])
        for k, v in sorted(day.get("apps", {}).items(), key=lambda x: -x[1]): writer.writerow(["app", k, v, fmt_seconds(v)])
        for k, v in sorted(day.get("websites", {}).items(), key=lambda x: -x[1]): writer.writerow(["website", k, v, fmt_seconds(v)])
    print(out)


def close_break_command() -> None:
    write_command("close_break")
    print("Asked the monitor to close the current break. It closes within a second if FocusFence is running.")


COMMANDS: Dict[str, Tuple[str, Any]] = {
    "gui": ("Open the FocusFence window (default)", gui),
    "monitor": ("Run the tracker without a window", monitor),
    "init": ("Create the settings folder and default config", init),
    "start-background": ("Start the hidden background monitor", lambda: start_background(False)),
    "stop-background": ("Stop the hidden background monitor", lambda: stop_background(False)),
    "diagnose": ("Print environment and active-window diagnostics", diagnose),
    "reset-today": ("Clear today's tracked usage",
                    lambda: (reset_today(), print("Today's usage has been reset."))),
    "restore-access": ("Clear overrides, downtime and the screen-time hard cap",
                       lambda: (restore_access(), print("Access restored."))),
    "safe-mode": ("Pause all blocking and breaks for one hour",
                  lambda: (enable_safe_mode(60), print("Safe mode is on for one hour. Blocking and breaks are paused."))),
    "backup-now": ("Back up settings and usage history",
                   lambda: print(make_backup(CONFIG_PATH, USAGE_PATH, CONFIG_DIR / "backups"))),
    "export-csv": ("Export today's usage to a CSV file", export_csv),
    "close-break": ("Close the break screen that is showing now", close_break_command),
    "disable-breaks-today": ("Turn off breaks until midnight",
                             lambda: (disable_breaks_today_command(), print("Breaks are off for the rest of today."))),
    "breaks-off": ("Turn break reminders off", lambda: (set_breaks_enabled(False), print("Break reminders are off."))),
    "breaks-on": ("Turn break reminders on", lambda: (set_breaks_enabled(True), print("Break reminders are on."))),
}


def main() -> None:
    parser = argparse.ArgumentParser(prog="focusfence", description=f"{APP_NAME} {APP_VERSION}: screen-time tracking, blocking and breaks for Windows.")
    sub = parser.add_subparsers(dest="cmd", metavar="command")
    for name, (help_text, _) in COMMANDS.items():
        sub.add_parser(name, help=help_text)
    args = parser.parse_args()
    COMMANDS[args.cmd or "gui"][1]()


if __name__ == "__main__":
    main()