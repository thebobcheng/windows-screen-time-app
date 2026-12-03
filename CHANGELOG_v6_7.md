# FocusFence Windows v6.7 — Duration display replacement

- Replaced the unreliable QSpinBox/QLineEdit-based duration field with a QPushButton hosting a native QLabel. The selected duration and unit are displayed directly in the label.
- Kept the existing scrolling duration picker; accepting it updates the button's numeric value and label.
- Added right-click **Enter exact duration** as a fallback that uses a standard integer input dialog.
- Prevented accidental changes to duration values from mouse-wheel scrolling of the settings page.
- Updated tests to target the replacement control rather than the obsolete QSpinBox renderer.

**Testing caveat:** Source/logic/mocked Qt tests ran in a Linux container where PySide6 is not installed. The included `tests/test_time_picker_live.py` runs real Qt painting on Windows once dependencies are installed. Its absence in other environments is reported as **NOT VERIFIED**, not counted as a visual pass.
