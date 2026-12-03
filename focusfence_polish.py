"""FocusFence view controls: toggle switches, hover styling, the wheel time picker and rule dialogs.

Purely a view layer: saved config and enforcement stay in focusfence.py.
No drop shadows, third-party UI packages, network calls, or external fonts.
"""
from __future__ import annotations

import re
from focusfence_theme import active as palette, glow_enabled
from PySide6.QtCore import Qt, QPropertyAnimation, QEasingCurve, QVariantAnimation, QEvent, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPen, QLinearGradient
from PySide6.QtWidgets import (
    QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
    QListWidget, QScroller, QSpinBox, QVBoxLayout,
    QPushButton, QComboBox, QCheckBox, QWidget, QInputDialog,
)


def accent_color(theme=None):
    s = str((theme or {}).get('accent', palette()['accent']))
    return s if re.fullmatch(r'#[0-9A-Fa-f]{6}', s) else palette()['accent']


def blend(a, b, t):
    x, y = QColor(a), QColor(b)
    return QColor(round(x.red()+(y.red()-x.red())*t),
                  round(x.green()+(y.green()-x.green())*t),
                  round(x.blue()+(y.blue()-x.blue())*t))


class ToggleSwitch(QCheckBox):
    """Pill switch with an animated knob; colours come from the active palette."""
    def __init__(self, title='', parent=None, accent='#48D05F', motion=True):
        super().__init__(title, parent)
        self.accent = accent or '#48D05F'
        self.motion = bool(motion)
        self._hover = 0.0
        self._pos = 1.0 if self.isChecked() else 0.0
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumHeight(36)
        self.setMinimumWidth(66 if not title else 66 + self.fontMetrics().horizontalAdvance(title) + 12)
        self.stateChanged.connect(self._animate_to_state)
        self._a = QVariantAnimation(self)
        self._a.setDuration(180)
        self._a.setEasingCurve(QEasingCurve.OutCubic)
        self._a.valueChanged.connect(self._set_pos)
        self._h = QVariantAnimation(self)
        self._h.setDuration(140)
        self._h.setEasingCurve(QEasingCurve.OutCubic)
        self._h.valueChanged.connect(self._set_hover)

    def sizeHint(self):
        from PySide6.QtCore import QSize
        caption_width = self.fontMetrics().horizontalAdvance(self.text()) if self.text() else 0
        return QSize(66 + (12 + caption_width if caption_width else 0), 38)

    def minimumSizeHint(self):
        return self.sizeHint()

    def _set_pos(self, v):
        self._pos = float(v); self.update()

    def _set_hover(self, v):
        self._hover = float(v); self.update()

    def _animate_to_state(self, *_):
        target = 1.0 if self.isChecked() else 0.0
        self._a.stop()
        if not self.motion:
            self._set_pos(target)
            return
        self._a.setStartValue(self._pos)
        self._a.setEndValue(target)
        self._a.start()

    def hitButton(self, pos):
        return self.rect().contains(pos)

    def enterEvent(self, e):
        self._h.stop(); self._h.setStartValue(self._hover); self._h.setEndValue(1.0); self._h.start(); super().enterEvent(e)

    def leaveEvent(self, e):
        self._h.stop(); self._h.setStartValue(self._hover); self._h.setEndValue(0.0); self._h.start(); super().leaveEvent(e)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        fm = self.fontMetrics()
        textw = fm.horizontalAdvance(self.text()) if self.text() else 0
        switch_w, switch_h = 58, 32
        gap = 12 if textw else 0
        sx = 0
        tx = switch_w + gap
        sy = max(0, (self.height()-switch_h)//2)
        pal = palette()
        track_off = blend(pal['surface3'], pal['border_strong'], self._hover*0.5)
        track_on = blend(pal['accent'], '#FFFFFF', self._hover*0.12)
        p.setPen(Qt.NoPen)
        p.setBrush(blend(track_off, track_on, self._pos))
        p.drawRoundedRect(sx, sy+3, switch_w, switch_h-6, (switch_h-6)/2, (switch_h-6)/2)
        knob_margin = 6
        knob_d = switch_h - knob_margin*2
        knob_x = sx + 4 + int((switch_w - knob_d - 8) * self._pos)
        p.setBrush(blend(pal['muted'], '#FFFFFF', 0.35 + 0.65*self._pos))
        p.drawEllipse(knob_x, sy + knob_margin, knob_d, knob_d)
        if textw:
            p.setPen(QColor(pal['text']))
            p.setFont(self.font())
            p.drawText(tx, 0, self.width()-tx, self.height(), Qt.AlignVCenter | Qt.AlignLeft, self.text())
        p.end()


class ArcadeButton(QPushButton):
    """Painted button: gradient primary or outlined quiet style, with a short hover fade."""
    def __init__(self, title, parent=None, accent='#AD86FF', quiet=False, motion=True):
        super().__init__(title, parent)
        self.accent = accent
        self.quiet = quiet
        self.motion = motion
        self.hover_level = 0.0
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumHeight(43)
        self.setFont(QFont('Segoe UI', 10, QFont.DemiBold))
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(145)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self._anim.valueChanged.connect(self._set_hover)

    def _set_hover(self, v):
        self.hover_level = float(v)
        self.update()

    def _hover_to(self, target):
        self._anim.stop()
        if not self.motion:
            self._set_hover(target)
            return
        self._anim.setStartValue(self.hover_level)
        self._anim.setEndValue(float(target))
        self._anim.start()

    def enterEvent(self, event):
        self._hover_to(1)
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hover_to(0)
        super().leaveEvent(event)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        r = self.rect().adjusted(2, 2, -2, -2)
        if self.isDown(): r.translate(0, 1)
        pal = palette()
        if self.quiet:
            p.setPen(QPen(blend(pal['border'], self.accent, self.hover_level), 1.2))
            p.setBrush(blend(pal['panel'], pal['surface3'], self.hover_level))
            text = QColor(pal['text'])
        else:
            if glow_enabled():
                g = QLinearGradient(r.topLeft(), r.bottomRight())
                g.setColorAt(0, blend(self.accent, '#FFFFFF', self.hover_level*.14))
                g.setColorAt(1, blend(pal['accent2'], '#FFFFFF', self.hover_level*.14))
                p.setBrush(QBrush(g))
            else:
                p.setBrush(blend(self.accent, '#FFFFFF', self.hover_level*.14))
            p.setPen(Qt.NoPen)
            text = QColor(pal['on_accent'])
        p.drawRoundedRect(r, 10, 10)
        if not self.isEnabled():
            text = QColor(pal['faint'])
        p.setPen(text)
        p.setFont(self.font())
        p.drawText(r.adjusted(10,0,-10,0), Qt.AlignCenter, self.text())
        p.end()


class SmoothWheelList(QListWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        self.setUniformItemSizes(True)
        self.setSpacing(3)
        self.setFixedHeight(282)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setFocusPolicy(Qt.StrongFocus)
        self._scroll_anim = QPropertyAnimation(self.verticalScrollBar(), b'value', self)
        self._scroll_anim.setDuration(175)
        self._scroll_anim.setEasingCurve(QEasingCurve.OutCubic)
        try:
            QScroller.grabGesture(self.viewport(), QScroller.TouchGesture)
        except Exception:
            pass

    def smooth_to(self, row):
        row = max(0,min(self.count()-1,row))
        if row < 0: return
        self.setCurrentRow(row)
        item = self.item(row)
        if item is not None:
            rect = self.visualItemRect(item)
            dest = max(0, self.verticalScrollBar().value() + rect.center().y() - self.viewport().height()//2)
        else:
            dest = max(0, int(row*42 - (self.height()-42)/2))
        self._scroll_anim.stop()
        self._scroll_anim.setStartValue(self.verticalScrollBar().value())
        self._scroll_anim.setEndValue(min(self.verticalScrollBar().maximum(),dest))
        self._scroll_anim.start()

    def wheelEvent(self,event):
        delta = event.angleDelta().y()
        if delta:
            self.smooth_to(self.currentRow()-(1 if delta>0 else -1))
            event.accept()
        else:
            super().wheelEvent(event)


def dialog_style(accent=None):
    p = palette()
    accent = accent or p['accent']
    field = blend(p['background'], p['panel'], .5).name()
    return f'''
QDialog {{background-color:{p['panel']};color:{p['text']};}}
QLabel {{color:{p['text']};background:transparent;}}
QLabel#DialogSubtitle {{color:{p['muted']};font-size:10pt;}}
QLabel#DialogTitle {{font:600 18pt "Segoe UI Variable Display", "Segoe UI Semibold";}}
QFrame#DialogSurface {{background-color:{p['surface2']};border:1px solid {p['border']};border-radius:16px;}}
QLineEdit,QComboBox,QSpinBox {{background:{field};border:1px solid {p['border']};border-radius:10px;padding:9px 11px;color:{p['text']};selection-background-color:{accent};min-height:22px;}}
QLineEdit:focus,QComboBox:focus,QSpinBox:focus {{border:1px solid {accent};}}
QComboBox QAbstractItemView {{background:{p['panel']};color:{p['text']};border:1px solid {p['border_strong']};selection-background-color:{accent};}}
QCheckBox {{color:{p['text']};spacing:10px;}}
QListWidget {{background-color:{field};border:1px solid {p['border']};border-radius:14px;color:{p['muted']};font:15pt "Segoe UI Variable Display", "Segoe UI";outline:0;padding:8px;}}
QListWidget::item {{height:38px;padding-left:12px;border-radius:9px;}}
QListWidget::item:selected {{background:{accent};color:{p['on_accent']};font-weight:700;}}
QListWidget::item:hover:!selected {{background:{p['surface3']};color:{p['text']};}}
QScrollBar:vertical {{background:transparent;width:6px;}}
QScrollBar::handle:vertical {{background:{p['border_strong']};border-radius:3px;}}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {{height:0;}}
'''


class PolishedDialog(QDialog):
    def __init__(self, parent=None, title='FocusFence', subtitle='', theme=None, motion=True):
        super().__init__(parent)
        self.accent = accent_color(theme)
        self.motion = bool(motion)
        self.setModal(True)
        self.setWindowTitle(title)
        self.setMinimumWidth(430)
        self.setStyleSheet(dialog_style(self.accent))
        self.outer = QVBoxLayout(self)
        self.outer.setContentsMargins(28,25,28,26)
        self.outer.setSpacing(16)
        heading = QLabel(title); heading.setObjectName('DialogTitle'); self.outer.addWidget(heading)
        if subtitle:
            text = QLabel(subtitle); text.setObjectName('DialogSubtitle'); text.setWordWrap(True)
            self.outer.addWidget(text)
        self._fade = None

    def showEvent(self, e):
        super().showEvent(e)
        if self.motion:
            self.setWindowOpacity(.88)
            self._fade = QPropertyAnimation(self,b'windowOpacity',self)
            self._fade.setDuration(155)
            self._fade.setStartValue(.88)
            self._fade.setEndValue(1.)
            self._fade.setEasingCurve(QEasingCurve.OutCubic)
            self._fade.start()


class WheelTimeDialog(PolishedDialog):
    def __init__(self, value, minimum, maximum, suffix=' min', parent=None, theme=None, motion=True):
        super().__init__(parent, 'Choose a duration', 'Scroll to select a time, or enter an exact number.', theme, motion)
        self.minimum, self.maximum = int(minimum), int(maximum)
        self.result_value = int(value)
        self.suffix = suffix.strip()
        self.list = SmoothWheelList()
        self.list.addItems([f'{n:02d}  {self.suffix}' for n in range(self.minimum,self.maximum+1)])
        self.list.setCurrentRow(max(0,min(self.list.count()-1,int(value)-self.minimum)))
        self.list.currentRowChanged.connect(self._row_changed)
        self.list.itemClicked.connect(self._select_clicked)
        self.list.itemDoubleClicked.connect(lambda *_:self.accept_choice())
        self.outer.addWidget(self.list)
        QTimer.singleShot(0, lambda:self.list.smooth_to(int(value)-self.minimum))
        h = QHBoxLayout()
        h.addWidget(QLabel('Exact value'))
        self.manual = QSpinBox()
        self.manual.setRange(self.minimum,self.maximum)
        self.manual.setValue(int(value))
        self.manual.setSuffix(' '+self.suffix if self.suffix else '')
        self.manual.valueChanged.connect(self._manual_changed)
        h.addWidget(self.manual)
        self.outer.addLayout(h)
        actions = QHBoxLayout()
        cancel = ArcadeButton('Cancel', accent=self.accent,quiet=True,motion=self.motion)
        select = ArcadeButton('Use this time',accent=self.accent,motion=self.motion)
        cancel.clicked.connect(self.reject)
        select.clicked.connect(self.accept_choice)
        actions.addWidget(cancel);actions.addWidget(select)
        self.outer.addLayout(actions)
        self.resize(440,570)

    def _row_changed(self, row):
        if row < 0 or not hasattr(self, 'manual'):
            return
        self.manual.blockSignals(True)
        self.manual.setValue(self.minimum + row)
        self.manual.blockSignals(False)

    def _manual_changed(self, val):
        if self.list.currentRow()!=int(val)-self.minimum:
            self.list.smooth_to(int(val)-self.minimum)

    def _select_clicked(self, item):
        value = self.minimum + self.list.row(item)
        self.manual.blockSignals(True)
        self.manual.setValue(value)
        self.manual.blockSignals(False)
        self.list.setCurrentRow(value - self.minimum)

    def accept_choice(self):
        self.result_value = self.manual.value()
        self.accept()


class WheelTimeSpinBox(QPushButton):
    """Duration selector with an ordinary QLabel: no QSpinBox editor or paint hack.

    A previous QSpinBox widget could become blank on Windows after closing a
    modal wheel.  We keep the public numeric API used by FocusFence but let a
    QLabel render the visible text; QPushButton handles clicking/focus.
    """
    valueChanged = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._minimum = 0
        self._maximum = 99
        self._value = 0
        self._suffix = ''
        self._picker_theme = None
        self._motion = True
        self._opening = False
        self.setObjectName('DurationPickerButton')
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumSize(162, 48)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setToolTip('Click to choose a duration. Right-click to type an exact value.')
        self.setText('')
        self.refresh_style()
        content = QHBoxLayout(self)
        content.setContentsMargins(16, 6, 12, 6)
        content.setSpacing(8)
        self._value_label = QLabel('0', self)
        self._value_label.setObjectName('DurationValue')
        self._value_label.setMinimumWidth(75)
        self._value_label.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self._arrow_label = QLabel('▾', self)
        self._arrow_label.setObjectName('DurationChevron')
        self._arrow_label.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        content.addWidget(self._value_label, 1)
        content.addWidget(self._arrow_label, 0, Qt.AlignRight)
        self.refresh_style()
        self.clicked.connect(self.open_picker)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self.enter_exact_value)
        self._sync_display()

    def refresh_style(self):
        """Restyle from the active palette (called on creation and on theme change)."""
        p = palette()
        field = blend(p['background'], p['panel'], .5).name()
        self.setStyleSheet(f'''
            QPushButton#DurationPickerButton {{ background-color:{field}; border:1px solid {p['border']};
                border-radius:10px; padding:0; }}
            QPushButton#DurationPickerButton:hover {{ border-color:{p['accent']}; background-color:{p['surface2']}; }}
            QPushButton#DurationPickerButton:pressed {{ background-color:{p['surface3']}; }}
            QPushButton#DurationPickerButton:focus {{ border:1px solid {p['accent']}; }}
            QLabel#DurationValue {{ color:{p['text']}; background:transparent; font:600 12pt "Segoe UI Variable Display", "Segoe UI"; }}
            QLabel#DurationChevron {{ color:{p['accent']}; background:transparent; font:700 12pt "Segoe UI Symbol", "Segoe UI"; }}
        ''')

    def setRange(self, minimum, maximum):
        minimum = int(minimum)
        maximum = int(maximum)
        if maximum < minimum:
            maximum = minimum
        self._minimum, self._maximum = minimum, maximum
        self.setValue(self._value)

    def setMinimum(self, minimum):
        self.setRange(minimum, self._maximum)

    def setMaximum(self, maximum):
        self.setRange(self._minimum, maximum)

    def minimum(self):
        return self._minimum

    def maximum(self):
        return self._maximum

    def setSuffix(self, suffix):
        self._suffix = str(suffix)
        self._sync_display()

    def suffix(self):
        return self._suffix

    def value(self):
        return self._value

    def setValue(self, value):
        number = max(self._minimum, min(self._maximum, int(value)))
        changed = number != self._value
        self._value = number
        self._sync_display()
        if changed:
            self.valueChanged.emit(number)

    def display_text(self):
        return f'{self._value}{self._suffix}'

    def _sync_display(self, *_):
        # This QLabel is the ACTUAL visible number. No QSpinBox/QLineEdit editor
        # can appear above it, hide it, or reset its text after the modal closes.
        self._rendered_value = self.display_text()
        self._value_label.setText(self._rendered_value)
        self._value_label.update()
        self.update()

    def enter_exact_value(self, *_):
        value, ok = QInputDialog.getInt(
            self, 'Enter exact duration',
            'Value' + (f' ({self._suffix.strip()})' if self._suffix.strip() else '') + ':',
            self._value, self._minimum, self._maximum, 1,
        )
        if ok:
            self.setValue(value)

    def open_picker(self):
        if self._opening or not self.isEnabled():
            return
        self._opening = True
        try:
            popup = WheelTimeDialog(
                self.value(), self.minimum(), self.maximum(), self.suffix(),
                self.window(), self._picker_theme, self._motion,
            )
            if popup.exec() == QDialog.Accepted:
                self.setValue(int(popup.result_value))
        finally:
            self._opening = False
            self._sync_display()

    def wheelEvent(self, event):
        # No accidental changes when scrolling the settings page.
        event.ignore()


class AddRuleDialog(PolishedDialog):
    """App/site rule creation with an optional recent-app chooser and time wheel."""
    def __init__(self, kind='app', parent=None, theme=None, candidates=(), motion=True, initial_key='', initial_rule=None, title_override=''):
        noun = 'application' if kind=='app' else 'website'
        super().__init__(parent, title_override or ('Add '+noun.title()), 'Choose a target, daily limit, and what happens at the limit.',theme,motion)
        self.kind=kind
        self.key = QComboBox() if kind=='app' else QLineEdit()
        if kind=='app':
            self.key.setEditable(True)
            self.key.setInsertPolicy(QComboBox.NoInsert)
            self.key.addItems(sorted(set(str(x) for x in candidates if x)))
            self.key.setCurrentText('')
            self.key.setMinimumWidth(260)
            self.key.setToolTip('Choose a recently used application or type its .exe name')
        else:
            self.key.setPlaceholderText('youtube.com or youtube')
        self.display = QLineEdit()
        self.display.setPlaceholderText('Friendly name (optional)')
        self.minutes=WheelTimeSpinBox();self.minutes.setRange(0,1440);self.minutes.setValue(30);self.minutes.setSuffix(' min')
        self.minutes._picker_theme = theme
        self.minutes._motion = motion
        self.action=QComboBox()
        if kind=='app': self.action.addItems(['window-overlay','close','kill','banner'])
        else: self.action.addItems(['redirect-tab','close-tab','banner','window-overlay'])
        self.entry=ToggleSwitch('Ask before opening', accent=self.accent, motion=motion)
        self.override=ToggleSwitch('Allow typed override', accent=self.accent, motion=motion);self.override.setChecked(True)
        initial_rule = initial_rule or {}
        if kind=='app' and initial_key:
            self.key.setCurrentText(initial_key)
        elif kind!='app' and initial_key:
            self.key.setText(initial_key)
        self.display.setText(str(initial_rule.get('display_name', '')) if initial_rule else '')
        try:
            self.minutes.setValue(int(float(initial_rule.get('limit_minutes', 30))))
        except Exception:
            self.minutes.setValue(30)
        if initial_rule.get('action'):
            self.action.setCurrentText(str(initial_rule.get('action')))
        self.entry.setChecked(bool(initial_rule.get('entry_gate', False)))
        self.override.setChecked(bool(initial_rule.get('override_allowed', True)))
        panel=QFrame();panel.setObjectName('DialogSurface')
        form=QGridLayout(panel);form.setContentsMargins(17,19,17,19);form.setSpacing(12)
        fields=[('Application .exe' if kind=='app' else 'Website/domain',self.key),('Display name',self.display),('Daily time limit',self.minutes),('Action when limit reached',self.action)]
        for i,(label,field) in enumerate(fields):
            lbl=QLabel(label);form.addWidget(lbl,i*2,0);form.addWidget(field,i*2+1,0)
        form.addWidget(self.entry,8,0);form.addWidget(self.override,9,0)
        self.outer.addWidget(panel)
        self.error=QLabel('');self.error.setStyleSheet(f"color:{palette()['danger']};")
        self.outer.addWidget(self.error)
        actions=QHBoxLayout()
        cancel=ArcadeButton('Cancel',accent=self.accent,quiet=True,motion=motion)
        add=ArcadeButton('Add rule',accent=self.accent,motion=motion)
        cancel.clicked.connect(self.reject); add.clicked.connect(self._accept)
        actions.addWidget(cancel);actions.addWidget(add);self.outer.addLayout(actions)
        self.resize(510,590)

    def _accept(self):
        key=self.key.currentText() if self.kind=='app' else self.key.text()
        key=key.strip().lower()
        if self.kind=='app':
            if not re.fullmatch(r'[a-z0-9_.+\- ]{2,100}(\.exe)?', key):
                self.error.setText('Enter an application process name, such as steam.exe.')
                return
            if not key.endswith('.exe'):key += '.exe'
        else:
            key=key.replace('https://','').replace('http://','').split('/')[0].strip()
            if not re.fullmatch(r'[a-z0-9][a-z0-9.\-]{1,170}',key):
                self.error.setText('Enter a valid site keyword or domain.')
                return
        self.result_key=key
        self.result_rule={
            'display_name':self.display.text().strip() or key,
            'limit_minutes':self.minutes.value(),
            'action':self.action.currentText(),
            'entry_gate':self.entry.isChecked(),
            'message': 'Are you sure you want to open {target} right now?',
            'override_allowed':self.override.isChecked(),
        }
        self.accept()


class HoverStyler(QWidget):
    """Small per-button 130-ms border/background interpolation; no shadows."""
    def __init__(self, parent=None, theme=None, motion=True):
        super().__init__(parent)
        self.accent=accent_color(theme)
        self.motion=bool(motion)
        self._active={}
        self.hide()

    def apply_to(self, root):
        for button in root.findChildren(QPushButton):
            # Buttons styled by the stylesheet (navigation, primary, swatches) keep their own hover.
            if (isinstance(button, ArcadeButton) or button.property('polishedHover')
                    or button.property('nav') or button.property('arcade') or button.property('preset')
                    or button.property('themeCard') or button.objectName() == 'DurationPickerButton'):
                continue
            button.setProperty('polishedHover',True)
            button.setCursor(Qt.PointingHandCursor)
            button.installEventFilter(self)

    def eventFilter(self, obj, event):
        if event.type() not in (QEvent.Enter,QEvent.Leave):
            return False
        if not obj.isEnabled():return False
        on=event.type()==QEvent.Enter
        if not self.motion:
            self._paint_hover(obj,1.0 if on else 0.0)
            return False
        previous=self._active.get(obj)
        if previous: previous.stop()
        ani=QVariantAnimation(obj)
        ani.setDuration(130)
        ani.setEasingCurve(QEasingCurve.OutCubic)
        ani.setStartValue(float(obj.property('hoverAmount') or 0))
        ani.setEndValue(1. if on else 0.)
        ani.valueChanged.connect(lambda t,b=obj:self._paint_hover(b,float(t)))
        ani.finished.connect(lambda b=obj:self._settle(b))
        self._active[obj]=ani
        ani.start()
        return False

    def _paint_hover(self, button, value):
        button.setProperty('hoverAmount', value)
        if value <= 0.005:
            button.setStyleSheet('')
            return
        pal=palette()
        color=blend(pal['surface2'],self.accent,min(1,value*.22))
        border=blend(pal['border'],self.accent,value)
        button.setStyleSheet('QPushButton {background-color:%s;border:1px solid %s;}'
                             % (color.name(),border.name()))

    def _settle(self,button):
        if button.property('hoverAmount') and float(button.property('hoverAmount')) < .01:
            button.setStyleSheet('')
        self._active.pop(button,None)
