# GreenOrb design

Map-first, dark glass. The Earth sits behind everything and panels float over it as frosted glass.
Every figure stays traceable to the page it came from.

## Brand
- Logo files are in `docs/brand/`. In the app, use `<Logo />` (wordmark; its text takes `currentColor`) and `<Orb />` from
  `src/components/Logo.jsx`. Never redraw, recolour or stretch the orb. Its gradient is #00FF19 to #14A022.
- Favicon and app icon: `public/favicon.svg` (the orb on #0C130E).

## Colour (tokens in `src/styles/global.css`)
| Token | Value | Use |
|---|---|---|
| `--bg` | #0C130E | Page ground |
| `--glass` | rgba(17,25,19,.68) + blur 22px | Panels, top bar, rail |
| `--card` | rgba(255,255,255,.045) | Cards inside panels |
| `--ink` / `--text` / `--muted` | #F1F5EE / #C9D2C9 / #8F9B91 | Headings / body / secondary |
| `--lime` | #C6F36B | Selection, primary action, source chips. Use it once per view for emphasis. |
| `--good` | #47D764 | "Good" states and decreases in emissions |
| `--amber` / `--red` | #F2B54D / #F27466 | Flag severity and increases in emissions |

## Type
Manrope (400–700) only, with tabular figures everywhere. Sentence case. No all-caps labels, no monospace labels.

## Shape
Panels have a 24px radius, inner cards 16px, and controls are pills (999px). Panels get one soft shadow.

## Layout
- **Overview (`/`):** a full-screen interactive globe.
  - Right column: portfolio overview, review queue, recently read.
  - Bottom: scope mix and emissions by sector.
  - The layer switch (Flags / Disclosure / Emissions) colours the markers.
  - Clicking a marker flies to it and opens a place card listing the companies there.
- **Other pages:** glass panels over `public/backdrop.webp`, a dimmed still of the same globe.
- **Navigation:** a floating icon rail that shows its labels on hover. On phones it becomes a bottom tab bar.

## Honesty rules
- Companies with only a country are drawn at the country, grouped into one marker, never scattered to fake positions.
- Each extracted figure shows its source page (`p. 47` chip) and how it was read, with a confidence value.
- Charts say what they aggregate ("latest year per company").

## Motion
- A single staggered rise for the overview panels on load.
- The globe flies to a place when it is selected.
- Hover states on bars and markers.
- Everything respects `prefers-reduced-motion`.

## Data density (added December 2026)
The identity above stays. These rules raise how much a screen says without adding decoration.

- **Statements, not tiles.** A company's figures are one table: a column per fiscal year (up to five), then
  change on the previous year, a trend line, compound growth and the source. Use `<Statement />`
  (`src/components/Statement.jsx`); do not add KPI cards for numbers the table already holds.
- **Dense tables** (`.table.dense`): 7px row padding, tabular figures, right-aligned numbers, units in the
  row's sub-line rather than in every cell. One hairline separates the year columns from the derived ones.
- **Every figure is a link** to the page it was read from (`.cell-link`, dotted underline, lime on hover).
  The full-precision value and the page are in the tooltip.
- **Trend lines** (`<Sparkline />`): 72 by 20, one muted stroke, a lime dot on the latest year. A missing
  year breaks the line; it is never bridged.
- **Changes** (`<Delta />`): green when the direction is good for that metric (a fall in emissions, a rise in
  renewable share), red when not, muted for revenue and headcount. When two years are not comparable
  (a gap, a boundary switch) show "n/c" with the reason in the tooltip, never a number.
- **Marks:** a small amber `r` after a figure that a later report restated. "derived from sourced figures"
  in the sub-line for anything GreenOrb computed.
- Charts are plain SVG. No chart library for lines and bars a table cell can carry.
