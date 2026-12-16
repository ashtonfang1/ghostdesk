# GhostDesk design system

One small set of rules shared by the native app, the dashboard and the website. Tokens live in
[`brand/tokens.json`](../brand/tokens.json). `tests/test_tokens.py` checks that the site CSS and
the Swift theme use the same values.

## Principles

1. **Calm and exact.** A control tool for your own computer. Show real numbers, no decoration.
2. **Say what will happen.** Every button names its result: "Start monitor", "Stop monitor",
   "Open viewer". Anything that asks for an admin password says so before the prompt.
3. **Protect first.** Monitor 0 looks different (lock, "Protected") and has no action buttons.
4. **Plain errors.** What happened, why, what to do next. No codes without a sentence.
5. **Works without a mouse.** Every action has a keyboard path and a spoken label.

## Color

Dark and light are both first class. The app follows the system appearance.

| Token | Dark | Light | Used for |
| :--- | :--- | :--- | :--- |
| bg | `#0B0E17` | `#F4F6FB` | Window background |
| surface | `#131826` | `#FFFFFF` | Cards, panels |
| surfaceRaised | `#1A2033` | `#EEF1F8` | Selected rows, inputs |
| border | `#262E45` | `#D9DEEC` | Hairlines |
| text | `#E7EAF1` | `#121626` | Primary text |
| textMuted | `#98A1B5` | `#55607A` | Secondary text |
| accent | `#8AA2FF` | `#4B5FE0` | Primary buttons, links, focus |
| online | `#5FE3A1` | `#0B7A4D` | Running state |
| warning | `#F5B544` | `#A86200` | Needs attention |
| danger | `#FF6B6B` | `#C62F2F` | Stop, remove, errors |

Contrast (computed from the values above): body text on its surface is above 7:1 in dark and
above 5:1 in light. Accent text is at least 5:1 on its background in both modes. Never convey
state by color alone: pair it with a label or icon ("Running", "Stopped", "Protected").

## Type

System font only (SF Pro on a Mac). Display 44/700, Title 28/700, Headline 17/600, Body 15/400,
Caption 12/400, Mono 13 for logs and commands. Respect the user's text size where the platform
allows it.

## Space and shape

Spacing scale: 4, 8, 12, 16, 24, 32, 48, 64. Corner radius: 8 (controls), 12 (cards), 20
(hero images). Cards have a 1 px border, no heavy shadows.

## States

| State | Pattern |
| :--- | :--- |
| Empty | Icon, one sentence, one primary button. Example: "No monitors yet. Create your first monitor." |
| Loading | Inline spinner next to the label. Keep the previous content visible. |
| Working | Disable only the buttons that conflict. Say what is happening: "Starting Build box…" |
| Error | Banner at the top of the affected area: title, reason, next step, "Copy details". |
| Refused | Not an error. The RAM gate refusing is a normal answer: show the numbers and options that fit. |

## Keyboard

| Shortcut | Action |
| :--- | :--- |
| ⌘N | New monitor |
| ⌘R | Refresh |
| ⌘O | Open viewer for the selected monitor |
| ⇧⌘H | Hide viewer for the selected monitor |
| ⇧⌘S | Stop the selected monitor |
| ⌘, | Settings |
| ⌘⌥L | Show logs for the selected monitor |
| F9 | System-wide: hide or show the viewer (GhostDesk's helper, not the app) |

## Accessibility

- Every icon-only control has an accessibility label and a tooltip.
- Status is exposed as text ("Build box, running, 1.9 of 2.73 GiB").
- Focus order follows reading order. Sheets trap focus and close with Escape.
- Motion is limited to short fades. Honor Reduce Motion.

## Voice

Plain, confident, specific. Say "Stop monitor" not "Terminate session". Say "Not enough memory
right now" not "Allocation failed". Never promise what we have not verified on a Mac. Never
use numbers we cannot back up.
