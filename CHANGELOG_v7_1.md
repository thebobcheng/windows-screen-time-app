# FocusFence v7.1 — Polish & Precision

## Blocking
- Rule matching is now precise. Short names no longer catch unrelated things: a
  rule for `x` no longer blocks Netflix, and a downtime target of `edge` no longer
  blocks every app whose name contains "edge". `discord` still matches both
  `discord.exe` and discord.com.
- Website keywords work with the browser extension. A rule such as `notion` now
  matches notion.so and www.notion.so (it used to need a full domain). X, Discord,
  Pinterest, Snapchat and LinkedIn are recognised by name.
- Window-title fallback (without the extension) matches whole words only, and a
  rule like `reddit.com` also recognises "Reddit" in a tab title.
- Repeated enforcement is throttled. A blocked tab no longer gets Ctrl+L sent every
  second while it loads, block banners no longer flicker, and the log no longer
  grows by a line every second.

## Breaks and timers
- Break screens now cover every monitor, with the message centred on the main
  display.
- Break countdowns follow the clock, so a busy computer can't stretch a
  30-second break.
- Breaks an hour or more away read "Next break in 1h 15m" instead of "75m 00s".

## Look and feel
- Clearer, consistent wording across the app: button labels, hints and status
  messages. The window title is now just "FocusFence".
- Dark styling for dropdown lists, tooltips, the tray menu, message boxes,
  disabled buttons and horizontal scrollbars, which used to fall back to the
  default light Windows look.

## Under the hood
- `diagnose`, `backup-now`, `safe-mode` and the other command-line tools now work
  even when PySide6 is missing. `run_gui.bat` shows a clear install message
  instead of a traceback.
- `python focusfence.py --help` describes every command.
- `focusfence.log` rotates at about 1 MB.
- The version is now a plain number (7.1). Asset paths are defined in one place,
  unused imports are gone, and the module header explains how the file is laid out.
- New regression test: `tests/test_v71_polish.py` (also run by `selftest.bat`).

Native Windows rendering, multi-monitor break screens and live browser
behaviour still need a hands-on check on your PC.
