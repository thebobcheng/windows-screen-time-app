# FocusFence Windows v6.5 — Moving Cat + Default Colours

## New

- The nighttime city/window is static; the cat is an independent transparent sprite
  with a periodic stretch → move across the cushion → pause → return animation.
  Cat stepping and small vertical bob are independent of the scenery.
- Cat and background are bundled PNG assets; animation does not fetch any images.
- Theme → Custom colors now includes **Restore default colours**. It immediately
  resets preset, accent, background, panel, text, muted text and glass opacity to
  the app defaults, without touching rules, break durations or desktop wallpaper.
- Theme → Pixel UI controls includes **Animate the window cat**. Turn it off to
  keep the art static; existing reduced-motion preference also disables movement.

## Verification

- `tests/test_v65_cat_and_palette.py`: sprite asset and movement checks;
  palette reset preservation and persistence checks (no third-party dependencies).
- Existing compilation, rules, break, browser-bridge and simulated GUI tests.
- On-device Qt rendering must still be checked on Windows; those interactions
  cannot be proven by source/mocked tests alone.
