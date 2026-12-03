"""Pure feature logic for FocusFence: site matching, timeline, budgets, backups,
and the loopback-only browser bridge.

No Qt imports, so everything here is testable on any platform.
"""
from __future__ import annotations
import datetime as dt
import json
import secrets
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

DOMAIN_ALIASES = {
    'youtube': ('youtube.com', 'youtu.be', 'youtube-nocookie.com'),
    'reddit': ('reddit.com', 'redd.it'),
    'facebook': ('facebook.com', 'fb.com'),
    'instagram': ('instagram.com',),
    'twitter': ('x.com', 'twitter.com'),
    'x': ('x.com', 'twitter.com'),
    'netflix': ('netflix.com',),
    'tiktok': ('tiktok.com',),
    'twitch': ('twitch.tv',),
    'discord': ('discord.com', 'discord.gg', 'discordapp.com'),
    'pinterest': ('pinterest.com',),
    'snapchat': ('snapchat.com',),
    'linkedin': ('linkedin.com',),
}

# Second-level labels used by country-code domains (bbc.co.uk, amazon.com.au).
_COUNTRY_SLDS = frozenset({'co', 'com', 'org', 'net', 'ac', 'gov', 'edu'})


def hostname_from_url(url: str) -> str:
    try:
        p = urllib.parse.urlsplit(url)
        return (p.hostname or '').lower().rstrip('.') if p.scheme in ('https', 'http') else ''
    except ValueError:
        return ''


def site_name(host: str) -> str:
    """Return the brand label of a hostname: www.bbc.co.uk -> bbc, m.youtube.com -> youtube."""
    labels = [part for part in host.lower().rstrip('.').split('.') if part]
    if len(labels) < 2:
        return labels[0] if labels else ''
    if len(labels) >= 3 and labels[-2] in _COUNTRY_SLDS and len(labels[-1]) == 2:
        return labels[-3]
    return labels[-2]


def hostname_matches(host: str, target: str) -> bool:
    """True when `host` belongs to the site named by `target`.

    `target` may be a domain (reddit.com, matches subdomains too), a known alias
    (youtube, twitter, discord) or a bare keyword (notion), which matches when it
    is the site's brand label (notion.so, www.notion.so) and never as a
    substring of an unrelated domain (mynotion.com, notion.so.attacker.net).
    """
    host = host.lower().rstrip('.')
    target = target.lower().strip().removeprefix('www.')
    if not host or not target:
        return False
    names = DOMAIN_ALIASES.get(target, (target,))
    if any(host == name or host.endswith('.' + name) for name in names if '.' in name):
        return True
    if target in DOMAIN_ALIASES or '.' in target:
        return False
    return site_name(host) == target


def find_site_rule(config: dict, url: str):
    host = hostname_from_url(url)
    if not host:
        return None
    rules = dict(config.get('websites', {}))
    for budget in config.get('budgets', {}).values():
        for name in budget.get('members', []):
            name = str(name).lower().strip()
            if name and not name.endswith('.exe'):
                rules.setdefault(name, {'limit_minutes': 0, 'action': 'redirect-tab'})
    for s in config.get('schedules', []):
        if s.get('kind') == 'website':
            rules.setdefault(str(s.get('target', '')).lower(), {'limit_minutes': 0, 'action': 'redirect-tab'})
    for target in config.get('downtime', {}).get('targets', []):
        if not str(target).lower().endswith('.exe'):
            rules.setdefault(str(target).lower(), {'limit_minutes': 0, 'action': 'redirect-tab'})
    matches = [(key, rule) for key, rule in rules.items() if hostname_matches(host, key)]
    return sorted(matches, key=lambda pair: len(pair[0]), reverse=True)[0] if matches else None


def append_timeline(day: dict, app: str, site: str, seconds: float, *, now: float | None = None) -> None:
    """Coalesce one-second ticks into contiguous intervals; never double-count sites."""
    if seconds <= 0:
        return
    now = time.time() if now is None else float(now)
    start = now - min(5., seconds)
    spans = day.setdefault('timeline', [])
    if spans and spans[-1]['app'] == app and spans[-1]['site'] == site and 0 <= start-spans[-1]['end'] <= 5:
        spans[-1]['end'] = now
        spans[-1]['seconds'] = round(float(spans[-1]['seconds']) + seconds, 2)
    else:
        spans.append({'start': start, 'end': now, 'app': app, 'site': site, 'seconds': round(seconds, 2)})
        if len(spans) > 3000:
            del spans[:len(spans)-3000]


def budget_usage_seconds(day: dict, members: list[str]) -> float:
    """Budget time for union of apps+websites: a browser tick should count once.

    Site usage is a subset of browser app usage; we use the timeline's disjoint
    intervals, not a naive sum of app and site aggregates.
    """
    members_set = {str(m).lower().strip() for m in members}
    return sum(float(p.get('seconds', 0)) for p in day.get('timeline', [])
               if str(p.get('app', '')).lower() in members_set or str(p.get('site', '')).lower() in members_set)


def budget_for_target(config: dict, app: str, site: str, day: dict):
    for name, rule in config.get('budgets', {}).items():
        if not rule.get('enabled', True):
            continue
        members = [str(x).lower().strip() for x in rule.get('members', [])]
        if app.lower() not in members and site.lower() not in members:
            continue
        limit = max(0., float(rule.get('limit_minutes', 0))) * 60
        if limit > 0 and budget_usage_seconds(day, members) >= limit:
            return name, rule
    return None


def generate_bridge_token() -> str:
    return secrets.token_urlsafe(32)


class BrowserBridge:
    """Optional local-only HTTP bridge. Never binds to an external interface.

    Browser extensions must present the per-install secret in a request header.
    The running monitor owns the mutable state; the bridge supplies a safe
    snapshot and returns a decision, without writing config files from threads.
    """
    def __init__(self, token: str, decision, port: int = 43847, challenge=None, confirm=None):
        self.token, self.decision, self.port = token, decision, port
        self.challenge, self.confirm = challenge, confirm
        self._pending = []
        self._guard = threading.Lock()
        self._activity: dict[str, dict] = {}
        self.server: ThreadingHTTPServer | None = None
        self.thread: threading.Thread | None = None

    def take_pending(self) -> list:
        with self._guard:
            items = list(self._pending)
            self._pending.clear()
            return items

    def recent(self, browser: str, max_age: float = 5.0) -> dict | None:
        with self._guard:
            item = self._activity.get(browser.lower())
            if item and time.monotonic() - item['seen'] <= max_age:
                return dict(item)
        return None

    def start(self) -> None:
        bridge = self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass
            def _send(self, code: int, obj: dict):
                raw = json.dumps(obj).encode('utf-8')
                self.send_response(code)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(raw)))
                # Extension host_permissions grant access; token still required.
                self.send_header('Access-Control-Allow-Origin', '*')
                self.send_header('Access-Control-Allow-Headers', 'Content-Type, X-FocusFence-Token')
                self.send_header('Access-Control-Allow-Methods', 'POST, OPTIONS')
                self.send_header('Cache-Control', 'no-store')
                self.end_headers()
                self.wfile.write(raw)
            def do_OPTIONS(self):
                self._send(200, {})
            def do_POST(self):
                if self.path not in {'/v1/activity','/v1/challenge','/v1/override'} or not secrets.compare_digest(self.headers.get('X-FocusFence-Token', ''), bridge.token):
                    self._send(403, {'error': 'pairing token invalid'})
                    return
                try:
                    size = int(self.headers.get('Content-Length', '0'))
                    if not (0 < size <= 8192):
                        raise ValueError('invalid length')
                    payload = json.loads(self.rfile.read(size))
                    if self.path == '/v1/challenge':
                        info = bridge.challenge(str(payload.get('site', ''))[:120]) if bridge.challenge else {}
                        self._send(200, info); return
                    if self.path == '/v1/override':
                        site = str(payload.get('site', ''))[:120]
                        typed = str(payload.get('typed', ''))[:4096]
                        pw = str(payload.get('password', ''))[:256]
                        ok = bool(bridge.confirm and bridge.confirm(site, typed, pw))
                        if ok:
                            with bridge._guard:
                                bridge._pending.append(site)
                        self._send(200, {'allowed':ok});return
                    url = str(payload.get('url', ''))[:4096]
                    browser = str(payload.get('browser', '')).lower()[:32]
                    if browser not in {'chrome.exe', 'msedge.exe', 'brave.exe', 'firefox.exe', 'opera.exe', 'vivaldi.exe'}:
                        raise ValueError('invalid browser type')
                    host = hostname_from_url(url)
                    if not host:
                        with bridge._guard:
                            bridge._activity.pop(browser, None)
                        self._send(200, {'blocked': False, 'reason': ''})
                        return
                    with bridge._guard:
                        bridge._activity[browser] = {'url': url, 'host': host, 'seen': time.monotonic(),
                                                     'playing': bool(payload.get('playing', False))}
                    result = bridge.decision(browser, url)
                    self._send(200, result)
                except (ValueError, TypeError, json.JSONDecodeError) as exc:
                    self._send(400, {'error': str(exc)})
        self.server = ThreadingHTTPServer(('127.0.0.1', self.port), Handler)
        self.server.daemon_threads = True
        self.thread = threading.Thread(target=self.server.serve_forever, name='FocusFenceBrowserBridge', daemon=True)
        self.thread.start()

    def stop(self) -> None:
        if self.server:
            self.server.shutdown()
            self.server.server_close()
            self.server = None


def make_backup(config_path: Path, usage_path: Path, backup_root: Path) -> Path:
    import shutil
    backup_root.mkdir(parents=True, exist_ok=True)
    stamp = dt.datetime.now().strftime('%Y%m%d_%H%M%S_%f')
    folder = backup_root / stamp
    folder.mkdir()
    for origin in (config_path, usage_path):
        if origin.exists():
            json.loads(origin.read_text(encoding='utf-8'))  # validate before copying
            shutil.copy2(origin, folder / origin.name)
    archives = config_path.parent / 'timeline_archive'
    if archives.is_dir():
        shutil.copytree(archives, folder / 'timeline_archive')
    return folder


def restore_backup(folder: Path, config_path: Path, usage_path: Path, backup_root: Path) -> None:
    """Restore ONLY files from a local backup directory beneath our backup root."""
    import os
    folder = folder.resolve()
    if folder.parent != backup_root.resolve():
        raise ValueError('Backup directory must be inside the FocusFence backups folder')
    pairs = [(folder / config_path.name, config_path), (folder / usage_path.name, usage_path)]
    for origin, _ in pairs:
        if origin.exists():
            json.loads(origin.read_text(encoding='utf-8'))
    if not any(src.exists() for src, _ in pairs):
        raise FileNotFoundError('No config or usage files in backup')
    for origin, target in pairs:
        if origin.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            temp = target.with_suffix('.restore-tmp')
            temp.write_bytes(origin.read_bytes())
            os.replace(temp, target)
    src_archive = folder / 'timeline_archive'
    if src_archive.is_dir():
        dst_archive = config_path.parent / 'timeline_archive'
        dst_archive.mkdir(parents=True, exist_ok=True)
        for item in src_archive.glob('????-??-??.json'):
            # These are data files, never executable content.
            json.loads(item.read_text(encoding='utf-8'))
            tmp = dst_archive / (item.name + '.tmp')
            tmp.write_bytes(item.read_bytes())
            os.replace(tmp, dst_archive / item.name)
