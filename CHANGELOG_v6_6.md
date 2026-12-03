# v6.6 — Time Picker Display Fix

- Replaced the unreliable QSpinBox inner-editor text display with a custom-painted field showing the actual selected numeric value and unit (e.g., `30 min`).
- Preserved the animated scroll wheel and exact-time control; `Use this time` continues to update the underlying integer.
- The internal editor is hidden so it cannot cover the visible field with a blank region.
- Added native PySide6 rendering and simulated accepted-wheel tests in `tests/test_time_picker_live.py`, plus updated static regression assertions.
- No changes to rules, break timing engine, or saved configuration format.

**Testing note:** Native Qt is not installed in the build container; the new native rendering test is included for Windows machines with PySide6 installed. Existing non-Qt regression tests can be run here.
