"""FocusFence arcade tile visuals.

Bundled pixel artwork; no online requests, font downloads, gradients, or shadows.
The Qt-only delegate is optional so pure data checks work without Windows/Qt.
"""
from __future__ import annotations

from pathlib import Path

ASSETS = Path(__file__).resolve().parent / 'assets' / 'brand_pixels'

# Matching is ordered from specific identifiers to general application families.
BRANDS = (
    ('youtube',       'youtube',    'Video',    '#FF5C58'),
    ('netflix',       'netflix',    'Video',    '#F45B67'),
    ('twitch',        'twitch',     'Video',    '#B78AFF'),
    ('discord',       'discord',    'Social',   '#9091FF'),
    ('reddit',        'reddit',     'Social',   '#FF9257'),
    ('instagram',     'instagram',  'Social',   '#FF8CC8'),
    ('tiktok',        'tiktok',     'Social',   '#5DE6DE'),
    ('twitter',       'x',          'Social',   '#D7E3F4'),
    ('x.com',         'x',          'Social',   '#D7E3F4'),
    ('spotify',       'spotify',    'Music',    '#5BEA98'),
    ('steam',         'steam',      'Gaming',   '#8FC5FF'),
    ('minecraft',     'minecraft',  'Gaming',   '#93DF73'),
    ('roblox',        'roblox',     'Gaming',   '#E1E7F2'),
    ('chrome',        'chrome',     'Browser',  '#78D9FF'),
    ('msedge',        'edge',       'Browser',  '#70E4CE'),
    ('edge',          'edge',       'Browser',  '#70E4CE'),
    ('firefox',       'firefox',    'Browser',  '#FFA475'),
    ('brave',         'brave',      'Browser',  '#FFB06C'),
    ('visual studio', 'vscode',     'Coding',   '#7DBAFF'),
    ('code.exe',      'vscode',     'Coding',   '#7DBAFF'),
    ('vscode',        'vscode',     'Coding',   '#7DBAFF'),
    ('python',        'python',     'Coding',   '#FFE082'),
    ('github',        'github',     'Coding',   '#DBE1F2'),
    ('terminal',      'terminal',   'Coding',   '#9CE6BB'),
    ('powershell',    'terminal',   'Coding',   '#9CE6BB'),
    ('word',          'word',       'Work',     '#86B6FF'),
    ('excel',         'excel',      'Work',     '#83DCB5'),
    ('powerpoint',    'powerpoint', 'Work',     '#FFAD89'),
    ('notion',        'notion',     'Work',     '#E5EAF5'),
    ('slack',         'slack',      'Work',     '#BBA0FA'),
    ('teams',         'teams',      'Work',     '#A2A2FF'),
    ('zoom',          'zoom',       'Work',     '#8BB9FF'),
    ('google docs',   'docs',       'Study',    '#91C4FF'),
    ('docs.google',   'docs',       'Study',    '#91C4FF'),
    ('drive.google',  'drive',      'Study',    '#9CE6BB'),
    ('chatgpt',       'chatgpt',    'Study',    '#8BEACD'),
    ('gemini',        'gemini',     'Study',    '#A7B8FF'),
    ('amazon',        'amazon',     'Shopping', '#FFD18B'),
    ('news',          'news',       'Reading',  '#FFD18B'),
)
CATEGORY_COLORS = {
    'Video': '#FF7772', 'Social': '#AD9AFF', 'Music': '#5BEA98',
    'Gaming': '#A7D57E', 'Browser': '#7DCFFF', 'Coding': '#86BDFF',
    'Work': '#C19DFF', 'Study': '#82DEC8', 'Shopping': '#FFD18B',
    'Reading': '#EBC18A', 'General': '#AAB6DC',
}


def brand_profile(key):
    """Deterministic brand/icon lookup, accepts a domain or a process name."""
    k = str(key or '').strip().lower()
    for needle, slug, category, color in BRANDS:
        if needle in k:
            return {'slug': slug, 'category': category, 'color': color}
    for needle, category in [('game', 'Gaming'), ('music','Music'), ('browser','Browser'),
                             ('code','Coding'), ('school','Study')]:
        if needle in k:
            return {'slug': 'generic', 'category': category,
                    'color': CATEGORY_COLORS[category]}
    return {'slug': 'generic', 'category': 'General', 'color': CATEGORY_COLORS['General']}


def compact_name(text):
    name = str(text or '').strip()
    if not name:
        return 'UNKNOWN'
    if name.lower().endswith('.exe'):
        name = name[:-4]
    return name.replace('_', ' ').replace('-', ' ').upper()


def duration_label(seconds):
    try:
        seconds = max(0, float(seconds))
    except (ValueError, TypeError):
        seconds = 0
    if seconds < 60:
        return 'under 1 min' if seconds else '0 min'
    minutes = int(seconds / 60 + .5)
    if minutes >= 60:
        hours, mins = divmod(minutes, 60)
        return f'{hours}h {mins}m' if mins else f'{hours}h'
    return f'{minutes} min'


def coalesce_history(items, gap_seconds=300, min_seconds=20):
    """Join same-target visits within a short gap, even if other apps intervene.

    Session ends only once the target has been absent for > gap_seconds.
    The gap itself NEVER adds to active usage. Different websites are distinct.
    Keeps source order deterministic and preserves the first/last time range.
    """
    def valid(item):
        try:
            return float(item.get('start', 0) or 0), float(item.get('seconds', 0) or 0)
        except (ValueError, TypeError, OverflowError):
            return 0, 0

    ordered = sorted(items, key=lambda x: valid(x)[0])
    sessions = []
    latest_by_target = {}
    for item in ordered:
        start, seconds = valid(item)
        if seconds <= 0 or not (-1e12 < start < 1e12):
            continue
        seconds = max(0, seconds)
        app = str(item.get('app', '') or '')
        site = str(item.get('site', '') or '')
        kind = 'Website' if site else 'App'
        title = site or app or 'Unknown'
        identity = (kind, title.lower())
        end = start + seconds
        last = latest_by_target.get(identity)
        if last is not None and -2 <= start - last['last_active_end'] <= gap_seconds:
            # A genuine second usage segment, not a silent gap.
            last['seconds'] += seconds
            last['end'] = max(last['end'], end)
            last['last_active_end'] = max(last['last_active_end'], end)
        else:
            last = {'title': title, 'kind': kind, 'start': start, 'end': end,
                    'last_active_end': end, 'seconds': seconds, 'app': app, 'site': site}
            sessions.append(last)
        latest_by_target[identity] = last
    result = [{k: v for k, v in row.items() if k != 'last_active_end'}
              for row in sessions if row['seconds'] >= min_seconds]
    # Most recently used sessions appear first in the reversed Timeline list.
    result.sort(key=lambda row: (row['end'], row['start']))
    return result


try:
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPixmap
    from PySide6.QtWidgets import QStyledItemDelegate, QStyle
    from focusfence_theme import active as palette
except ImportError:
    QStyledItemDelegate = None


if QStyledItemDelegate is not None:
    class PixelTileDelegate(QStyledItemDelegate):
        """Paints complete rounded tiles behind existing editable/selected Qt rows.

        The underlying QTableWidget stays intact; double-click editing, selection,
        and original data roles are untouched. Colours come from the active palette.
        """
        def __init__(self, kind='rule', parent=None, accent='#AD86FF'):
            super().__init__(parent)
            self.kind = kind
            self.accent = accent
            self._pixmaps = {}

        def _sprite(self, slug):
            if slug not in self._pixmaps:
                path = ASSETS / (slug + '.png')
                if not path.is_file():
                    path = ASSETS / 'generic.png'
                self._pixmaps[slug] = QPixmap(str(path))
            return self._pixmaps[slug]

        def paint(self, painter, option, index):
            table = option.widget
            if table is not None and not hasattr(table, 'columnViewportPosition'):
                table = table.parent() if hasattr(table, 'parent') else None
            if table is None or not hasattr(table, 'columnViewportPosition'):
                super().paint(painter, option, index)
                return
            row, col = index.row(), index.column()
            model = index.model()
            key = model.index(row, 0).data(Qt.UserRole) or ''
            meta = brand_profile(key)
            color = QColor(meta['color'])
            category = meta['category']
            selected = bool(option.state & QStyle.State_Selected)
            row_start = table.columnViewportPosition(0)
            row_width = sum(table.columnWidth(c) for c in range(model.columnCount()))
            outer = QRectF(row_start + 7, option.rect.y() + 4,
                           max(10, row_width - 14), max(24, option.rect.height()-8))
            painter.save()
            painter.setClipRect(option.rect)
            painter.setRenderHint(QPainter.Antialiasing, True)
            painter.setRenderHint(QPainter.SmoothPixmapTransform, False)
            pal = palette()
            tint = QColor(color)
            tint.setAlpha(18)
            hovered = bool(option.state & QStyle.State_MouseOver)
            base = QColor(pal['surface2'] if hovered else pal['panel'])
            painter.setPen(QPen(QColor(self.accent) if selected else QColor(pal['border_strong'] if hovered else pal['border']), 1.2))
            painter.setBrush(base)
            painter.drawRoundedRect(outer, 14, 14)
            inner = QRectF(outer.x()+1, outer.y()+1, outer.width()-2, outer.height()-2)
            painter.setPen(Qt.NoPen)
            painter.setBrush(tint)
            painter.drawRoundedRect(inner, 13, 13)
            painter.setBrush(color)
            painter.drawRoundedRect(QRectF(outer.x()+1, outer.y()+18, 3, outer.height()-36), 1.5, 1.5)

            cell = option.rect
            first = (col == 0)
            final = (col == model.columnCount()-1)
            if self.kind == 'timeline':
                if first:
                    self._draw_icon(painter, QRectF(cell.x()+8, cell.y()+10, cell.width()-15, cell.height()-20), meta)
                elif col == 1:
                    title, sub = self._split(model.index(row, 1).data(Qt.DisplayRole))
                    self._draw_text(painter, cell, title, sub, meta, include_chip=True, left_pad=12)
                elif final:
                    self._draw_limit(painter, cell, model.index(row, 2).data(Qt.DisplayRole), color)
            else:
                if first:
                    self._draw_icon(painter, QRectF(cell.x()+17, cell.y()+13, 43, cell.height()-26), meta)
                    title, sub = self._split(model.index(row, 0).data(Qt.DisplayRole))
                    self._draw_text(painter, cell, title, sub, meta, include_chip=True, left_pad=70)
                elif final:
                    self._draw_limit(painter, cell, model.index(row, col).data(Qt.DisplayRole), color)
            painter.restore()

        @staticmethod
        def _split(value):
            lines = str(value or '').split('\n', 1)
            return (lines[0].strip().split('  ', 1)[-1],
                    lines[1].strip() if len(lines) > 1 else '')

        def _draw_icon(self, painter, rect, meta):
            x = rect.x() + (rect.width()-38)/2
            y = rect.y() + (rect.height()-38)/2
            box = QRectF(x, y, 38, 38)
            painter.setPen(Qt.NoPen)
            bg = QColor(meta['color']); bg.setAlpha(40)
            painter.setBrush(bg)
            painter.drawRoundedRect(box, 11, 11)
            pix = self._sprite(meta['slug'])
            if not pix.isNull():
                target = QRectF(box.x()+5, box.y()+5, 28, 28)
                painter.drawPixmap(target, pix, QRectF(pix.rect()))

        def _draw_text(self, painter, rect, title, subtitle, meta, include_chip=True, left_pad=12):
            x = rect.x()+left_pad
            usable = max(20, rect.width()-left_pad-12)
            pal = palette()
            title_font = QFont('Segoe UI Variable Display', 11)
            title_font.setWeight(QFont.DemiBold)
            painter.setFont(title_font)
            painter.setPen(QColor(pal['text']))
            metrics = painter.fontMetrics()
            painter.drawText(int(x), int(rect.y()+12), int(usable), 26,
                             Qt.AlignVCenter | Qt.AlignLeft,
                             metrics.elidedText(title, Qt.ElideRight, int(usable)))
            sub_font = QFont('Segoe UI', 9)
            painter.setFont(sub_font)
            painter.setPen(QColor(pal['muted']))
            subspace = usable - (96 if include_chip else 0)
            metrics = painter.fontMetrics()
            painter.drawText(int(x), int(rect.y()+42), int(max(20,subspace)), 19,
                             Qt.AlignVCenter | Qt.AlignLeft,
                             metrics.elidedText(subtitle, Qt.ElideRight, int(max(20,subspace))))
            if include_chip:
                chip_w = min(92, max(62, int(usable *.28)))
                chip = QRectF(rect.right()-chip_w-13, rect.y()+42, chip_w, 20)
                bg = QColor(meta['color']); bg.setAlpha(30)
                painter.setPen(Qt.NoPen)
                painter.setBrush(bg)
                painter.drawRoundedRect(chip, 8, 8)
                painter.setFont(QFont('Segoe UI', 8, QFont.DemiBold))
                painter.setPen(QColor(meta['color']))
                painter.drawText(chip, Qt.AlignCenter, meta['category'].upper())

        def _draw_limit(self, painter, rect, value, color):
            top = str(value or '').split('\n',1)[0].strip()
            pill = QRectF(rect.x()+5, rect.y()+17, max(10, rect.width()-17), max(22, rect.height()-34))
            pal = palette()
            painter.setBrush(QColor(pal['surface2']))
            painter.setPen(QPen(QColor(pal['border']), 1))
            painter.drawRoundedRect(pill, 10, 10)
            painter.setPen(QColor(pal['text']))
            painter.setFont(QFont('Segoe UI Variable Display', 11, QFont.DemiBold))
            painter.drawText(QRectF(pill.x(), pill.y()+3, pill.width(), 25), Qt.AlignCenter, top)
            painter.setPen(QColor(color))
            painter.setFont(QFont('Segoe UI', 7, QFont.Bold))
            painter.drawText(QRectF(pill.x(), pill.y()+27, pill.width(), 14), Qt.AlignCenter,
                             'ACTIVE' if self.kind == 'timeline' else 'DAILY LIMIT')

        def sizeHint(self, option, index):
            size = super().sizeHint(option, index)
            size.setHeight(91 if self.kind == 'timeline' else 88)
            return size
else:
    PixelTileDelegate = None
