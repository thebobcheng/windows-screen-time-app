# FocusFence v7.0 — YouTube Passes & Night Pacing

- Replaced the old 15-minute YouTube reflection toggle with eight daily, individually selectable five-minute passes.
- Added a full-screen eight-button chooser, 60-second warning, queuing without losing remaining time, and a daily midnight reset.
- Updated browser extension to pause YouTube playback when no pass is active; legacy YouTube time cap no longer overrides passes.
- Added automatic 9 PM–midnight recurring 40-second full-screen / 20-second access cycle, with a 20-second countdown and accessible emergency exit.
- GUI heartbeat ensures nighttime cycle runs only while desktop app process is open, even if the background monitor owns tracking.
- Tests for allowance limits, midnight reset, queued renewal, phase boundaries, YouTube URL validation and regression suites.
- Native Windows visual integration remains unverified here; test on your PC before relying on blocking.
