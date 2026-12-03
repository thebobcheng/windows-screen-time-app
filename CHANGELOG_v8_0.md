# FocusFence v8.0 — Nocturne redesign

A complete visual redesign. Every feature, rule and setting works as before;
only the look, fonts, motion and the Theme page are new.

## Look
- New dark design system shared by the main window, popups, break screens,
  timers, dialogs, switches, buttons and rule cards. Light colours are used only
  for text and small highlights; nothing has a white or bright background.
- Seven themes: **Midnight** (default), **Aurora**, **Deep Sea**, **Ember**,
  **Rosewood**, **Forest** and **Graphite**. Each sets the whole palette
  (background, cards, two accent colours, text), not just one accent.
- Custom colours: accent, second accent, background, cards and text. If you
  pick a very bright background or card colour, it's darkened automatically
  so the app stays readable.
- Sidebar: cleaner navigation with an accent marker for the current page, and
  a ring showing today's screen time against your daily limit. It replaces the
  pixel-city picture.
- Page headers are painted cards with a soft glow instead of pixel artwork.
- Tabs use an underline style, inputs are softer, scrollbars thinner, and
  progress bars use the theme's gradient.

## Fonts
- **Modern** (Segoe UI Variable), **Geometric** (Bahnschrift) or **Mono**
  (Cascadia Code). The old pixel/Consolas look is retired.
- Corners: **Round**, **Soft** or **Square**. Outline width is 1–3 px.

## Motion and effects
- Animated dashboard header: slow aurora ribbons, twinkling stars, and a moon
  at night or a sun by day, all in your theme colours. It replaces the cat
  animation and runs only while the header is visible.
- Pages fade in when you switch between them.
- Gradients and glow on primary buttons, progress bars and the activity chart.
  This can be turned off for a flat look.
- **Reduce all motion** turns every animation off.
- New activity chart: rounded gradient bars, with the current hour labelled.

## Upgrading
- On first launch, your existing theme moves to the closest new palette:
  Violet → Midnight, Emerald → Aurora, Cyan → Deep Sea, Amber → Ember,
  Rose → Rosewood, Ice → Graphite. A custom accent colour is kept. This happens
  once; later changes are saved as normal.
- The in-app pixel background option is retired. The optional night-city
  desktop wallpaper is still under **Theme → Desktop wallpaper**.

## Tests
- New `tests/test_v80_design.py` (run by `selftest.bat`) checks that every
  palette stays dark and readable, the one-time migration, and stylesheet
  coverage. It also runs the painted header, chart, ring, page banners and theme
  cards with a recording painter at normal, cramped and tiny sizes.
- How the design actually looks on screen still needs checking on Windows.
