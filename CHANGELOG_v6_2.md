# FocusFence v6.2 — Pixel Atlas

## Appearance

- Added 34 **bundled, hand-drawn pixel-art icons** for popular apps and websites. Icons are offline PNG assets, not downloaded on the user's machine. Unknown targets use a generic pixel shield.
- Replaced segmented table-style row painting with **rounded, unified arcade tiles** on Applications, Websites, and Timeline. Existing Qt table selection, data roles, and double-click-to-edit remain intact.
- Added small, color-coordinated **category pills** (Video, Social, Gaming, Work, Study, etc.) beside the title/subtitle inside each tile.
- Extended the category styling to **Dashboard → Most Used Today** with matching pixel sprites and labels.
- Preserved solid themes, no gradients, and zero drop shadows. Reduces repeated dashboard tile updates by throttling badge/icon refresh to the existing 8-second visualization cadence.

## History behavior

- Short adjacent pieces of the same activity are combined **before** filtering noise, preserving small consecutive visits that would previously disappear.
- Visits within five minutes can be grouped; the inactive gap is **not counted** toward screen time. Switching to a different app starts a separate visible item.

## Testing

- New `tests/test_pixel_atlas_v62.py` uses only the Python standard library; it checks artwork count/size, brand/category mapping, history merging, and UI wiring.
- Existing source, mock-Qt, rule, browser bridge, and break regression tests retained.
- Native Windows PySide6 rendering, exclusive fullscreen, and real browser-enforcement behavior are **not validated** in the build environment.

## Installation

Stop any older FocusFence background monitor; extract this ZIP; run `install.bat`, `selftest.bat`, and `run_gui.bat`. Do not mix files from older versions. Existing data remains in `%APPDATA%\FocusFence`.
