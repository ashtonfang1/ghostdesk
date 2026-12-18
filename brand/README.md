# GhostDesk brand kit

Everything here is plain SVG or JSON so it diffs well and builds anywhere.

| File | Use |
| :--- | :--- |
| `logo-mark.svg` | Primary mark. Works on dark and light backgrounds. |
| `logo-mark-mono.svg` | One-color mark (black). Recolor with CSS or a vector editor. |
| `wordmark-dark.svg` / `wordmark-light.svg` | Mark plus "GhostDesk" for dark / light backgrounds. |
| `app-icon.svg` | 1024 px macOS app icon source. |
| `favicon.svg` | Browser tab icon. |
| `social-preview.svg` | 1200x630 link preview. `scripts/build_site.py` renders it to `og.png`. |
| `tokens.json` | Colors, spacing, radius and type scale. |
| `mockups/*.svg` | Illustrative screens. **Not real captures.** |

## Idea behind the mark

One ghost with two fading copies behind it: one Mac, several desktops. The eyes are
cut out of the shape so the mark stays crisp on any background.

## Rules

- Keep clear space of half the ghost's width on every side.
- Minimum size: 16 px for the mark, 96 px wide for the wordmark.
- Do not stretch, outline, add shadows, or place the color mark on a busy photo.
- The wordmark uses the system font stack. Convert text to outlines in a vector editor
  before sending it to print.
- Name: **GhostDesk** (one word, capital G and D). Tagline: **Your Mac, multiplied. Give
  every agent its own desktop.**

## Generating raster files on a Mac

```bash
brew install librsvg          # provides rsvg-convert
./scripts/build_brand_assets.sh
```

The script writes `dist/brand/` (PNG icons, `AppIcon.icns`, `og.png`, favicons).
The CI pipeline renders `og.png` for the marketing site without a Mac.

## Screenshots that must be replaced with real captures

The four files in `mockups/` are drawings made without access to a Mac. Each one carries
an "Illustrative mockup" label inside the image. Before any public launch, capture these
on a Mac running the real app (Light and Dark where noted) and replace them:

1. `dashboard.svg`: dashboard with Monitor 0, one running monitor with a live preview,
   and one stopped monitor. Capture Dark and Light.
2. `create-wizard.svg`: the new monitor wizard on the screen and workload step.
3. `onboarding.svg`: first-run checks, with at least one check not yet passing.
4. `menubar.svg`: the menu bar menu with two monitors listed.

Use a clean macOS user, hide personal items, and use real numbers from your Mac. Save as
PNG at 2x. Update the `<img>` tags in `site/index.html` and delete the label-bearing
mockups once replaced.
