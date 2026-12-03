## v8.0 — Nocturne redesign

FocusFence has a new look: a dark design shared by every screen and popup,
seven themes (Midnight, Aurora, Deep Sea, Ember, Rosewood, Forest, Graphite),
new fonts, an animated aurora header, page fade transitions, and a redesigned
**Theme** page where you control fonts, corners, gradients and motion. All
features work exactly as before. Your current theme moves to the closest new
palette on first launch. See `CHANGELOG_v8_0.md`.

---

## v7.2 — YouTube Passes, Evening Schedule & Final-Minute Countdown

**YouTube:** Opening YouTube without a running pass blocks it for 15 minutes.
Pick one of two daily **20-minute passes** to watch now. A countdown shows the
time left, and it keeps running even when you switch away. When the first pass
ends and you're still on YouTube, you're offered the second. When both are used,
a one-minute warning comes first, then a 15-minute block. After that block,
YouTube is left alone until you leave it.

**Evening:** From 8:55 to 8:58 PM you get 40 seconds of use and then a 20-second
pause, on repeat. 8:58 to 9:00 is free. 9:00 to 9:03 is paused. Then, until
midnight, you get 30 seconds of use followed by a 3-minute pause.

**Final minute:** A large countdown appears for the last 60 seconds before
breaks, long breaks, the daily screen-time limit, the 8:55 and 9:00 PM blocks,
and the end of a YouTube pass. See `CHANGELOG_v7_2.md`.

Reload the browser extension after updating so that video pausing keeps working.

---

## v7.1 — Polish & Precision

**Sharper blocking:** Rules now match exactly what you name. A rule for `x` no
longer blocks Netflix, a keyword such as `notion` works with the browser
extension, and a blocked tab or banner is no longer re-triggered every second.

**Better breaks:** Break screens cover all your monitors, count down against the
clock, and long countdowns read "1h 15m".

**Cleaner look:** Wording is clearer throughout. Dropdowns, tooltips, the tray
menu and message boxes now use the dark theme.

**Install:** Quit FocusFence from the tray, run `stop_background.bat`, back up
`%APPDATA%\FocusFence`, then from this folder run `install.bat`,
`selftest.bat` and `run_gui.bat`. Your settings carry over. See `CHANGELOG_v7_1.md`.

---

## v7.0 — YouTube passes and automatic night pacing

**YouTube:** Each local calendar day has eight numbered five-minute passes
(40 minutes total). Open **Rules → Websites → YouTube** to see all eight
buttons. When you open YouTube with no running pass, a full-screen pass
chooser appears. Click one unused button for five minutes of foreground YouTube
use. The active pass pauses when you leave YouTube; it resumes when you return.
With 60 seconds remaining, a reminder offers to **queue the next pass**.
Accepting the reminder does not throw away the current minute. Used passes are
unavailable until midnight. The feature has **no on/off switch**. YouTube's
old per-site daily minute limit is superseded by the eight-pass allowance.

**Night downtime:** Between **9:00 PM and midnight local time**, while the
FocusFence desktop app is open (or its GUI heartbeat is active), FocusFence
repeats a **40-second full-screen block** followed by **20 seconds of access**
with a visible countdown. This feature has no on/off switch. It stops at
midnight or when the desktop app is closed. Headless-only monitoring does not
activate it. **Emergency exit** is available on the block itself; type
`EMERGENCY EXIT` to stop the cycle for the rest of that night.

**Install:** Quit previous FocusFence from its tray menu and stop its background
monitor, back up `%APPDATA%\FocusFence`, extract the complete v7.0 folder,
run `install.bat`, `selftest.bat`, and `run_gui.bat`. For YouTube video pausing,
reload the included Chrome/Edge extension under `browser_extension`.
Your settings and usage history stay under `%APPDATA%\FocusFence`.

**Testing:** Automated logic, mock GUI, and source wiring tests run here;
native Windows overlay and Chrome/Edge tab behavior need hands-on verification.

---

# FocusFence v6.8 — Smart Break Cycles and Idle Reset

**New:** Open **Breaks → Regular breaks** to enable a 5-minute idle reset for break timers. Open **Breaks → Long breaks + reminders → LONG BREAKS** to choose either **After active minutes** or **Replace every Nth short break**. Short breaks are replaced, not followed immediately by another long break. See `CHANGELOG_v6_8.md` for schedule examples.

**Upgrade:** Close all previous FocusFence GUI and background monitors (`stop_background.bat`), back up `%APPDATA%\FocusFence`, extract this entire folder, then run `install.bat`, `selftest.bat`, and `run_gui.bat`. Existing settings/rules are retained. For count-based long breaks, keep short breaks enabled; for standalone long breaks, use minutes mode.

---

# FocusFence v6.6 — Time Picker Display Fix

**Fix:** When you select a duration from the scrolling wheel and click **Use this time**, the purple field now paints the chosen number and unit itself (e.g., **45 min**). It no longer relies on Qt’s internal spinbox editor, which could display a blank field. The picker, rules, timer calculations, and saved settings are otherwise unchanged. See `CHANGELOG_v6_6.md`.

After installing and restarting FocusFence, open **Breaks → First break after**, choose a value, click **Use this time**, confirm the field shows the number, then click **Save break + background settings**. To check the native renderer on Windows, run `selftest.bat` (which includes a rendering/value test).

---

# FocusFence v6.5 — Moving Cat & Default Colours

**New in v6.5:** The cat now animates independently from the city/window background, stretching, moving left, looking out, and returning. Open **Theme → Pixel UI controls → Animate the window cat** to disable or re-enable the animation. To reset the original colour palette, open **Theme → Custom colors → Restore default colours**. This immediately restores the default palette without changing wallpaper, rule or break settings. See `CHANGELOG_v6_5.md`.

# FocusFence Windows v6.3 — Controls & Timeline Fix

This complete build fixes blank time fields, inaccessible or inconsistent switches, fixed-width rule tiles, and over-fragmented Timeline history. You do not need previous releases.

### What changed
- Duration wheel values now explicitly update the visible purple field using the selected value and unit.
- All ordinary on/off controls use the same animated switch style. The Breaks header switch has its own 66-pixel-wide click area; controls within cards are displayed in label/switch rows.
- Application and website rule columns stretch to the available width, preserving the right-aligned limit tile.
- Timeline merges repeats of the same app or website when revisited within five minutes, even when other apps intervene. Idle gaps are **not** counted as active use. History is ordered by most recently used session.

### Safe upgrade
1. Exit the previous FocusFence GUI **and** background monitor (`stop_background.bat`).
2. Back up `%APPDATA%\FocusFence` before replacing an old version.
3. Run `install.bat`, then `selftest.bat`, then `run_gui.bat`.
4. Verify the **First break after** duration, click the Breaks switch, and resize the Rules page to confirm tiles stretch.

### Testing limit
Source compilation, platform-independent logic and simulated Qt tests pass. Actual native Qt rendering, Windows behavior, and real browser enforcement cannot be tested in the current Linux environment. Use `safe_mode.bat` if a block interferes with recovery.

---

# FocusFence Windows v5.8 — Polished Edition

**New in v5.8:** wheel-style custom duration pickers, animated flat hover buttons, native application/website rule creation sheets, and refined dark break/reminder popups. See `CHANGELOG_v5_8.md`.

**Use:** run `install.bat`, then `selftest.bat`, then `run_gui.bat`. Close all earlier FocusFence background processes before upgrading. Existing settings in `%APPDATA%\FocusFence` are reused.

**Time picker:** click on a duration to open the smooth-scrolling wheel. Scroll or click a value, or type an exact value, then choose **Use this time**. Changes to rules are saved when you use the save/add action. The break settings save button is still required.

**Windows-only testing:** This build passed static and simulated-Qt checks here; interactions and appearance require testing on Windows.

---

# FocusFence Windows v5.6 — Arcade Night

This release adds a real-URL browser companion (Chrome/Edge), a detailed usage timeline, Windows tray controls, shared app+website budgets, pixel personalization, and safe recovery to the **v5.3 Pixel Edition**. All existing app rules, scheduled blocks, breaks, override challenges, long breaks, sessions, wallpaper controls, and screen-time graph remain.


## NEW IN v5.6: ARCADE NIGHT (50–75% REFERENCE-INSPIRED)

The **real working Qt Windows dashboard** has been rebuilt in an arcade-night aesthetic inspired by the supplied cinematic mockup and pixel games: a pixel city-window header (using a crop from the actual mockup), deep blue/violet glass surfaces, chunky pixel-game buttons with press/hover states, high-contrast typography, live activity chart, and illustrated sidebar. This is **not** the mockup pasted over an application: all counters, graphs, progress bars, page navigation, and buttons are native live Qt controls.

The dashboard uses a quieter structure: greeting + local date/time; active screen time, next break and current session; hourly activity graph with quick session/break controls; most-used apps; current shared time budgets; and three navigation shortcuts. Rules, break configuration, session setup, schedules, theme editing, diagnostics, recovery and extension pairing remain on their own pages.

**UI controls and theme:** Theme presets remain solid-color swatches; choose custom HEX text, muted, panel and accent colors, opacity, pixel/system font, and artwork. No drop shadows, no gradient backgrounds, and no animated redraw loop. The main engine (including the browser companion, tray, window rules, long breaks, safe recovery, background timer) is unchanged. The activity graph uses recorded hourly usage, not sample numbers.

**Performance:** Only cheap countdown labels update every monitor tick; charts, app progress bars, and budget summaries update around every 8 seconds. Sidebar artwork and the header are bundled locally and do not require a network connection. No extra dependencies beyond the requirements already in v5.5.

**To upgrade:** Quit FocusFence from the system tray, run the **old version's** `stop_background.bat`, back up `%APPDATA%\FocusFence`, then unzip the entire new package and run `install.bat`, `selftest.bat`, `run_gui.bat`. Existing rules and settings carry over; open **Theme** to tune the new look. Do not run old and new versions simultaneously.

**Windows-specific validation still required:** These tests can confirm Python syntax, rule and timer computations, theme persistence, and mocked page construction on Linux. This environment does not have PySide6 or Windows, so native font rendering, precise DPI/spacing, hover/press feedback and Windows overlays need testing on your PC. Do not rely on untested strict rules without trying short limits first.

---

## NEW IN v5.5: STUDIO PIXEL INTERFACE

The actual PySide6 Windows application now uses the Studio Pixel visual system (not a screenshot or a web preview):

- An illustrated, cozy night-city **Good morning / afternoon / evening** hero with the live date and time.
- Three well-spaced metric cards for total active screen time, the next break, and the current focus session.
- A rebuilt hourly screen-time graph with legible axis marks and real usage data.
- A neatly labeled **Most used today** area with real app and website progress bars (website time is part of browser time).
- A fully restyled left sidebar with pixel-city scenery, a pixel-shield tray/window icon, and large accessible navigation buttons.
- Small illustrated banners on rules, breaks, session, bypass, schedules, and settings pages; **existing functionality remains on its respective page**.
- One consistent custom color system for buttons, input fields, cards, tabs, tables, the graph, and future notification overlays. Presets are still simple solid-color swatches.
- Professionally legible Segoe UI/Bahnschrift UI fonts with pixel-styled Consolas headlines; the Theme page still lets you switch the display font, glass opacity, compact spacing, and accent colors.
- Flat panels without drop shadows or animation-heavy effects. Artwork is bundled, rendered locally, and works offline. The original optional Windows desktop wallpaper feature is retained.

The interface art is part of the application, in `assets/`; it is not necessary to download any fonts or extra software beyond the included Python requirements.

### Upgrade checklist

1. Back up `%APPDATA%\FocusFence` or use the older **Settings → Back up now** command.
2. Quit older versions from the tray and run the older **stop_background.bat** if background tracking is active.
3. Extract **all** files from this ZIP. In the `focusfence_windows_v5_5_studio` folder, run `install.bat`, then `selftest.bat`, then `run_gui.bat`.
4. Visit **Theme → Violet** to try the new reference aesthetic; existing theme settings are retained for people upgrading.
5. For reliable website-only rules, keep using the included companion extension paired through the Settings tab.

**Test boundary:** Syntax and automated/mock GUI checks can be completed off Windows. Actual native Qt rendering, multi-monitor scaling, drag/tray behavior, and live Windows tab blocking require testing on your own Windows PC. The UI uses a real desktop Qt toolkit, not an HTML mockup.


## Upgrade / install (Windows 10/11)

1. **Stop the older background monitor** using its `stop_background.bat`. Close or quit the old FocusFence from the tray/taskbar. Only one tracker should run.
2. Unzip the whole v5.5 folder. Don't launch the script from inside ZIP Explorer.
3. Run `install.bat` (Python 3.10+ is required; Python 3.12 recommended).
4. Run `selftest.bat` and confirm the suites pass.
5. Run `run_gui.bat`.
6. Your previous data should carry over from `%APPDATA%\FocusFence` automatically. **Back up that directory first** if you have important rules or usage records. You can also use `backup_now.bat`.

## Browser extension: actual URLs / tab-only blocking

A Windows desktop app can't reliably identify which URL is active in Chrome or Edge from the window title. **The companion is optional but required for reliable website-only blocking.**

1. Launch FocusFence v5.5 and keep its monitor running.
2. Open **Settings → Browser companion → Copy pairing token**.
3. In Chrome open `chrome://extensions`; in Edge open `edge://extensions`.
4. Enable **Developer mode**; click **Load unpacked**; select the extracted `browser_extension` directory.
5. Click the extension icon / Options. Pick **Chrome** or **Microsoft Edge** to match your browser and paste the token. Click **Save pairing**.
6. Keep the FocusFence monitor open or use **Start background**. The local bridge uses `127.0.0.1:43847`, never a public interface.
7. Add a website rule (e.g. `youtube`, with a 2-minute daily limit). Open the site in the paired browser and test. It should redirect **only the matching tab** to a block page. Other tabs stay usable.

**Tab-only typed override:** On the block page, manually type the whole confirmation phrase; paste is disabled. The countdown and website screen time **continue to count** when you use an approved override. If you have enabled an override password, you must also enter it. An app rule for `chrome.exe`/`msedge.exe` still blocks the entire browser application, as expected.

The companion uses local Chrome/Edge Manifest V3 APIs. It reads the *current focused tab URL* and sends it only to your locally running FocusFence service. FocusFence records hostnames, not full browsing paths, in daily usage; the URL is used transiently to match rules. The extension needs permission to run on websites. It does not upload data to cloud services. If the monitor or companion is not running, tab-level blocking is unavailable. Firefox is not guaranteed because its MV3 service worker support differs.

**Important:** Without the companion, legacy title-keyword detection is still a fallback. It may miss websites or mistakenly act on a browser window. Test with a low limit before enabling strict rules.

## Screen-time timeline

Click **Timeline** in the left sidebar. You can select past days and see timestamped app/website sessions and durations. Contiguous tracking ticks for the same app/site are merged for fast loading. Completed days are archived individually under `%APPDATA%\FocusFence\timeline_archive` so the live data file stays small; backups include those archives. Earlier versions did not collect detailed per-session records, so the timeline starts building with v5.4 or newer.

## Shared budgets

Open **Budgets → Add budget**, enter a label (e.g. Entertainment), comma-separated members like `youtube, reddit, steam.exe`, and a total daily limit such as `90` minutes. Save. When you exhaust the combined budget, matching apps are blocked by a window overlay, and paired website tabs are redirected individually. Website time is already included within the browser's app time, so **the budget counts each focused second only once**, even if you include `chrome.exe` and `youtube` together. The other unlisted apps are unaffected.

## System tray

FocusFence now has a Windows notification-area icon (if the system tray is available). Closing the main window **hides it to the tray** rather than stopping tracking. Right-click the icon to open the dashboard, start a focus session, toggle the floating break timer, open Timeline, or quit. The tray tooltip shows the next break. **Quit FocusFence** explicitly stops the monitor (including a separately started background monitor); closing/hiding the dashboard leaves it running. Background-monitor controls are available under Breaks/Settings.

## Pixel theme controls

In **Theme**, choose flat accent presets or custom HEX colors. Tune text/panel/background, glass opacity, 1–5 pixel borders, pixel/system font, compact padding, and the floating timer scale (70–150%). No drop shadows, blur animations, or gradients are added. Pixel night artwork inside FocusFence and Windows desktop wallpaper are independent switches.

## Recovery

- **Settings → Back up now** saves both config and usage to `%APPDATA%\FocusFence\backups\<timestamp>`.
- **Settings → Restore newest backup** validates JSON, first backs up current state, and restores the latest existing backup.
- **Settings → Emergency safe mode** disables rule enforcement and timed breaks for 60 minutes. It does **not** delete your rules or usage. Safe mode expires automatically.
- **`safe_mode.bat`** triggers the same recovery without opening the GUI, if an overlay is stuck.
- Existing **Emergency restore** remains available and clears active downtime/locks. `stop_background.bat` stops the background monitor.

A Windows secure screen or exclusive-fullscreen application can still cover FocusFence: always-on-top is best-effort, not system-level protection. Likewise, an app a user owns cannot guarantee impossible-to-bypass restrictions against its owner; safe recovery is intentional.

## Tests & limitations

`selftest.bat` runs six isolated suites (rule engine, break timer, countdown, mocked GUI construction, and v5.4 feature/loopback HTTP checks), plus Python syntax compilation. JavaScript files are syntax-checked in packaging. The test suite does **not** validate actual Windows shell interactions, Windows tray behavior, Qt rendering, Chrome/Edge extension installation, or tab navigations. Run the suggested **2-minute website limit / 2-minute shared budget / short break** tests on your PC before enabling strict restrictions.

## Troubleshooting

- If you can't find `install.bat`, extract the whole ZIP and open its inner `focusfence_windows_v5_5_studio` directory.
- If Python is missing, install Python 3.12 and reopen Command Prompt.
- If the extension is not blocking: check that the browser name matches, the pairing token was saved, your monitor is running, and `127.0.0.1:43847` is free; look at `%APPDATA%\FocusFence\focusfence.log`.
- If windows are incorrectly blocked: ensure you used a **Website** rule rather than an App rule for Chrome or Edge, and check that the extension is installed and paired.
- If the UI is unresponsive, run `safe_mode.bat` and `stop_background.bat`, then open the GUI again.

## v6.7 duration-picker field

Click any purple duration field to open the scroll wheel and press **Use this time**. The selected value should appear in the field directly, e.g., `45 min`.

**Fallback:** Right-click the duration field and choose the exact number using the standard numeric dialog. This bypasses the scroll wheel. Click **Save** in the relevant page to persist the setting.

For actual Qt paint checks after installing dependencies on Windows, run `python tests\test_time_picker_live.py`. Source-only tests in environments without PySide6 cannot validate Windows rendering.
