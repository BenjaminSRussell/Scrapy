# Control Center accessibility checklist (#1054)

Use for every dashboard PR:

- [x] All controls reachable and operable by keyboard (Tab / Shift+Tab / Enter / Space) — Tabs follow the WAI-ARIA tabs pattern: roving tabindex, Arrow/Home/End (#153). `?` opens the shortcut map when focus is not in a field; Esc or Close dismisses it (#1008)
- [x] All controls reachable and operable by keyboard (Tab / Shift+Tab / Enter / Space) — Tabs follow the WAI-ARIA tabs pattern: roving tabindex, Arrow/Home/End (#153). The crawl profile picker is a select-only combobox: Arrow/Home/End move, Enter/Space choose, Escape closes (#1001).
- [x] Visible focus indicator on every interactive element — `:focus-visible` rings outside forced-colors too (#343)
- [ ] Buttons/links have accessible names (text or `aria-label`)
- [ ] Toggle buttons expose `aria-pressed`; tabs expose `aria-selected`
  - Activity level chips are toggle buttons (`aria-pressed`). The count is in the button name, and a pressed chip uses a thicker border as well as colour (#1027).
- [ ] Text contrast ≥ 4.5:1 (3:1 for large text / UI chrome)
  - Dark scheme (#946): `prefers-color-scheme: dark` and the Dark mode toggle (`cc.colorScheme` in localStorage). Body text stays on tokens at ≥ 4.5:1. Chart series use a lighter palette at ≥ 3:1 on the dark card. The brand gradient is unchanged so white topbar text keeps its contrast.
- [ ] Status changes announced via `role="status"` / `aria-live="polite"` (not spammy)
  - Accessibility audit (#950) is off until the refresh-bar toggle is pressed. The count is announced in `#a11y-audit-status`. Findings are text plus an outline, not colour alone. Export downloads JSON. axe-core is optional.
  - Activity items: only the new item is spoken, via the always-present `#activity-announce` region (additions only, identical repeats at most once per 5 min). The visual feeds are `aria-live="off"` because they re-render wholesale (#962).
  - Activity search (#1028): `#activity-filter-status` (polite) announces the match count only. The log itself stays `aria-live="off"`. Clear search is a button, and Escape in the field also clears it.
- [ ] Charts have a text alternative (data table / caption)
- [ ] No information conveyed by color alone
- [x] Respects `prefers-reduced-motion` — hover lift, pulse, flash, loading shimmer, the shared `.skeleton` block (static gray, no pulse), and the job-started check off (#341, #1025, #1022). The sticky topbar uses a solid fill instead of the gradient, with no shadow animation (#985). The optional danger chime stays silent under reduced motion and under a mute preference, and is off until opted in (#1037).
- [x] Optional leave confirmation is a native checkbox (off until opted in, named by its label) plus the browser `beforeunload` dialog, and only while metrics are in error or a recent danger row is on screen (#973).
- [x] Works at 360px width without horizontal page scroll — checked at 360/375/768/1024 on every tab; topbar stats wrap instead of hiding (#155)
- [x] Forced-colors / Windows High Contrast: cards, tabs, active stage and status stay distinguishable via borders and system colours (`@media (forced-colors: active)`, #982)
- [x] Landmarks (`header`, `nav`, `main`, `footer`) and an h1 → h2 heading outline (#332). The operator footer lives in the refresh bar, outside the tab panels, so it stays visible on every tab (#970).
- [x] Print / PDF snapshot drops the purple top bar and tab chrome, expands every section in black text, and keeps charts at a fixed height (`@media print`, #974)
- [x] Landmarks (`header`, `nav`, `main`) and an h1 → h2 heading outline (#332)
- [x] Decorative icons are inline SVG with `aria-hidden`; tabs, health tiles, and the title mark do not use emoji glyphs (#1049)
- [x] Job/config text inputs and selects are 44px tall, and each label is tied with `for`/`id` (#993)
- [x] Loading, stale and error states are text, not just colour or zeros (#351, #352, #362)
- [x] Job-history sort headers are buttons inside `<th>` with `aria-sort`. Tab to a header; Enter or Space cycles ascending, then descending, then unsorted; Arrow Left/Right move between headers without wrapping; Home/End jump to the ends. Empty tables keep the header and a text row (#1023).
- [x] `dir=rtl` keeps the topbar and tabs usable — logical inline margins; arrow keys follow the writing direction. Smoke test in README (#1026)
- [x] Job detail drawer is a modal dialog with a name, labelled placeholder fields, and keyboard dismiss that returns focus to the opener (#998)
- [x] First-visit tour (#1021) is keyboard operable (Next, Back, Skip, Done, Escape) and is not required to use the dashboard. The coach mark is a ring plus the checklist text, not colour alone.
