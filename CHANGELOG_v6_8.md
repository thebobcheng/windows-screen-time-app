# FocusFence v6.8 — Smart Break Cycles + Idle Reset

- **Choose your long-break strategy:** in the **Breaks → Long breaks + reminders → Long Breaks** card, select **After active minutes (align with short breaks)** or **Replace every Nth short break**. Duration and warning settings are retained.
- **No close-together breaks:** when normal short breaks are enabled, a long break never interrupts the work interval in between short breaks; it replaces the first short-break slot at/after the long active-use threshold, or replaces every Nth slot in count mode.
- **Keep minutes mode:** if regular short breaks are turned off, `after_minutes` mode still starts a long break after active-use minutes. Count mode requires regular short breaks.
- **Idle work sessions:** on by default, pausing when inactive and resetting the short and long countdowns after 5 consecutive minutes without input, asleep, or locked. The new countdown begins only on renewed active use. This does NOT delete daily usage statistics, rules, reminders, or break history.
- **Configurable idle reset:** Breaks → Break Timing → Reset countdown after inactivity and Reset after idle (default 5 minutes). The general tracking idle pause is separate.
- **Long warning popups:** clarify that a long break is coming, including correct Start long break now behavior.
- **Session timers:** continue to count only active use; independent session-timer breaks remain separate.
- **Safety:** changes apply to the current work cycle without modifying previous settings or history; existing `%APPDATA%\FocusFence` configuration is migrated via defaults.

## Examples

- Short every 20 min, long after 50 active min → short 20, short 40, **long 60**, short 80.
- Short every 20 min, long every 3rd slot → short 20, short 40, **long 60**, short 80, short 100, **long 120**.
- After 5 minutes idle: timers reset, warnings close, and remain ready until active use resumes.

## Testing

All isolated scheduling, countdown, CLI simulation and GUI-mock tests passed. Native Windows/PySide6 appearance and popup interaction must still be checked on a Windows machine. Run `selftest.bat` after extracting.
