"""YouTube activity detection and one-per-visit reflection trigger, without Qt.

YouTube playback is a meaningful activity even without keyboard/mouse input.
The browser companion can report that video is playing; without it, a
foreground YouTube browser tab is considered active as a best-effort fallback.
"""
from __future__ import annotations

import time
import re
from urllib.parse import urlparse

BROWSER_NAMES = frozenset({
    'chrome.exe', 'msedge.exe', 'firefox.exe', 'brave.exe', 'opera.exe',
    'vivaldi.exe', 'chromium.exe',
})


def is_youtube_host(host: str) -> bool:
    host = str(host or '').lower().strip().rstrip('.')
    return host in {'youtube.com', 'www.youtube.com', 'm.youtube.com', 'music.youtube.com', 'youtu.be', 'www.youtu.be'} or host.endswith('.youtube.com')


def is_youtube_url(url: str) -> bool:
    try:
        parts = urlparse(str(url or ''))
        return parts.scheme in {'http', 'https'} and is_youtube_host(parts.hostname or '')
    except (ValueError, TypeError):
        return False


def youtube_page_open(process_name: str, title: str, extension_url: str | None = None) -> bool:
    """Only the active browser qualifies; arbitrary desktop windows do not."""
    if str(process_name or '').lower() not in BROWSER_NAMES:
        return False
    if extension_url:
        # An authenticated, recently active tab is more reliable than a title.
        return is_youtube_url(extension_url)
    # Fallback for installations without the companion browser extension.
    # Require a distinct YouTube page segment, not a Google search about it.
    return bool(re.search(r'(?:^|\s[-|—]\s)youtube(?:\s+music)?(?:\s[-|—]\s|$)',
                          str(title or '').lower()))


def youtube_is_watched(process_name: str, title: str, recent: dict | None) -> bool:
    """Playback signal beats title; if extension absent, use visible tab title."""
    recent = recent or {}
    url = str(recent.get('url', '') or '')
    if not youtube_page_open(process_name, title, url or None):
        return False
    if url:
        return bool(recent.get('playing', False))
    return True


def should_count_while_idle(pause_reason: str, *, youtube_watching: bool,
                            locked: bool, sleep_gap: bool) -> bool:
    return (youtube_watching and not locked and not sleep_gap
            and str(pause_reason).startswith('idle for '))


class YouTubeVisitGate:
    """Trigger once per visit; don't immediately re-trigger after 15 minutes.

    YouTube must be absent for `rearm_seconds` before a new visit can trigger.
    This avoids spurious browser-heartbeat gaps counting as leaving the site.
    """
    def __init__(self, rearm_seconds: float = 5.0):
        self.rearm_seconds = max(1.0, float(rearm_seconds))
        self.latched = False
        self.absent_since: float | None = None

    def observe(self, youtube_open: bool, *, now: float | None = None) -> bool:
        now = time.monotonic() if now is None else float(now)
        if youtube_open:
            self.absent_since = None
            if not self.latched:
                self.latched = True
                return True
            return False
        if not self.latched:
            return False
        if self.absent_since is None:
            self.absent_since = now
        elif now - self.absent_since >= self.rearm_seconds:
            self.latched = False
            self.absent_since = None
        return False
