# FocusFence v7.2 — YouTube Passes, Evening Schedule & Final-Minute Countdown

## YouTube: two 20-minute passes
- Opening YouTube without a running pass immediately shows a full-screen
  **15-minute block**. Picking one of today's two **20-minute passes** ends the
  block straight away.
- Once a pass starts, a small countdown shows how long is left. The pass runs
  on the clock, so it keeps counting down even when you are not on YouTube.
- If you are still on YouTube when the first pass ends, the block screen comes
  back and offers your second pass.
- When both passes are used and you are still on YouTube, a large one-minute
  countdown appears. If you are still there when it ends, YouTube is blocked for
  15 minutes. After that, FocusFence leaves YouTube alone until you close it or
  switch away. Leaving YouTube during the minute cancels the countdown.
- The video pauses behind the block screen (browser extension required).
- Passes reset at midnight. The old eight 5-minute passes are gone.

## Evening schedule (while the FocusFence window is open)
| Time | What happens |
|---|---|
| 8:55–8:58 PM | 40 seconds of use, then a 20-second pause, on repeat |
| 8:58–9:00 PM | Free time |
| 9:00–9:03 PM | Screen paused |
| 9:03 PM–midnight | 30 seconds of use, then a 3-minute pause, on repeat |

The schedule follows the clock, so reopening the app mid-evening picks up
where it should be. **Emergency exit** still stops it until midnight.

## Final-minute countdown
A large countdown, about five times the area of the mini break timer, appears
at the top of the screen for the last 60 seconds before:
- a break, long break or session break
- the daily screen-time limit (for example 4 hours), when that limit is on
- evening pacing starting at 8:55 PM, and the 9:00 PM block
- the end of a YouTube pass, and the YouTube block once both passes are used

It hides while a full-screen break or block is showing, and doesn't appear
while tracking is paused.

## Tests
- New `tests/test_v72_youtube_evening.py` (run by `selftest.bat`) covers passes,
  the block and warning flow, every evening phase boundary and the countdown.
  It replaces the v7.0 eight-pass test.
