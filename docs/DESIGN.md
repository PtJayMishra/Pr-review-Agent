# pr-review: UI design specification
Backend facts below (statuses, penalties, report fields) were read from `src/pr_review` on 28 Dec 2026. "[J]" marks my own judgement; everything in section 10 with a URL is sourced.

## 1. Direction
The interface is a review sheet, not a marketing dashboard: one column, ruled rows, line numbers in a gutter, and the verdict in words before the number. The backend score is a public formula (100 minus 40, 20, 7 or 2 per critical, high, medium or low finding), so we show the arithmetic instead of a mysterious gauge. Neutrals are cool grey-green paper and ink; the only action colour is petrol. Colour otherwise means severity or outcome, never decoration.

**Signature: the deduction strip.** A 100-unit horizontal bar. Full-height ink is the score that is left; each finding cuts away a piece on the right, as wide as its penalty, shown lower than the ink and filled in its severity colour and pattern. Under it is the sum: `100 − 40 − 20 − 7 − 2 = 31`. It appears large on the review, tiny in the recent list, and nowhere else. The rest stays quiet: no gradients, no card grid, no decorative icons, no shadows except on layers that float.

## 2. Colour tokens
```css
:root { color-scheme:light;
  --bg:#f7f9f8; --surface:#ffffff; --sunken:#eef1f0; --selected:#e2eff2;
  --border:#d7dad9; /* separators only */ --control:#7c8481; /* control borders */
  --text:#1a211e; --text-muted:#4f5653; --text-subtle:#5f6563;
  --accent:#0b6178; --accent-hover:#084c5f; --on-accent:#ffffff; --focus:#0b6178;
  --critical:#8f1239; --critical-bg:#fbe9ee; --critical-border:#c9426b; --critical-fill:#7a0f30; --on-critical:#ffffff;
  --high:#a83c00;     --high-bg:#ffeedd;     --high-border:#cc6a2b;     --high-fill:#b03c00;
  --medium:#7a5200;   --medium-bg:#fdf3c4;   --medium-border:#a07a14;   --medium-fill:#ac8000;
  --low:#4f5b66;      --low-bg:#eaeef2;      --low-border:#7b8794;      --low-fill:#7b8794;
  --success:#1d6f4a;  --success-bg:#e6f6eb;  --success-border:#2b9a66;
  --danger:#c02429;   --danger-bg:#feebec;   --danger-border:#dc3e42; --danger-fill:#c02429; --danger-hover:#a01b20; --on-danger:#ffffff;
  --scrim:rgb(26 33 30 / .45); --shadow:0 8px 24px rgb(26 33 30 / .16);
}
:root[data-theme="dark"] { color-scheme:dark;
  --bg:#171918; --surface:#202221; --sunken:#101211; --selected:#173239;
  --border:#373b39; --control:#7d8985;
  --text:#eceeed; --text-muted:#bcc4c1; --text-subtle:#adb5b2;
  --accent:#6cc5d9; --accent-hover:#8fd6e6; --on-accent:#0b1e24; --focus:#6cc5d9;
  --critical:#ff9db5; --critical-bg:#45182a; --critical-border:#d4587c; --critical-fill:#e8486b; --on-critical:#2a0711;
  --high:#ffa66b;     --high-bg:#3f220d;     --high-border:#c26a30;     --high-fill:#f08a45;
  --medium:#f0d264;   --medium-bg:#352a08;   --medium-border:#9c7f22;   --medium-fill:#f0d264;
  --low:#b4c0cc;      --low-bg:#28303a;      --low-border:#74818f;      --low-fill:#a9b7c6;
  --success:#5fd39a;  --success-bg:#132d21;  --success-border:#33a06c;
  --danger:#ff9592;   --danger-bg:#3b1219;   --danger-border:#dc5052; --danger-fill:#ff9592; --danger-hover:#ffb3b0; --on-danger:#2a0a0c;
  --scrim:rgb(0 0 0 / .6); --shadow:0 8px 24px rgb(0 0 0 / .5);
}
```
Theme: follow `prefers-color-scheme` by default. Set `data-theme` on `<html>` from an inline script before first paint; the choice (System, Light, Dark) lives in Settings.

**Usage rules.** `--border` is never the only boundary of a control; use `--control`. `-fill` is for strip segments and the critical badge, never for text. `--danger` means an error or a delete, `--critical` means a severity; do not swap them. Text on a tint uses `--text`, `--text-muted` or that tint's own text colour.

### Measured contrast (WCAG 2.2 formula, computed by script)
Each cell is light / dark.

| Text (≥ 4.5) on | bg | surface | sunken | selected |
|---|---|---|---|---|
| text | 15.51 / 15.16 | 16.40 / 13.73 | 14.43 / 16.14 | 13.95 / 11.61 |
| text-muted | 7.12 / 9.93 | 7.53 / 9.00 | 6.63 / 10.57 | 6.41 / 7.61 |
| text-subtle | 5.63 / 8.44 | 5.95 / 7.64 | 5.24 / 8.98 | 5.06 / 6.46 |
| accent | 6.63 / 8.94 | 7.01 / 8.10 | 6.17 / 9.52 | 5.96 / 6.85 |
| accent-hover | 8.99 / 10.88 | 9.51 / 9.85 | 8.36 / 11.58 | 8.08 / 8.33 |
| success | 5.80 / 9.48 | 6.13 / 8.59 | 5.39 / 10.09 | 5.22 / 7.26 |
| danger | 5.63 / 8.38 | 5.96 / 7.59 | 5.24 / 8.92 | 5.07 / 6.42 |
| critical | 8.58 / 9.04 | 9.08 / 8.19 | 7.99 / 9.62 | 7.72 / 6.92 |
| high | 6.00 / 9.19 | 6.34 / 8.32 | 5.58 / 9.78 | 5.39 / 7.04 |
| medium | 6.55 / 11.87 | 6.92 / 10.75 | 6.09 / 12.63 | 5.89 / 9.09 |
| low | 6.57 / 9.55 | 6.95 / 8.65 | 6.12 / 10.17 | 5.91 / 7.32 |

| Tint | own colour as text (≥ 4.5) | text | text-muted | accent link | border on tint (≥ 3) | border on surface | border on bg |
|---|---|---|---|---|---|---|---|
| critical-bg | 7.78 / 7.58 | 14.05 / 12.72 | 6.45 / 8.33 | 6.01 / 7.50 | 4.02 / 3.87 | 4.69 / 4.18 | 4.44 / 4.62 |
| high-bg | 5.59 / 7.55 | 14.47 / 12.46 | 6.64 / 8.16 | 6.18 / 7.35 | 3.27 / 3.73 | 3.71 / 4.11 | 3.51 / 4.54 |
| medium-bg | 6.19 / 9.49 | 14.68 / 12.13 | 6.74 / 7.94 | 6.27 / 7.15 | 3.55 / 3.68 | 3.97 / 4.17 | 3.76 / 4.60 |
| low-bg | 5.96 / 7.21 | 14.07 / 11.45 | 6.46 / 7.50 | 6.01 / 6.75 | 3.14 / 3.35 | 3.66 / 4.02 | 3.46 / 4.44 |
| success-bg | 5.47 / 7.91 | 14.64 / 12.65 | 6.72 / 8.28 | 6.26 / 7.46 | 3.17 / 4.48 | 3.55 / 4.87 | 3.36 / 5.37 |
| danger-bg | 5.19 / 7.75 | 14.30 / 14.01 | 6.57 / 9.18 | 6.11 / 8.26 | 3.81 / 4.13 | 4.37 / 4.05 | 4.13 / 4.47 |

| UI (≥ 3) on | bg | surface | sunken | selected |
|---|---|---|---|---|
| control | 3.63 / 4.87 | 3.84 / 4.41 | 3.37 / 5.18 | 3.26 / 3.73 |
| focus | 6.63 / 8.94 | 7.01 / 8.10 | 6.17 / 9.52 | 5.96 / 6.85 |
| critical-fill | 10.25 / 4.69 | 10.83 / 4.25 | 9.53 / 4.99 | not used |
| high-fill | 5.69 / 7.09 | 6.01 / 6.42 | 5.29 / 7.55 | not used |
| medium-fill | 3.40 / 11.87 | 3.59 / 10.75 | 3.16 / 12.63 | not used |
| low-fill | 3.46 / 8.64 | 3.66 / 7.83 | 3.22 / 9.20 | not used |

Text on fills (≥ 4.5): on-accent on accent 7.01 / 8.67, on accent-hover 9.51 / 10.55; on-danger on danger-fill 5.96 / 8.69, on danger-hover 7.86 / 10.75; on-critical on critical-fill 10.83 / 4.90. Focus ring on tints: critical 6.01 / 7.50, high 6.18 / 7.35, medium 6.27 / 7.15, low 6.01 / 6.75, success 6.26 / 7.46, danger 6.11 / 8.26. Incomplete block (strip pieces on medium-bg, ≥ 3): critical-fill 9.69 / 3.75, high-fill 5.38 / 5.67, medium-fill 3.22 / 9.49, low-fill 3.28 / 6.91, control border 3.43 / 3.90.
Weakest text pair is 4.90:1; weakest UI pair is 3.14:1. Disabled controls are exempt but must stay readable. Any pair not listed needs a new calculation.

### Severity without colour
| Severity | Word | Icon (16px, stroke, `currentColor`) | Badge | Strip pattern |
|---|---|---|---|---|
| critical | Critical | octagon with bar | solid `-fill`, `--on-critical` text | solid |
| high | High | triangle with bar | tint + 1px border | wide diagonal stripes |
| medium | Medium | diamond | tint + 1px border | thin vertical lines |
| low | Low | circle outline | tint + 1px border | dots |

The word is always visible. Draw patterns as gradients in `--surface` over the fill, keeping at least 3px of solid fill between lines so the listed ratios still hold. Separate segments with a 2px gap. The medium tint doubles as the warning tint. I simulated full protanopia and deuteranopia (Machado 2009 matrices, coefficients from memory) and measured OKLab distance ×100 between every pair of fills: the smallest is 10.6 in light (high/medium, deutan) and 11.6 in dark (critical/high, deutan). That is distinguishable, but the pattern, icon and word are what we rely on. [J: patterns, shapes, the 10 threshold]

## 3. Typography
One family for interface and code. It was drawn for legibility, with letterforms that keep similar characters apart, which suits reading code line by line.
- UI: **Atkinson Hyperlegible Next**, package `@fontsource-variable/atkinson-hyperlegible-next`
- Code: **Atkinson Hyperlegible Mono**, package `@fontsource-variable/atkinson-hyperlegible-mono`
- Both are OFL-1.1, weights 200-800, version 6.0.0 on npm. The Latin files are 33 KB and 17 KB. Import the package root once in the app entry.
```css
--font-ui:"Atkinson Hyperlegible Next Variable",system-ui,sans-serif;
--font-code:"Atkinson Hyperlegible Mono Variable",ui-monospace,Consolas,monospace;
```
| Token | Size / line | Weight | Use |
|---|---|---|---|
| `verdict` | 36/40, mobile 28/32 | 700, tracking -0.02em | Verdict words, score |
| `title` | 24/32, mobile 20/28 | 650 | Page title, PR title |
| `section` | 18/28 | 650 | Agent group, dialog title |
| `body` | 16/24 | 400 | Explanations, inputs |
| `ui` | 15/20 | 500 | Buttons, row titles, labels |
| `small` | 13/20 | 450 | Metadata, help, badges (600) |
| `code` | 14/22, mobile 13/20 | 400 | Code, paths, SHAs |

Set sizes in rem. Prose is at most 68ch. Numbers in counts, scores and the sum use `font-variant-numeric: tabular-nums`. Mono is only for things copied from code: paths, SHAs, code, repository names. Sentence case everywhere. Turn ligatures off in code.

## 4. Space, radius, border, elevation
- Space: `--s1:4px --s2:8px --s3:12px --s4:16px --s5:24px --s6:32px --s7:48px --s8:72px`. Tight inside a row, 24 between related blocks, 48 between sections.
- Radius: `--r-tag:3px` badges and strip ends; `--r-control:6px` buttons, inputs, code blocks; `--r-layer:10px` dialogs and toasts. Lists and page sections have none.
- Border: 1px `--border` separators; 1px `--control` controls; 2px for a checked or errored control.
- Elevation: flat page. `--shadow` only on dialogs and toasts. The sticky bar uses a 1px top border on `--surface`.
- Content width: 960px (review, dashboard), 640px (settings). Page padding 32px, 16px below 640px.
- Breakpoints: 640px and 960px. Layer order: sticky bar 10, toast 20, dialog 30.
- Focus: `outline:2px solid var(--focus); outline-offset:2px` on `:focus-visible`, on every interactive element.
- Targets: controls 40px high, 44px below 640px. Never below 24×24.

## 5. Screens
**App header** (signed in): 56px, `--bg`, bottom border. Left: `pr-review` in mono 600, links to the dashboard. Right: Settings, account menu (Log out). No sidebar: there are only two destinations.

### 5.1 Log in / sign up
```
Desktop                                              375px
+--------------------------------------------------+ +----------------------+
| pr-review                                        | | pr-review            |
|  Log in                 Example review           | | Log in               |
|  Email                  Needs changes     71/100 | | Email                |
|  [____________________] [######### ink ###|//||:]| | [__________________] |
|  Password               100 − 20 − 7 − 2 = 71    | | Password             |
|  [______________][Show] High    src/auth.py:42   | | [____________][Show] |
|  [Log in]               Token compared with ==   | | [      Log in      ] |
|  New here? Create an account                     | | Create an account    |
+--------------------------------------------------+ +----------------------+
```
Form column 360px, left-aligned. The example is static, labelled "Example review", `aria-hidden` and hidden below 960px. Log in and sign up are separate URLs with the same layout. Sign up adds the password rule as help text before any error.
States: submitting (button busy, fields read-only), field error (under the field, focus moves to the first bad field), wrong credentials (one message above the form that does not reveal which part was wrong), server unreachable, session expired ("You were logged out. Log in to continue.", then return to the original URL).

### 5.2 Dashboard
```
Desktop                                                        375px
| Review a pull request                                     |  | Review a pull request   |
| Pull request URL                                          |  | Pull request URL        |
| [https://github.com/owner/repo/pull/123]  [Start review]  |  | [_____________________] |
| Nothing is posted to GitHub until you submit.             |  | [    Start review     ] |
| Recent reviews                                            |  | Recent reviews          |
| --------------------------------------------------------- |  | ----------------------- |
| Fix token refresh race    Waiting for you  [##|=|/:] 31   |  | Fix token refresh race  |
| acme/api#482              4 findings               2 h    |  | acme/api#482        2 h |
| --------------------------------------------------------- |  | Waiting for you      31 |
| Add CSV export            Running                  now    |  | [######|====|//|:]      |
```
The whole row is one link, rows separated by rules. Order by last update, but `awaiting_approval` first because it needs the user [J]. Status is icon plus words (section 6). The mini strip is 96×8px, solid fills without patterns, pieces 5px high, `aria-hidden`; the score is text. Show 20, then "Show older reviews".

- **No token:** a bordered notice above the input: "Add a GitHub token to start" with a [Add token] button. The URL field stays usable, but Start review leads to Settings and keeps the URL for the return.
- **Empty:** below the heading, "No reviews yet. Paste a pull request URL above to start one." No illustration.
- **Loading:** four skeleton rows after 1s; the URL input works at once.
- **List error:** inline message with [Try again]; the input remains usable.
- **URL error:** under the input, text preserved. Validate on submit, clear on edit.
- **Starting:** button busy, then go to the review page. If this commit was already reviewed, open that review and show the toast "You already reviewed this commit."

### 5.3 Review detail: running
```
| Reviewing                                  Elapsed 0:48   |
| [ empty outlined strip                                  ] |
| The score appears when all three agents finish.           |
| (tick)  Bug        Finished, 3 findings                   |
| (spin)  Security   Analysing, 2 of 4 parts                |
| (tri)   Style      Failed, trying again                   |
| You can leave this page. The review keeps running.        |
```
The PR header sits above, as in 5.4. Three ruled rows, not three cards: same anatomy at 375px, with the status wrapping under the agent name. Do not show findings early; they are not validated or merged yet. No sticky bar while running. Elapsed time updates visually each second but is not announced. Before the agents start, show "Fetching the pull request" above three waiting rows; after they finish, "Checking and merging findings".

### 5.4 Review detail: conclusion
```
Desktop                                                          375px
| Fix token refresh race                                      |  | Fix token refresh race     |
| acme/api#482 at 9f3c1ab, by mira         View on GitHub     |  | acme/api#482 at 9f3c1ab    |
| Critical issues                                  31 / 100   |  | Critical issues            |
| Fix the critical findings before merging.                   |  | 31 / 100                   |
| [#### ink ####|======= 40 =======|/// 20 ///|| 7 ||:2]      |  | [#######|=====|///|||:]    |
| 100 − 40 − 20 − 7 − 2 = 31                                  |  | 100 − 40 − 20 − 7 − 2 = 31 |
| [1 Critical] [1 High] [1 Medium] [1 Low] [All]              |  | [1 Critical] [1 High]      |
| 12 of 14 files reviewed. Show the 2 skipped                 |  | [1 Medium]   [1 Low] [All] |
| Bug        No findings                                      |  | Bug        No findings     |
| [x] Security   2 findings                                   |  | [x] Security   2 findings  |
| ----------------------------------------------------------- |  | -------------------------- |
| [x]  42 | (oct) Critical   Token written to the log      v  |  | [x] (oct) Critical       v |
|         | src/auth/session.py:42                            |  |     Token written to log   |
| [x]  88 | (tri) High       Signature check can be skipped v |  |     src/auth/session.py:42 |
|         | src/auth/jwt.py:88-93                             |  | -------------------------- |
| [-] Style      2 findings                                   |  | [-] Style      2 findings  |
|=============================================================|  |============================|
| 3 of 4 selected       [Cancel review] [Submit 3 findings]   |  | 3 of 4 selected            |
                                                                 | [Cancel review] [Submit 3] |
```
Order: PR header, verdict block, outcome or incomplete notice, findings by agent (Bug, Security, Style, the same order as while running), then a collapsed "Discarded by the checks" list from `report.rejected`. Within an agent, sort by severity, then path and line. Every finding starts ticked [J]; the user unticks what they disagree with. Agents with no findings still get a heading and "No findings."

**States of this page**

| State | Verdict area | Findings | Bar |
|---|---|---|---|
| Loading / load error / not found | Skeleton (title, strip, 4 rows) / "This review could not be loaded." [Try again] / "No review at this address." | - | Hidden |
| `awaiting_approval` | Full verdict | Editable ticks | Cancel, Submit |
| Incomplete | See below | Editable ticks | Same, with a warning line |
| No findings | "Good", 100/100, full ink strip | "No issues found in 12 files." | [Submit summary] |
| Nothing to review | `coverage.files_reviewed` is 0: heading only, no score or strip | Skipped files with reasons | [Submit summary] |
| `publishing` | Unchanged | Ticks locked | "Posting to GitHub", both disabled |
| `published` | Success notice, "Posted to GitHub", link | Read-only, each "Posted" or "Not posted" | Replaced by the notice |
| `rejected` | Neutral notice: "Review cancelled. Nothing was posted." | Read-only, dimming not used | None |
| `stale` | Medium-tint notice: "The pull request changed" + reason | Read-only if a report exists | [Review latest commit] |
| `interrupted` | Medium-tint notice: "Review paused" + reason, agent rows as they stood | Read-only if a report exists | [Resume review] |
| `failed` | Danger notice: "Review failed" + reason. No score, no strip | None | [Try again] |

**Incomplete must be unmistakable.** Test `coverage.failures.length > 0`; do not parse the verdict string.
```
| (tri) Incomplete review                          at most 71 / 100 |
| The Security agent failed, so security problems may be missing.   |
| Found so far: Needs changes                                       |
| [ / / / / hatched outline, not ink / / / / |/// 20 ///||7||:2]   |
| 100 − 20 − 7 − 2 = 71, before anything Security would have found  |
```
- The headline becomes "Incomplete review"; the backend verdict moves to second place without its "(incomplete review)" suffix. Therefore "Good" is never the headline of a partial review.
- The score reads "at most 71". This is accurate: a missing agent could only add deductions.
- The kept part of the strip is an outline with diagonal hatching, not solid ink. The block gets a `--medium-bg` background and a 1px `--medium-border`.
- The failed agent's group stays in the list: "Security did not finish. 2 of 4 parts failed." with the messages from `coverage.failures`.
- The recent list says "Incomplete" beside the status; the sticky bar and confirm dialog repeat it.

### 5.5 Settings
```
Saved                                              No token, or replacing
| GitHub token                                 |   | GitHub token                             |
| Used to read pull requests and post reviews. |   | [______________________________] [Show]  |
| mira-dev          ending in 7Kq2             |   | Needs read and write access to pull      |
| Saved 12 Dec 2026  [Replace token] [Delete]  |   | requests, read access to contents.       |
| -------------------------------------------- |   | Create a token on GitHub                 |
| Appearance  (o) System  ( ) Light  ( ) Dark  |   | [Save token]  [Keep current token]       |
```
At 375px, account and last four stack, buttons go full width. The full token is never sent back to the browser. Replacing keeps the old token until the new one has been checked.
States: loading (one skeleton row), none, checking, saved, invalid, missing permission, GitHub unreachable, expired or revoked (danger notice here and on the dashboard), deleting.

## 6. Components
**Button.** 40px high (44px below 640px), padding 0 16px, `ui` type, `--r-control`. One primary per view.

| Variant | Rest | Hover / active | Use |
|---|---|---|---|
| Primary | `--accent` fill, `--on-accent` | `--accent-hover` | Start review, Submit, Save token |
| Secondary | `--surface`, 1px `--control`, `--text` | `--sunken` | Cancel review, Replace, Resume |
| Quiet | no fill or border, `--accent` | `--sunken` | Show, Try again, dialog dismiss |
| Danger | `--danger-fill`, `--on-danger` | `--danger-hover` | Only inside confirm dialogs |

Disabled: `--sunken` fill, `--text-subtle`, `aria-disabled="true"` and the reason in visible text. Busy: keeps its width, spinner before the label, label changes ("Starting"), ignores clicks. Links in text are `--accent` and underlined.

- **Input.** Label above (`ui`), 40/44px, `--surface`, 1px `--control`, 16px text (stops iOS zoom). Hover border `--text-muted`. Error: 2px `--danger` border, icon plus message below, `aria-invalid`, `aria-describedby`. Placeholder is an example in `--text-subtle`, never the label.
- **Password / token field.** Input with a text button "Show"/"Hide" (`aria-pressed`) on the right. Paste is always allowed. Email uses `autocomplete="username"`, password `current-password` or `new-password`. Token: `autocomplete="off"`, `spellcheck="false"`, mono, trim spaces, clear from state after saving, never log it.
- **Checkbox.** 20px native input with `accent-color: var(--accent)`, in a 40px hit area. The agent heading checkbox is tri-state (`indeterminate`).
- **Severity badge.** 24px high, padding 0 8px, `--r-tag`, icon 16px + word, `small` 600. Fixed 104px column on desktop so titles align.
- **Severity counts.** Four toggle buttons (`aria-pressed`) that filter the list, plus "All". Zero counts are plain text, not buttons. A filter never changes ticks; if it hides ticked findings, the bar says "3 selected, 1 hidden by the filter".

**Deduction strip.** `width:100%`, 28px high (24px mobile), pieces aligned to the bottom, no outline.
- Kept part: `--text`, full height, width = `score`%. Cut pieces follow, critical to low, one per finding, width = penalty%, 16px high (14px mobile). The height difference separates ink from a dark critical piece without colour.
- If penalties exceed 100, nothing is kept. Scale segments to fill the bar and write "Deductions add up to 127, so the score is 0."
- A piece narrower than 4px merges with its severity neighbours. No numbers inside the bar; those in the wireframes only show widths.
- The sum groups repeats: `100 − 2×20 − 3×7 = 39`. It wraps on mobile.
- The bar is `role="img"` with label "Score 31 of 100. Deductions: 1 critical, 1 high, 1 medium, 1 low." Clicking a segment opens its finding, a pointer shortcut only; keyboard users have the list.
- Unticking a finding does not change the score: it judges the code, not the selection.

**Verdict block.** Verdict words left, score right on the same baseline, then backend summary, strip, sum, counts, coverage. No box around it unless incomplete.

**Finding row.** A list item with a checkbox and a separate expand button; never nest one in the other.
- Collapsed: checkbox, line-number gutter (48px, mono, `--text-subtle`, right rule), badge, title, path below, chevron. The title area is the expand button, `aria-expanded`. Hover `--sunken`. Rows are never tinted by severity.
- Long paths truncate in the middle and keep `file:line` visible; the full path is in the expanded view.
- Unticked: "Will not be posted" in `small`; text keeps its contrast.
- Expanded: gutter rule continues down. Labelled blocks **Why**, **Impact** (if present), **Fix**, **Suggested code** (if present). Then category, CWE, confidence as words with the percentage, "Also reported by Bug", and "Open on GitHub".
```
[x]  42 | (oct) Critical   Token written to the log                 ^
        | src/auth/session.py:42
        | Why      The refresh token is passed to logger.info ...
        | Impact   Anyone who can read the logs can take over a session.
        | Fix      Log the token id instead.
        | Suggested code                                      [Copy]
        | − 42  logger.info("refreshed %s", token)
        | + 42  logger.info("refreshed %s", token.id)
```
- **Code block.** `--sunken`, `code` type, scrolls sideways inside itself with `tabindex="0"` and a label. Render a −/+ diff only if `replaces_lines` is true, with `evidence` as the old side; otherwise show plain code. Removed lines `--danger-bg`, added lines `--success-bg`, both with a sign, and hidden text "removed"/"added". Text is `--text`; no syntax colouring in version 1. All model text is rendered as text, never as HTML.
- **Agent progress row.** Icon, agent name, status words. Waiting (circle outline), analysing (spinner), retrying (triangle), finished (tick, `--success`), failed (octagon, `--danger`).
- **Status label.** Icon + words: Running, Waiting for you, Posting, Posted, Cancelled, Out of date, Paused, Failed. Text `--text-muted`, except Waiting for you (`--accent`), Posted (`--success`) and Failed (`--danger`).
- **Sticky decision bar.** `position:sticky; bottom:0`, `--surface`, top border, 72px on desktop. At 375px: count line above two buttons, plus `env(safe-area-inset-bottom)`. Set `scroll-padding-bottom` to the bar height so focus is never hidden behind it. Count left; Cancel review then Submit right. With nothing ticked, Submit is disabled and the count reads "Tick at least one finding to submit".
- **Confirm dialog.** Native `<dialog>` with `showModal()`, 480px, `--r-layer`; at 375px, 16px margins with full-width stacked buttons. The title states the action, the body the exact consequence. Initial focus goes to the title (`tabindex="-1"`), so Enter does nothing by accident. Escape and the quiet button dismiss it, focus returns to the opener. While sending it stays open, busy; errors appear inside. Used for submit, cancel review and delete token only.
- **Toast.** Bottom centre, above the bar, max 400px, `--surface`, border, `--shadow`, icon + one sentence, `role="status"`. 6 seconds, pauses on hover and focus, has a Close button. Only for confirmations; errors stay inline where they happened.
- **Notice.** Tint, 1px matching border, icon, bold first line, one sentence, at most one button.
- **Skeleton.** `--sunken` bars shaped like the real rows. Nothing for the first second, then shown. One "Loading reviews" status for the group; `aria-busy` on the container.
- **Icons.** One outline set at 16px/1.5px stroke (for example `lucide-react`, ISC [J]).

## 7. Motion
`--ease-standard:cubic-bezier(.2,0,.38,.9); --ease-enter:cubic-bezier(0,0,.38,.9); --ease-exit:cubic-bezier(.2,0,1,.9)`

| What | Trigger | Properties | Duration, easing | Reduced motion |
|---|---|---|---|---|
| Strip cut (the one set piece) | Review goes from running to concluded while watched; not on reload, not when incomplete | Ink layer `scaleX` 1 to score/100, origin left, uncovering the segments beneath | 400ms standard | Final state at once |
| Spinner | Agent analysing, busy button | `rotate` | 900ms linear, loop | Static ring; the words carry the state |
| Finding details | Expand | `opacity` 0 to 1, `translateY` -4px to 0; height is not animated | 150ms enter; collapse is instant | Instant |
| Chevron | Expand or collapse | `rotate` 180deg | 110ms standard | Instant |
| Dialog | Open / close | `opacity`, `translateY` 8px to 0; scrim `opacity` | 150ms enter / 110ms exit | `opacity` only, 70ms |
| Toast | Appear / leave | `opacity`, `translateY` 8px | 240ms enter / 150ms exit | `opacity` only, 70ms |
| Skeleton | Loading | `opacity` 1 to .6 | 1200ms ease-in-out, loop | Static |

Hover colour changes are immediate. No page transitions, scroll effects or staggered entrances. Write animations inside `@media (prefers-reduced-motion: no-preference)` so stillness is the default.

## 8. Copy
Same verb from button to dialog to result. No exclamation marks, no "Oops", no "Are you sure?".

| Moment | Text |
|---|---|
| Buttons | Log in, Create account, Start review, Submit 3 findings, Cancel review, Resume review, Review latest commit, Try again, Save token, Replace token, Delete token |
| Submit dialog | **Submit 3 findings to acme/api#482?** They will be posted on GitHub as a single review from mira-dev. You cannot undo this here. 1 unticked finding will not be posted. [Go back] [Submit 3 findings] |
| Submit variants | Incomplete adds: "This review is incomplete: the Security agent failed." No findings: **Submit the summary to acme/api#482?** |
| Cancel dialog | **Cancel this review?** Nothing will be posted to GitHub. You cannot submit these findings afterwards. [Keep reviewing] [Cancel review] (danger) |
| Delete token | **Delete the token ending in 7Kq2?** You cannot start or submit reviews until you add another. The token stays valid on GitHub until you revoke it there. [Keep token] [Delete token] |
| Posted | Posted to GitHub: 3 line comments. If any: "4 more are in the summary." "2 were already on the pull request and were not repeated." View on GitHub |
| Bad URL | Enter a pull request URL like https://github.com/owner/repo/pull/123 |
| No access | GitHub could not find this pull request. Check the URL, and that your token can read acme/api. |
| Bad login | The email or password is not correct. |
| Bad token | GitHub did not accept this token. Check that you copied all of it and that it has not expired. / This token cannot write to pull requests. Add that permission on GitHub, then save it again. |
| Rate limit | GitHub's request limit is used up. Resume the review later. |
| Stale | New commits were pushed after 9f3c1ab was reviewed. Nothing was posted. If closed instead: The pull request is closed. Nothing was posted. (No review button.) |
| Interrupted | The review stopped before it finished. Resuming continues from where it stopped. |
| Interrupted while posting | Posting stopped before GitHub confirmed it. Resuming checks what is already there and does not post twice. |
| Decided elsewhere (409) | This review was already decided in another window. Showing the current state. |
| Offline while running | Connection lost. The review continues; reconnecting. |

If GitHub refuses line comments, the backend posts everything in the summary, so never promise "3 line comments" before posting.

## 9. Accessibility checklist (WCAG 2.2 AA)
- [ ] Text ≥ 4.5:1, control boundaries and meaningful graphics ≥ 3:1, in both themes (1.4.3, 1.4.11).
- [ ] Severity, status, diff side and errors all have words or signs besides colour (1.4.1). Check in greyscale.
- [ ] Everything works by keyboard in visual order; visible focus; focus never fully covered by the sticky bar or a toast (2.4.11).
- [ ] Targets at least 24×24, 44px high on touch (2.5.8).
- [ ] Paste and password managers work; no puzzle at login (3.3.8). Input errors name the field and the problem in text, linked with `aria-describedby` (3.3.1).
- [ ] Submit, cancel review and delete token are confirmed with specifics (3.3.4).
- [ ] One `role="status"` region, present from first render, announces agent finished or failed, review ready, posted; not the timer or each poll (4.1.3). When a watched review concludes, do not move focus; announce "Review ready: Critical issues, 31 of 100".
- [ ] One `h1` per page, agent groups `h2`, finding titles `h3`; checkbox labels include the finding title.
- [ ] No sideways page scroll at 320px or 200% zoom; only code blocks scroll. Test forced-colors mode: give strip pieces a `CanvasText` border; the sum still explains them.
- [ ] `prefers-reduced-motion` honoured; page title shows the state ("Ready: Fix token refresh race").

## 10. Implementation notes and sources
**What the current API does not provide.** (a) No per-agent live progress: a running record has no agent status until it pauses or ends. Without it, show the three agents with one shared "Analysing" and the elapsed time; never invent percentages. (b) No list endpoint, accounts or token vault in the API I read. (c) After a cancel, status is briefly `running` with `decision.approved = false`: show "Cancelling", not the progress screen. (d) `finding_ids: null` means *all* findings, so always send the explicit list. (e) After cancelling, starting the same commit returns the cancelled review; a "Review again" button would need `force: true`.

**Pages opened and what I took**
- [Radix scale](https://www.radix-ui.com/colors/docs/palette-composition/understanding-the-scale): role of each step (backgrounds 1-2, borders 6-8, text 11-12).
- Radix [light.ts](https://raw.githubusercontent.com/radix-ui/colors/main/src/light.ts), [dark.ts](https://raw.githubusercontent.com/radix-ui/colors/main/src/dark.ts): exact hex. Taken unchanged: `--bg`, `--sunken`, `--border`, `--text`, `--text-subtle` in both themes (sage), light `--control`, dark `--surface`; success and danger tints; light success and danger borders; dark `--danger`.
- Primer: [colour usage](https://primer.style/product/getting-started/foundations/color-usage/) for semantic role names; [colour considerations](https://primer.style/accessibility/design-guidance/color-considerations/) for text or icon with every state and 3:1 input borders; [loading](https://primer.style/product/ui-patterns/loading/) for no indicator under 1s, background tasks, one announcement per skeleton group.
- [Vercel Geist colours](https://vercel.com/geist/colors): two backgrounds, separate border and text steps. [Linear redesign](https://linear.app/now/how-we-redesigned-the-linear-ui): limit coloured chrome, raise text contrast, reduce noise.
- [GitHub review docs](https://docs.github.com/en/pull-requests/collaborating-with-pull-requests/reviewing-changes-in-pull-requests/reviewing-proposed-changes-in-a-pull-request): comments stay pending until "Submit review", the model users already know.
- [CodeRabbit findings](https://docs.coderabbit.ai/explain/findings): severity separate from category, severity filter. [Graphite AI comments](https://graphite.com/docs/ai-review-comments.md): problem, why it matters, concrete fix. [Sentry priority](https://docs.sentry.io/product/issues/issue-priority/): few named levels, filterable; no visuals described.
- [NN/g confirmation dialogs](https://www.nngroup.com/articles/confirmation-dialog/): only for serious actions, name the specifics, outcome labels, no risky default.
- [Carbon motion](https://carbondesignsystem.com/elements/motion/overview/): the 70, 110, 150, 240 and 400ms steps and three easing curves. [MDN reduced motion](https://developer.mozilla.org/en-US/docs/Web/CSS/@media/prefers-reduced-motion): remove, reduce or replace.
- [WCAG 2.2](https://www.w3.org/TR/WCAG22/): the criteria in section 9. [Braille Institute](https://www.brailleinstitute.org/freefont/) and [Fontsource](https://fontsource.org/fonts/atkinson-hyperlegible-mono/install): font purpose, licence, weights; package names, versions and file sizes came from the npm packages.

**Not verified:** Raycast was not researched. Material's motion page and GitHub's colour-blind theme post gave no usable content, so nothing here rests on them. The token permissions in 5.5 are from general knowledge: check them against the calls the backend makes.

**My own judgement:** the deduction strip and its "at most" rule, petrol accent, all severity colours, `--text-muted`, `--selected`, the type pairing and scale, spacing, radii, wireframes, copy, default ticks, sort orders, toast and spinner timings, breakpoints.
