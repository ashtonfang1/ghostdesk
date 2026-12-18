"""The marketing site must build, validate, and stay honest."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import build_site  # noqa: E402


class ClaimGuardTests(unittest.TestCase):
    def test_flags_unverifiable_claims(self):
        for bad in (
            "Trusted by 5,000 teams",
            "Loved by 2000 developers",
            "Available now for download",
            "10x faster than the alternative",
            "Our benchmark shows",
            "What customers say: testimonial",
            "Join 500 early users",
            "Lorem ipsum dolor",
        ):
            with self.subTest(bad=bad):
                self.assertTrue(build_site.check_text(bad), bad)

    def test_allows_honest_copy(self):
        for good in (
            "Pre-release. Not yet available as a signed download.",
            "Built for QA teams and developers.",
            "The engine reserves about 2.7 GiB for a standard monitor.",
        ):
            with self.subTest(good=good):
                self.assertEqual(build_site.check_text(good), [])


class SiteBuildTests(unittest.TestCase):
    def test_site_builds_and_validates(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "public"
            build_site.build(out, site_url="", cta_url="")
            self.assertEqual(build_site.validate(out, strict=False), [])
            html = (out / "index.html").read_text(encoding="utf-8")
            self.assertIn("Your Mac, multiplied.", html)
            self.assertIn("Give every agent its own desktop.", html)
            self.assertNotIn("{{", html)

    def test_cta_and_site_url_substitution(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "public"
            build_site.build(out, site_url="https://example.test/", cta_url="https://example.test/access")
            html = (out / "index.html").read_text(encoding="utf-8")
            self.assertIn('href="https://example.test/access"', html)
            self.assertIn("https://example.test/assets/og.png", html)

    def test_validator_catches_problems(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            (out / "index.html").write_text(
                '<html><head><title>x</title></head><body><h1>a</h1><h1>b</h1>'
                '<img src="missing.png"><a href="#nope">x</a></body></html>',
                encoding="utf-8",
            )
            errors = " ".join(build_site.validate(out))
            for expected in ("lang", "description", "exactly one", "alt text", "broken reference", "anchor #nope"):
                self.assertIn(expected, errors)

    def test_mockups_stay_labelled(self):
        for svg in (ROOT / "brand" / "mockups").glob("*.svg"):
            with self.subTest(file=svg.name):
                self.assertIn(build_site.MOCKUP_LABEL, svg.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
