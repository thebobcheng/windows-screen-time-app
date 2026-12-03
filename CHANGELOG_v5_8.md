# FocusFence v5.8 Polished Edition

## New interaction design
- Touch-inspired, center-highlight scroll wheel to choose durations. Click a time field to open it, spin the wheel, or type an exact number.
- Animated, flat arcade buttons with quick hover color interpolation, hand pointer and tactile pressed state. Zero custom drop shadows.
- Guided Add Application and Add Website modal sheets: process/website, title, daily minutes, blocking action, entry gate and typed override.
- Existing Rules lists remain editable; select a rule and choose **Choose time limit** to edit via the wheel.
- Break warning dialog has an easier-to-read centered hierarchy and 2×2 action button layout; automatic close behavior is preserved.
- Auto-dismiss reminder windows use the same dark palette and clean dismiss button.
- Organized Apps and Websites pages with two separate action rows to avoid squashed buttons.
- Color accents follow saved theme; motion can be disabled with `appearance.reduced_motion` in configuration.

## Compatibility
- No changes to usage/accounting, break scheduling, app detection, browser bridge, or recovery semantics.
- Existing `%APPDATA%\FocusFence` config remains compatible with v5.7.
- Wheel-time selectors are PySide6 widgets; `PySide6>=6.6` is already in `requirements.txt`.
- Desktop Qt and browser behavior need real Windows testing; the automated checks do not certify native rendering.
