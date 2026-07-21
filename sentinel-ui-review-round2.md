# SentinelAI — UI review, round 2

Target file: `ui-mockup.html` (now ~1578 lines).

**Status: the previous brief is essentially done, and in several places overshot it in a good way.** What follows is a short punch list. Nothing here is architectural; items 1–4 are single-line or single-block edits.

---

## Verified as resolved

Do not re-open these.

- **Approval dialog** — Enter binding removed (with an explanatory comment), Esc = Reject, initial focus on `#btnReject` via `openModal(..., { focus: "#btnReject" })`, and `once` / `session` split backed by `SESSION_GRANTS`, which is correctly cleared in `doNewSession()`.
- **Stop** — real abort path: `AbortErr` + `ck()` threaded through every scenario, not a UI-only flag.
- **Modal semantics** — `openModal`/`closeModal` with a modal stack, `inert` on `.app`, focus trap, focus restored to trigger. All seven dialogs carry `role="dialog"`, `aria-modal`, `aria-labelledby`.
- **Focus** — global `:focus-visible` rule.
- **Icons** — emoji replaced with inline stroke SVG (see item 1 for the three exceptions).
- **Skills modal** — source viewer, content hash, review state, `changed: true` flagging, declared capabilities, pinned dependency versions with origin, obfuscation scan field. This was the item that decided whether the security thesis was real; it now is.
- **New surfaces** — Policy, Memory and Egress modals, plus the untrusted-content provenance line in the approval dialog. Correct call.
- **`--host` as a separate semantic channel** from `--accent` — good addition, not in the original brief.
- Warm palette shift, three-step type scale, `overflow: auto`, per-message and per-tribunal-role model attribution.

Judge reasoning: `"verdicts are one word by design"` is a fair answer. Objection withdrawn.

---

## Punch list

### 1. Three emoji-presentation codepoints slipped through

`⛔` (U+26D4) and `⏹` (U+23F9) have `Emoji_Presentation=Yes`; `⚠` (U+26A0) renders as colour emoji in practice on Windows and macOS. All three will render as full-colour glyphs and break the palette — including in the blocked state, where it matters most.

Safe as-is: `✓ ↻ ✗ ▶ ●`.

Fix: append the text variation selector `U+FE0E` after those three, or convert them to SVG like the rest.

### 2. `--border-strong` never reached the inputs

Applied to `.chip`, `.ws-drop`, `.log-filter`, `.log-lines`, but not to:

- `.input-row input` (composer, ~line 220)
- `.set-grid input, .set-grid select` (~line 295)
- `.env-add select, .env-add input` (~line 311)

These still use `--border` at **1.41:1** against their `--panel-3` background. The composer is the app's primary control and still fails WCAG 1.4.11 (3:1 for non-text UI components).

### 3. `--faint` falls just short on raised surfaces

| Pair | Ratio |
|---|---|
| `--faint #8a8578` on `--bg` | 5.05 — pass |
| `--faint` on `--panel-2` | **4.47** — marginal fail |
| `--faint` on `--panel-3` | **4.05** — fail |

It is used at 11px on those surfaces. Raising to approximately `#948e80` clears all three cases.

### 4. "New chat" still destroys the workspace with no confirmation

`doNewSession()` discards the workspace and only reports it to the log afterwards. If the user has not exported files via the `.save` control, they are gone with no prior warning. This was the one destructive item skipped from the previous round.

Add a confirmation showing the count of unsaved files.

### 5. Native `confirm()` for the runc switch

`if (!confirm("runc disables gVisor kernel-level isolation…"))` breaks the design system and bypasses the focus management just built. Convert to an in-app dialog using `openModal`.

The rest of that path is right: applies immediately, status bar switches to a persistent warning state, logged at `warn`.

### 6. A changed skill is flagged but not gated

`pdf.py` renders `⚠ code changed since your review` yet its tools remain exposed identically to the reviewed ones. If the warning changes nothing, it is decoration.

Minimum:
- Render its `.tool-tag` chips in a disabled state.
- Force any call from a changed skill through `REQUIRE_APPROVAL` until re-reviewed.
- `mark reviewed` is currently a one-click link with no friction — require the source panel to have been opened first.

### 7. The amber scan state has no representative

All four skills return `scan: "clean"`, so the state that actually matters — the one that trips the obfuscation heuristic — is undesigned and untested.

Add a fifth seeded skill containing a long base64 blob and an `exec()` call, so the amber treatment and the "I have reviewed this" toggle can be evaluated for whether they carry enough visual weight to stop someone.

### 8. Colour note — no immediate action

- `--red` vs `--amber`: **1.42** (down from 1.73 in the previous palette)
- `--host` vs `--accent`: **1.34**

Both pairs are close to isoluminant. This is currently saved by the fact that everything is text-labelled (`sandbox` / `host`, `BLOCKED` / `RETRY`). Keep it that way — these badges must never become icon-only.

---

## Order

Items 1–4 are four edits. Item 6 is the one with design substance in it.
