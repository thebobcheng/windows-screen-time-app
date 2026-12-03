# v6.3 — Controls & Timeline Fix

- Fixed time picker fields going blank by avoiding self-referential text refresh.
- Added visible numeric/unit refresh after wheel selection and suffix changes.
- Standardized checkbox UI using animated toggle switches across the application.
- Reorganized Breaks and Reminders toggles into compact, right-aligned settings rows.
- Fixed the BREAKS header switch width so its click target stays visible.
- Rule cards now use a stretching first column and fixed time-limit column.
- Timeline stitches nearby visits to the same app/site across intervening windows within 5 minutes, without counting inactive gaps; sorts by last activity.
- Added regression checks for numeric text, visibility/wiring, responsive columns, and history merging.
