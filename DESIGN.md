---
name: Document lab
description: A calm review desk where scanned purchasing paperwork and its extracted data sit side by side.
colors:
  ink: "#18334b"
  ink-muted: "#456176"
  desk: "#f4f7fa"
  paper: "#ffffff"
  tray: "#eef4f8"
  hairline: "#d4dfe8"
  control-edge: "#95aabc"
  harbor-navy: "#102c43"
  viewer-slate: "#364c61"
  ledger-teal: "#05685f"
  ledger-teal-deep: "#04544d"
  teal-wash: "#e8f7f6"
  teal-tag: "#d8f3eb"
  link-blue: "#096080"
  focus-blue: "#2084ca"
  match-mint: "#d3efe4"
  match-ink: "#114f3b"
  issue-cream: "#fff9e6"
  issue-edge: "#e7c47b"
  issue-ink: "#774612"
  provisional-amber: "#8c4700"
  error-blush: "#fff2ef"
  error-edge: "#cc5b47"
  error-ink: "#882317"
typography:
  headline:
    fontFamily: "system-ui, sans-serif"
    fontSize: "clamp(1.25rem, 3vw, 1.7rem)"
    fontWeight: 700
    lineHeight: 1.2
  title:
    fontFamily: "system-ui, sans-serif"
    fontSize: "1.1rem"
    fontWeight: 650
    lineHeight: 1.45
  brand:
    fontFamily: "system-ui, sans-serif"
    fontSize: "1.2rem"
    fontWeight: 700
    lineHeight: 1.5
  body:
    fontFamily: "system-ui, sans-serif"
    fontSize: "1rem"
    fontWeight: 400
    lineHeight: 1.45
  body-app:
    fontFamily: "system-ui, sans-serif"
    fontSize: "15px"
    fontWeight: 400
    lineHeight: 1.5
  label:
    fontFamily: "system-ui, sans-serif"
    fontSize: "0.85rem"
    fontWeight: 600
    lineHeight: 1.45
  meta:
    fontFamily: "system-ui, sans-serif"
    fontSize: "0.86rem"
    fontWeight: 400
    lineHeight: 1.45
rounded:
  control: "0.4rem"
  viewer: "0.4rem"
  filter-panel: "0.6rem"
  panel: "0.8rem"
  pill: "2rem"
spacing:
  hair: "0.25rem"
  tight: "0.45rem"
  snug: "0.8rem"
  base: "1rem"
  roomy: "1.35rem"
components:
  button-default:
    backgroundColor: "{colors.paper}"
    textColor: "{colors.ink}"
    rounded: "{rounded.control}"
    padding: "0.45rem 0.6rem"
  button-default-hover:
    backgroundColor: "{colors.teal-wash}"
    textColor: "{colors.ledger-teal}"
  button-primary:
    backgroundColor: "{colors.ledger-teal}"
    textColor: "{colors.paper}"
    rounded: "{rounded.control}"
    padding: "0.45rem 0.6rem"
  button-primary-hover:
    backgroundColor: "{colors.ledger-teal-deep}"
    textColor: "{colors.paper}"
  input:
    backgroundColor: "{colors.paper}"
    textColor: "{colors.ink}"
    rounded: "{rounded.control}"
    padding: "0.45rem 0.6rem"
  panel:
    backgroundColor: "{colors.paper}"
    rounded: "{rounded.panel}"
    padding: "1rem"
  source-tray:
    backgroundColor: "{colors.tray}"
    rounded: "{rounded.panel}"
    padding: "0.65rem"
  pdf-viewer:
    backgroundColor: "{colors.viewer-slate}"
    rounded: "{rounded.viewer}"
    padding: "10px"
  state-tag:
    backgroundColor: "{colors.teal-tag}"
    textColor: "{colors.ledger-teal}"
    rounded: "{rounded.pill}"
    padding: "0.3rem 0.75rem"
  issues-panel:
    backgroundColor: "{colors.issue-cream}"
    textColor: "{colors.issue-ink}"
    rounded: "{rounded.panel}"
    padding: "1rem"
  error-banner:
    backgroundColor: "{colors.error-blush}"
    textColor: "{colors.error-ink}"
    padding: "0.85rem"
  match-chip:
    backgroundColor: "{colors.match-mint}"
    textColor: "{colors.match-ink}"
    padding: "0.15rem 0.3rem"
  nav-bar:
    backgroundColor: "{colors.harbor-navy}"
    textColor: "{colors.paper}"
    padding: "0.8rem 3vw"
---

# Design System: Document lab

## Overview

**Creative North Star: "The Evidence Desk"**

The Document lab is a clerk's desk. The original page lies on one side, the record being filled in lies on the other, and both stay on the desk together. Every surface supports one act, checking a value against the paper it came from, and nothing on screen competes with that. The PDF sits in a quiet gray-blue tray on a slate backing so the white page reads as the physical original. The extracted data sits on plain white panels with hairline edges, like forms on the desk's surface.

The mood is calm, factual and unhurried. Color is mostly absent: ink on white, a navy bar at the top, and teal only where the operator acts or where something is confirmed. Problems are stated, not shouted. Issues arrive as cream-and-amber notes and red is kept for real failures. Density is that of a working form, with readable labels, generous cell padding and clear grouping, never the cramped gray grid of a legacy ERP.

Confirmed rejections: **dense ERP grayness** (cramped grids, tiny type, no hierarchy) and **alarm-red dashboards** (turning every issue into a red warning).

**Key Characteristics:**
- Source and data side by side; the PDF never leaves the screen while data is edited.
- Flat surfaces separated by hairlines and tonal trays, never shadows.
- One filled teal action per view; everything else is outlined.
- System font throughout; hierarchy from weight and size, not from typeface changes.
- Amber for "needs a person", red only for "something failed".

## Colors

A cool, near-monochrome ink-and-paper palette with a single teal for action and confirmation, plus quiet amber and red reserved for review states.

### Primary
- **Ledger Teal** (#05685f): The action and confirmation color. Fills the one primary button per view (Sign in, Search, Queue files, Approve review), colors links on the review screen, and tints the state tag. Never used decoratively.
- **Ledger Teal Deep** (#04544d): Hover fill for the primary button only.
- **Teal Wash** (#e8f7f6): Hover background for outlined buttons and the highlight for the line-item row being edited (`tr:focus-within`).
- **Teal Tag** (#d8f3eb): Background of the pill that shows the document's state.

### Secondary
- **Harbor Navy** (#102c43): The top navigation bar only. Anchors the page and is the darkest field in the interface. Controls on it use white at reduced opacity (75% text, 35–45% borders, 10% hover fill) rather than new hues.
- **Viewer Slate** (#364c61): The backing behind rendered PDF pages, so white paper reads as an object on the desk.
- **Link Blue** (#096080): Default link color outside the review screen.
- **Focus Blue** (#2084ca): The 3px focus outline (white on the navy bar); at 20% alpha (`#2084ca33`) the page's text selection, and at 33% (`#2084ca55`) the selection color for the OCR text layer.

### Tertiary (review states)
- **Match Mint** (#d3efe4) with **Match Ink** (#114f3b): The "Match" chip marking which PO reference satisfied an exact search.
- **Issue Cream** (#fff9e6), **Issue Edge** (#e7c47b), **Issue Ink** (#774612): The "Needs attention" panel. Calm, legible, clearly different from failure.
- **Provisional Amber** (#8c4700): Bold small text (`.marker-provisional`) for "Provisional" and "Proposal pending" in search results.
- **Error Blush** (#fff2ef), **Error Edge** (#cc5b47), **Error Ink** (#882317): Save conflicts, validation errors, failed repository sync. Plain error text elsewhere uses Error Ink.

### Neutral
- **Ink** (#18334b): All body and control text.
- **Ink Muted** (#456176): Metadata, `small` text, secondary lines, search filter labels.
- **Desk** (#f4f7fa): Page background.
- **Paper** (#ffffff): Panels, controls, the rendered PDF page.
- **Tray** (#eef4f8): The source-PDF column, table headers, the search filter panel, `pre` blocks, page-group thumbnail labels.
- **Hairline** (#d4dfe8): Panel borders and table rules.
- **Control Edge** (#95aabc): Borders of inputs, selects and buttons.

### Named Rules
**The Amber Is Not Red Rule.** "Needs a person" is amber on cream; red appears only when something actually failed (a save conflict, a validation error, a sync failure). If a screen with no failures shows red, it is wrong.

**The One Teal Rule.** Ledger Teal fills at most one button per view, the action that commits the review. Teal elsewhere is text, tint or wash, never a second filled button.

## Typography

**Body Font:** system-ui, falling back to sans-serif. It is the operator's own OS font: familiar, legible at small sizes, with no loading cost. There is no display or mono family. Identifiers such as `000123-A` and amounts such as `1.2345` render in the body face, exactly as entered.

### Hierarchy
- **Headline** (700, clamp(1.25rem, 3vw, 1.7rem), ~1.2): The document's filename on the review screen and page titles ("Documents", "Batch intake").
- **Brand** (700, 1.2rem): "Document lab" in the nav bar.
- **Title** (650, 1.1rem, 1.45): Section headings and `summary` lines ("Document details", "Line items", "Page groups · …"). Panel headings in the shell use 1.2rem.
- **Body** (400, 1rem, 1.45): Review screen prose and values. The shell runs at 15px with 1.5 line-height.
- **Label** (600, 0.85rem): Field labels and table headers; table headers never wrap.
- **Meta** (400, 0.86rem, Ink Muted): Revision numbers, source pages, sync state, help text.

**The Say It in Words Rule.** State, provenance and limits are written out in plain text ("Confidence unavailable. Check values against the source pages.") rather than encoded in icons or color alone.

## Layout

- **Shell:** full-width navy bar (padding 0.8rem 3vw, 1.25rem gaps, wraps on narrow screens); `main` is centered at max 1500px with 1.5rem 2vw padding.
- **Review screen:** a two-column grid of equal halves (`minmax(0,1fr) minmax(0,1fr)`, 1rem gap). The source column is sticky (`top: .5rem`, `height: calc(100dvh - 1rem)`), so the page stays in view while the form scrolls. The form column is a single-column stack with 0.85rem gaps.
- **Header fields:** auto-fit grid, minimum column `min(13rem, 100%)`, 0.8rem gap; long text fields span every column.
- **Line items:** a scroll region capped at 60vh, with a sticky header row and sticky first column.
- **Library:** the filter form is an auto-fit grid (min 11rem columns, 0.9rem gap) on a tray panel; the results table has a 48rem minimum width and scrolls horizontally.
- **Breakpoints:** below 54rem the review grid collapses to one column and the source tray becomes a 42dvh sticky band, with form scroll margins matching. Below 32rem of viewport height the tray stops sticking (90dvh, static).
- **Rhythm:** 0.25rem hairline gaps, 0.45rem tool clusters, 0.8rem field gaps, 1rem panel padding and column gutters, 1.35rem shell panel padding.

**The Desk Stays Split Rule.** On any screen wide enough, the source and the record share the screen at equal weight. Never stack the PDF behind a tab or modal at desktop widths.

## Elevation & Depth

Fully flat. There are no `box-shadow` values anywhere in the system. Depth comes from tonal layering, from Desk to Tray to Paper, and from hairline borders. The darkest layer is reserved for the Viewer Slate behind the PDF, so the page is the only thing that seems to rest on top of anything.

**The No-Shadow Rule.** Separate surfaces with a 1px Hairline or a step in tone, never a shadow.

## Shapes

Gently rounded, consistent corners: controls, the PDF viewer and the library issue block at 0.4rem, the search filter panel at 0.6rem, content panels and `details` blocks at 0.8rem, and the state tag and nav scope label as full pills (2rem). Borders are always 1px solid; the only thicker stroke is the 3px Focus Blue outline with a 2px offset.

## Components

### Buttons
Quiet, outlined tools; one confident teal commit.
- **Default:** Paper background, Ink text, 1px Control Edge border, 0.4rem radius, 0.45rem × 0.6rem padding, 0.9rem semibold. Hover (enabled only): Teal Wash fill with teal border and text. Disabled: 50% opacity, default cursor.
- **Primary** (`.btn-primary`; `.rv-primary` on the review screen): Ledger Teal fill and border, Paper text; hover deepens to Ledger Teal Deep. One per view: "Sign in", "Search", "Queue files", "Approve review".
- **Compact** (in-heading, row tools, PDF toolbar): the same style with 0.2–0.4rem padding; PDF toolbar buttons have a minimum width of 2.15rem.
- **On the navy bar** ("Sign out"): transparent with white text and a translucent white border; hover adds a 10% white fill. Never teal.

### Inputs and Selects
Block-level, full-width form controls on Paper with a 1px Control Edge border, 0.4rem radius and 0.45rem × 0.6rem padding, under a 0.85rem semibold label with a 0.25rem gap. Line-item inputs keep a 9rem minimum width so values stay readable. Focus: 3px Focus Blue outline, 2px offset. Errors appear in the Error Banner and the issue list, not by recoloring borders.

### Navigation
A Harbor Navy bar with white links (2px underline on hover), the brand at 1.2rem bold followed by the scope label, and the user plus "Sign out" pushed to the right. Primary areas: Library, Review queue, Batches. The current area carries `aria-current="page"` and shows bold with a 2px underline offset below the text.
- **Scope label:** "Synthetic · local evaluation" in a small pill (0.8rem, white at 75%, translucent white border), shown on every page including sign-in, so the lab never reads as production.

### Panels and Disclosures
Paper sections and `details` blocks with a 1px Hairline border, 0.8rem radius and 1rem padding (0.75rem below 54rem). Secondary material (page groups, superseded documents, review history, before/after audit records) lives in nested `details`, so the main form stays short.

### State Tag and Inline Markers
- **State tag** (`.state-tag`, `.rv-tag` on review): Teal Tag pill with Ledger Teal semibold text, showing the review state ("Needs review", "Indexed") in the library's status column and the review header.
- **Match chip:** Match Mint background with Match Ink text, small padding, square corners.
- **Provisional / Proposal pending** (`.marker-provisional`): Provisional Amber, bold, 0.82rem.
- **Library issue block:** a document's issues grouped in one Issue Cream box with a full 1px Issue Edge border and 0.4rem radius; each issue links to the field, with a right-aligned "Filter" link that never wraps.

### Issues Panel and Error Banner
- **Needs attention:** Issue Cream fill, Issue Edge border, Issue Ink text, containing a list of left-aligned buttons that jump to the field or row at fault.
- **Error banner:** Error Blush fill, Error Edge border, Error Ink text, 0.85rem padding, `role="alert"`, and focusable so it receives focus after a failed save.

### Signature: Source Tray and PDF Viewer
The heart of the Evidence Desk. A sticky Tray column holds a compact toolbar (previous/next, page number, zoom out/fit/in, rotate, Open PDF ↗, Group PDF ↗). Below it the Viewer Slate well shows the page rendered on white with a transparent, selectable OCR text layer, then a live status line and a collapsible "Selectable OCR · verify against original" block. Page-group thumbnails (7.6rem wide, with tray-colored label buttons) let the reviewer jump to any original page.

### Line-Item Grid
A ruled table on Paper: Tray header row (sticky, no wrap), sticky row-number column, 0.5rem cells with Hairline rules, and editable inputs in every cell. The row in focus is washed in Teal Wash. Each row carries its primary-page evidence button (`p. N`) so the reviewer can return to the source. Tables and inputs use tabular figures; the library's Amount column is right-aligned and never wraps, and values keep their extracted precision (no reformatting to a fixed number of decimals).

## Do's and Don'ts

### Do:
- **Do** keep the source tray (#eef4f8) and the PDF on the Viewer Slate (#364c61) visible beside any editable data at widths above 54rem.
- **Do** give every extracted value a route back to its source page (`p. N` evidence buttons, page links in search results).
- **Do** use outlined default buttons (Paper, 1px #95aabc, 0.4rem radius) and fill only the single committing action with Ledger Teal (#05685f).
- **Do** show "needs a person" states in Issue Cream (#fff9e6) / Issue Edge (#e7c47b) / Issue Ink (#774612).
- **Do** separate surfaces with 1px Hairline (#d4dfe8) borders and tonal steps (Desk → Tray → Paper).
- **Do** keep the 3px Focus Blue (#2084ca) outline with a 2px offset on every focusable element.
- **Do** write state, provenance and limits in plain words beside the value.
- **Do** set `font-variant-numeric: tabular-nums` on tables and inputs, and right-align amount columns.

### Don't:
- **Don't** drift into dense ERP grayness: no cramped grids, sub-0.85rem labels, or tables without the 0.5rem cell padding and sticky headers.
- **Don't** build an alarm-red dashboard: never use the Error palette (#fff2ef / #cc5b47 / #882317) for issues, missing values or provisional states.
- **Don't** add `box-shadow` elevation; the system is flat.
- **Don't** fill more than one button per view with teal, or introduce new accent hues.
- **Don't** hide the original PDF behind tabs, modals or a separate page while the operator is editing its data.
- **Don't** introduce a second typeface; system-ui carries every role.
