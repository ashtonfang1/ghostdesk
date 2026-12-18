#!/usr/bin/env python3
"""Build and validate the GhostDesk marketing site. Standard library only.

    python3 scripts/build_site.py --out public            # build + validate
    python3 scripts/build_site.py --out public --strict   # also require rendered PNGs
    python3 scripts/build_site.py --out public --serve 8080

Environment (all optional):
    GHOSTDESK_SITE_URL   absolute site URL used in social tags, e.g. https://example.com
    GHOSTDESK_CTA_URL    where the "Download source" buttons go
                         (default: the GitHub releases page)

PNG files (og.png, apple-touch-icon.png) are rendered with rsvg-convert when it is
installed. --strict makes a missing renderer an error; CI uses it for the Pages job.
"""

from __future__ import annotations

import argparse
import functools
import http.server
import os
import re
import shutil
import socketserver
import subprocess
import sys
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlparse

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site"
BRAND = ROOT / "brand"
GENERATED = {"assets/og.png", "assets/apple-touch-icon.png"}
DEFAULT_CTA_URL = "https://github.com/ashtonfang1/ghostdesk/releases/latest"
MOCKUP_LABEL = "ILLUSTRATIVE MOCKUP"

# Claims we cannot back up. The site must not say any of these.
CLAIM_PATTERNS = [
    (r"\btestimonial", "testimonial"),
    (r"\btrusted by\b", "'trusted by'"),
    (r"\bbenchmark", "benchmark"),
    (r"\b\d[\d,.]*\s*[x\u00d7]\s+faster\b", "'N x faster'"),
    (r"\b\d+\s*%\s+(faster|less|more|cheaper)\b", "percentage claim"),
    (r"\b\d[\d,]*\+?\s+(users|customers|teams|companies|developers|downloads|stars)\b", "user or customer count"),
    (r"\bavailable now\b", "'available now'"),
    (r"\bnow available\b", "'now available'"),
    (r"\bdownload now\b", "'download now'"),
    (r"\bjoin \d", "'join N'"),
    (r"lorem ipsum", "placeholder text"),
    (r"\btodo\b", "TODO"),
]


def check_text(text: str) -> list[str]:
    """Return a list of problems found in visible page text."""
    problems = []
    for pattern, label in CLAIM_PATTERNS:
        if re.search(pattern, text, re.I):
            problems.append(f"unverifiable or placeholder claim: {label}")
    return problems


class PageParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.lang = None
        self.title = ""
        self.description = ""
        self.meta: dict[str, str] = {}
        self.h1 = 0
        self.ids: set[str] = set()
        self.refs: list[tuple[str, str, str]] = []
        self.imgs_without_alt: list[str] = []
        self.text: list[str] = []
        self._in_title = False
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        a = {k: (v or "") for k, v in attrs}
        if tag == "html":
            self.lang = a.get("lang")
        elif tag == "title":
            self._in_title = True
        elif tag == "meta":
            if a.get("name") == "description":
                self.description = a.get("content", "")
            key = a.get("property") or a.get("name")
            if key:
                self.meta[key] = a.get("content", "")
        elif tag == "h1":
            self.h1 += 1
        elif tag == "img" and "alt" not in a:
            self.imgs_without_alt.append(a.get("src", "?"))
        if "id" in a:
            self.ids.add(a["id"])
        for attr in ("href", "src", "srcset", "poster"):
            if a.get(attr):
                self.refs.append((tag, attr, a[attr]))
        if tag in ("script", "style"):
            self._skip += 1
        if tag == "img" and a.get("alt"):
            self.text.append(a["alt"])

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        elif tag in ("script", "style") and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        elif not self._skip:
            self.text.append(data)


def ref_values(attr: str, value: str) -> list[str]:
    if attr == "srcset":
        return [part.strip().split()[0] for part in value.split(",") if part.strip()]
    return [value]


def validate_page(page: Path, out: Path, strict: bool) -> list[str]:
    rel = page.relative_to(out)
    parser = PageParser()
    parser.feed(page.read_text(encoding="utf-8"))
    errors: list[str] = []

    def err(msg: str) -> None:
        errors.append(f"{rel}: {msg}")

    if not parser.lang:
        err("<html> needs a lang attribute")
    if not parser.title.strip():
        err("missing <title>")
    if not 50 <= len(parser.description) <= 220:
        err(f"meta description should be 50-220 characters (is {len(parser.description)})")
    if parser.h1 != 1:
        err(f"expected exactly one <h1>, found {parser.h1}")
    for key in ("og:title", "og:description", "og:image", "twitter:card"):
        if not parser.meta.get(key):
            err(f"missing <meta> {key}")
    for src in parser.imgs_without_alt:
        err(f"image without alt text: {src}")

    for tag, attr, raw in parser.refs:
        for value in ref_values(attr, raw):
            if value.startswith(("mailto:", "tel:", "data:")):
                continue
            if value.startswith("#"):
                if len(value) > 1 and value[1:] not in parser.ids:
                    err(f"anchor {value} has no matching id")
                continue
            if value.startswith(("http://", "https://", "//")):
                if tag in ("img", "script", "link", "source") or attr in ("src", "srcset", "poster"):
                    err(f"third-party resource not allowed: {value}")
                continue
            path = unquote(urlparse(value).path)
            if not path:
                continue
            target = (out / path.lstrip("/")) if path.startswith("/") else (page.parent / path)
            try:
                key = target.resolve().relative_to(out.resolve()).as_posix()
            except ValueError:
                err(f"reference escapes the site: {value}")
                continue
            if not target.exists():
                if key in GENERATED and not strict:
                    continue
                err(f"broken reference: {value}")

    if "{{" in page.read_text(encoding="utf-8"):
        err("unreplaced {{placeholder}}")
    for problem in check_text(" ".join(parser.text)):
        err(problem)
    return errors


def validate(out: Path, strict: bool = False) -> list[str]:
    errors: list[str] = []
    pages = sorted(out.rglob("*.html"))
    if not pages:
        errors.append("no HTML pages found")
    for page in pages:
        errors += validate_page(page, out, strict)
    for svg in sorted(out.rglob("*.svg")):
        try:
            ET.parse(svg)
        except ET.ParseError as exc:
            errors.append(f"{svg.relative_to(out)}: malformed SVG ({exc})")
    mock_dir = out / "assets" / "mockups"
    for svg in sorted(mock_dir.glob("*.svg")) if mock_dir.is_dir() else []:
        if MOCKUP_LABEL not in svg.read_text(encoding="utf-8"):
            errors.append(f"{svg.relative_to(out)}: mockups must carry the '{MOCKUP_LABEL}' label")
    if strict:
        for key in sorted(GENERATED):
            if not (out / key).is_file():
                errors.append(f"missing rendered file: {key}")
    return errors


def render_png(src: Path, dest: Path, width: int, height: int | None = None) -> bool:
    exe = shutil.which("rsvg-convert")
    if not exe:
        return False
    cmd = [exe, "-w", str(width)]
    if height:
        cmd += ["-h", str(height)]
    cmd += ["-o", str(dest), str(src)]
    return subprocess.run(cmd, check=False).returncode == 0 and dest.is_file()


def build(out: Path, site_url: str, cta_url: str) -> None:
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(SITE, out)
    brand_out = out / "assets" / "brand"
    brand_out.mkdir(parents=True, exist_ok=True)
    for svg in sorted(BRAND.glob("*.svg")):
        shutil.copy2(svg, brand_out / svg.name)
    shutil.copy2(BRAND / "favicon.svg", out / "favicon.svg")
    screenshot = ROOT / "docs" / "screenshot.png"
    if screenshot.is_file():
        shutil.copy2(screenshot, out / "assets" / "screenshot.png")
    for page in out.rglob("*.html"):
        text = page.read_text(encoding="utf-8")
        text = text.replace("{{SITE_URL}}", site_url.rstrip("/")).replace("{{CTA_URL}}", cta_url or DEFAULT_CTA_URL)
        page.write_text(text, encoding="utf-8")
    (out / "assets").mkdir(exist_ok=True)
    if not render_png(BRAND / "social-preview.svg", out / "assets" / "og.png", 1200, 630):
        print("note: rsvg-convert not found; skipped assets/og.png", file=sys.stderr)
    if not render_png(BRAND / "app-icon.svg", out / "assets" / "apple-touch-icon.png", 180, 180):
        print("note: rsvg-convert not found; skipped assets/apple-touch-icon.png", file=sys.stderr)


def serve(out: Path, port: int) -> None:
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(out))
    with socketserver.TCPServer(("127.0.0.1", port), handler) as httpd:
        print(f"Preview at http://127.0.0.1:{port}/ (Ctrl+C to stop)")
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", default="public", help="output directory")
    parser.add_argument("--strict", action="store_true", help="require rendered PNG files")
    parser.add_argument("--serve", type=int, metavar="PORT", help="serve the result locally")
    args = parser.parse_args(argv)

    out = Path(args.out)
    if not out.is_absolute():
        out = ROOT / out
    build(out, os.environ.get("GHOSTDESK_SITE_URL", ""), os.environ.get("GHOSTDESK_CTA_URL", ""))
    errors = validate(out, strict=args.strict)
    if errors:
        print("Site validation failed:", file=sys.stderr)
        for line in errors:
            print(f"  - {line}", file=sys.stderr)
        return 1
    pages = len(list(out.rglob("*.html")))
    print(f"Site built in {out} ({pages} page(s)); validation passed.")
    if args.serve:
        serve(out, args.serve)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
