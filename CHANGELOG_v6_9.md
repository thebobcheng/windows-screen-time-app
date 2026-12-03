# FocusFence v6.9 — YouTube Reflection

- Enabled-by-default YouTube reflection: active YouTube tab triggers a
  15-minute full-screen BreakBlockOverlay-derived screen with the requested
  meditation/walk text, wall-time countdown, and automatic closure.
- Emergency exit via deliberate typed phrase; same-tab episode latches until
  the tab is left for at least five seconds, preventing immediate re-trigger.
- Rules → Websites includes the reflection switch, save button and safe
  12-second preview. Does not alter existing website rules.
- Browser companion now reports a boolean playing-state for active YouTube
  `<video>` playback, without sending media or page contents. The monitor
  keeps tracking screen time and regular break time during video playback
  without keyboard/mouse input, but still pauses on sleep/lock.
- Title-based fallback for browsers without a working extension; URL matches
  are limited to YouTube-owned domains.
- Reflection block does not increment/reset ordinary short, long or session
  break counters. Background monitor and emergency recovery remain available.
- Added isolated regression tests and browser script syntax validation.

## Known test limitation
Qt/PySide6 and the Windows active-window APIs are unavailable in this build
container; real Windows overlay rendering/playback detection require a local
manual test after installing the app and refreshing the extension.
