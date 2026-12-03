"""FocusFence design system: dark colour palettes, fonts and shared helpers.

No Qt imports. The main window, popups, custom controls and the rule-tile painter
all read the same active palette, so a theme change restyles everything at once.
Every palette is dark: light colours are used only for text and small highlights.
"""
from __future__ import annotations

import colorsys
import re

# Saved theme keys per palette; 'panel' is the card surface colour.
THEME_PALETTES: dict[str, dict[str, str]] = {
    'violet':   {'label': 'Midnight', 'accent': '#8C7BFF', 'accent2': '#5CC8FF', 'background': '#0B0D1A',
                 'panel': '#141829', 'text': '#ECEEFA', 'muted': '#959CB8'},
    'aurora':   {'label': 'Aurora',   'accent': '#34D3A6', 'accent2': '#6E8BFF', 'background': '#071318',
                 'panel': '#0F1E24', 'text': '#E6F4F2', 'muted': '#8FB0AD'},
    'ocean':    {'label': 'Deep Sea', 'accent': '#3B9BFF', 'accent2': '#39E1D0', 'background': '#070F1C',
                 'panel': '#0E1A2D', 'text': '#E7EEF9', 'muted': '#8EA2C2'},
    'ember':    {'label': 'Ember',    'accent': '#FF7A45', 'accent2': '#FF4D7D', 'background': '#140C0D',
                 'panel': '#1E1415', 'text': '#F6ECE8', 'muted': '#B79C95'},
    'rose':     {'label': 'Rosewood', 'accent': '#FF6FAE', 'accent2': '#A783FF', 'background': '#140B14',
                 'panel': '#1F1420', 'text': '#F6EAF3', 'muted': '#B597AE'},
    'forest':   {'label': 'Forest',   'accent': '#5FD068', 'accent2': '#E3C15A', 'background': '#0A120D',
                 'panel': '#121D16', 'text': '#E9F3EA', 'muted': '#97AE9B'},
    'graphite': {'label': 'Graphite', 'accent': '#7AA2F7', 'accent2': '#BB9AF7', 'background': '#0E0F12',
                 'panel': '#17191E', 'text': '#ECEDF0', 'muted': '#9A9EA9'},
}
DEFAULT_PALETTE = 'violet'

# Older presets map onto the closest new palette when upgrading.
LEGACY_PRESETS = {'violet': 'violet', 'emerald': 'aurora', 'cyan': 'ocean', 'amber': 'ember',
                  'rose': 'rose', 'ice': 'graphite', 'dark_blue_green': 'aurora'}

FONT_STYLES = {
    # key: (label, body font, display font, number font)
    'modern':    ('Modern',    '"Segoe UI Variable Text", "Segoe UI"', '"Segoe UI Variable Display", "Segoe UI Semibold", "Segoe UI"', '"Segoe UI Variable Display", "Segoe UI Semibold"'),
    'geometric': ('Geometric', '"Segoe UI Variable Text", "Segoe UI"', '"Bahnschrift SemiBold", "Bahnschrift", "Segoe UI"', '"Bahnschrift SemiBold", "Bahnschrift"'),
    'mono':      ('Mono',      '"Segoe UI Variable Text", "Segoe UI"', '"Cascadia Code", "Consolas"', '"Cascadia Code", "Consolas"'),
}
CORNER_STYLES = {'round': ('Round', 16), 'soft': ('Soft', 10), 'square': ('Square', 4)}

_HEX = re.compile(r'#[0-9A-Fa-f]{6}')


def valid_hex(value) -> bool:
    return bool(_HEX.fullmatch(str(value or '')))


def rgb(value: str) -> tuple[int, int, int]:
    value = value.lstrip('#')
    return int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)


def to_hex(r: float, g: float, b: float) -> str:
    return '#%02X%02X%02X' % tuple(max(0, min(255, round(c))) for c in (r, g, b))


def mix(a: str, b: str, t: float) -> str:
    """Blend colour a toward b by t (0..1)."""
    ra, ga, ba = rgb(a)
    rb, gb, bb = rgb(b)
    return to_hex(ra + (rb - ra) * t, ga + (gb - ga) * t, ba + (bb - ba) * t)


def rgba(value: str, alpha: float) -> str:
    r, g, b = rgb(value)
    return f'rgba({r},{g},{b},{max(0, min(255, round(alpha * 255)))})'


def luminance(value: str) -> float:
    def channel(c):
        c /= 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = rgb(value)
    return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)


def shift_hue(value: str, degrees: float) -> str:
    r, g, b = (c / 255 for c in rgb(value))
    h, l, s = colorsys.rgb_to_hls(r, g, b)
    r, g, b = colorsys.hls_to_rgb((h + degrees / 360) % 1, l, s)
    return to_hex(r * 255, g * 255, b * 255)


def resolve_palette(theme: dict | None) -> dict[str, str]:
    """Full set of design tokens from a saved theme (missing or invalid keys fall back)."""
    theme = theme or {}
    base = THEME_PALETTES.get(str(theme.get('preset', '')), THEME_PALETTES[DEFAULT_PALETTE])

    def pick(key):
        value = theme.get(key)
        return value.upper() if valid_hex(value) else base[key]

    accent = pick('accent')
    accent2 = theme.get('accent2') if valid_hex(theme.get('accent2')) else (
        base['accent2'] if accent == base['accent'] else shift_hue(accent, -45))
    bg, panel, text, muted = pick('background'), pick('panel'), pick('text'), pick('muted')
    # Guard against an unreadable custom theme: the app background always stays dark.
    if luminance(bg) > 0.18:
        bg = mix(bg, '#000000', 0.8)
    if luminance(panel) > 0.22:
        panel = mix(panel, '#000000', 0.75)
    return {
        'accent': accent, 'accent2': accent2.upper(), 'background': bg, 'panel': panel,
        'surface2': mix(panel, text, 0.05), 'surface3': mix(panel, text, 0.09),
        'border': mix(panel, text, 0.11), 'border_strong': mix(panel, text, 0.2),
        'text': text, 'muted': muted, 'faint': mix(muted, panel, 0.45),
        'on_accent': '#0B0D16' if luminance(accent) > 0.36 else '#FFFFFF',
        'danger': '#FF6B7A', 'success': '#4FD69C', 'warning': '#FFC261',
    }


def upgrade_theme(theme: dict) -> bool:
    """One-time move to the v8 design. Returns True when the theme was changed."""
    if theme.get('design') == 'v8':
        return False
    preset = LEGACY_PRESETS.get(str(theme.get('preset', '')), None)
    if preset:
        palette = THEME_PALETTES[preset]
        theme.update({k: palette[k] for k in ('accent', 'accent2', 'background', 'panel', 'text', 'muted')})
        theme['preset'] = preset
    else:
        # A custom accent is kept; everything around it moves to the new dark base.
        keep = theme.get('accent') if valid_hex(theme.get('accent')) else None
        palette = THEME_PALETTES[DEFAULT_PALETTE]
        theme.update({k: palette[k] for k in ('accent', 'accent2', 'background', 'panel', 'text', 'muted')})
        if keep and luminance(keep) < 0.75:
            theme['accent'] = keep.upper()
            theme['accent2'] = shift_hue(keep, -45)
            theme['preset'] = 'custom'
        else:
            theme['preset'] = DEFAULT_PALETTE
    theme['glass_alpha'] = 100
    theme['app_pixel_background'] = False
    theme['design'] = 'v8'
    return True


# ------------------------------ active palette ------------------------------
# The window and the monitor call set_active() whenever the theme changes;
# painted widgets read active() at paint time.
_ACTIVE: dict[str, str] = resolve_palette({})
_APPEARANCE: dict = {}


def set_active(theme: dict | None, appearance: dict | None = None) -> dict[str, str]:
    global _ACTIVE, _APPEARANCE
    _ACTIVE = resolve_palette(theme)
    _APPEARANCE = dict(appearance or {})
    return _ACTIVE


def active() -> dict[str, str]:
    return _ACTIVE


def appearance() -> dict:
    return _APPEARANCE


def motion_enabled() -> bool:
    return not bool(_APPEARANCE.get('reduced_motion', False))


def glow_enabled() -> bool:
    return bool(_APPEARANCE.get('glow_effects', True))


def fonts(style: str | None = None) -> tuple[str, str, str]:
    """(body, display, numbers) CSS font stacks for an appearance font style."""
    key = style or _APPEARANCE.get('font_style', 'modern')
    _, body, display, numbers = FONT_STYLES.get(key, FONT_STYLES['modern'])
    return body, display, numbers


def first_family(stack: str) -> str:
    """First family from a CSS font stack, for QFont."""
    return stack.split(',')[0].strip().strip('"')
