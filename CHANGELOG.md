# FocusFence changes

## Windows v5.6 — Arcade Night

- Replaced the actual Windows dashboard layout, preserving the existing tracking and blocking code.
- Integrated a purely decorative crop of the illustrated reference as a real bundled header asset (`assets/arcade_banner.png`).
- Updated pixel-game UI: crisp active nav states, dense beveled buttons, hover/pressed states, no drop shadows or gradients.
- Rearranged dashboard into live metric cards; responsive activity graph + focus/break controls; app and shared-budget progress bars; uncluttered footer actions.
- Retained live date/time, self-contained icon marks, themed header, and illustrated sidebar.
- Made custom Theme settings reach panel backgrounds, opacity, muted text, accent, and pixel-vs-system typography.
- Changed monitor-side stylesheet synchronization to preserve Arcade Night styling.
- Kept native Qt widgets, existing browser bridge, break timing, rules, schedules, tray, background, and safe recovery.
- Added `tests/test_arcade_ui.py`; retained all existing regression tests.

## Prior history

See existing README for earlier v5.4–v5.5 features.
