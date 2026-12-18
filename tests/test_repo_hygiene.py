"""Repository guard rails: versions agree, no stale links, no secrets, no unsafe sourcing."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKIP_DIRS = {".git", "node_modules", "public", "dist", ".build", "__pycache__", ".swiftpm"}
BINARY_SUFFIXES = {".png", ".icns", ".jpg", ".jpeg", ".gif", ".mov", ".mp4", ".woff", ".woff2", ".pdf", ".dmg"}


def text_files():
    for path in ROOT.rglob("*"):
        if not path.is_file():
            continue
        if any(part in SKIP_DIRS for part in path.relative_to(ROOT).parts):
            continue
        if path.suffix.lower() in BINARY_SUFFIXES:
            continue
        try:
            yield path, path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue


class VersionTests(unittest.TestCase):
    def setUp(self):
        self.version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()

    def test_version_is_semver(self):
        self.assertRegex(self.version, r"^\d+\.\d+\.\d+(-[0-9A-Za-z.]+)?$")

    def test_cli_matches(self):
        cli = (ROOT / "bin" / "ghostdesk").read_text(encoding="utf-8")
        self.assertIn(f'GHOSTDESK_VERSION="{self.version}"', cli)

    def test_web_server_matches(self):
        server = (ROOT / "ui" / "session_ui_server.py").read_text(encoding="utf-8")
        self.assertIn(f'VERSION = "{self.version}"', server)

    def test_legacy_shell_plist_matches(self):
        install = (ROOT / "install.sh").read_text(encoding="utf-8")
        found = re.search(r"CFBundleShortVersionString</key>\s*<string>([^<]+)</string>", install)
        self.assertIsNotNone(found)
        self.assertEqual(found.group(1), self.version)


class StaleContentTests(unittest.TestCase):
    SELF = Path(__file__).resolve()

    def test_no_stale_gitlab_links(self):
        needles = ("gitlab.com", "ashtonfang1-group", "gitlab")
        offenders = []
        for path, text in text_files():
            rel = path.relative_to(ROOT)
            if path == self.SELF or rel.parts[0] == "examples":
                continue
            lowered = text.lower()
            offenders += [f"{rel}: {n}" for n in needles if n in lowered]
        self.assertEqual(offenders, [])

    def test_readme_points_to_github(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("https://github.com/ashtonfang1/ghostdesk", readme)

    def test_publish_script_is_gone(self):
        self.assertFalse((ROOT / "publish_github.sh").exists())


class SecretTests(unittest.TestCase):
    PATTERNS = [
        re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA |ENCRYPTED )?PRIVATE KEY-----"),
        re.compile(r"\bghp_[A-Za-z0-9]{30,}"),
        re.compile(r"\bglpat-[A-Za-z0-9_-]{20,}"),
        re.compile(r"\bsk-[A-Za-z0-9]{32,}"),
        re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
        re.compile(r"\bxox[abp]-[A-Za-z0-9-]{20,}"),
    ]

    def test_no_secrets_committed(self):
        hits = []
        for path, text in text_files():
            if path == Path(__file__).resolve():
                continue
            for pattern in self.PATTERNS:
                if pattern.search(text):
                    hits.append(f"{path.relative_to(ROOT)}: {pattern.pattern}")
        self.assertEqual(hits, [])

    def test_no_signing_material_tracked(self):
        bad = [p for p in ROOT.rglob("*") if p.is_file() and p.suffix in {".p12", ".p8", ".cer", ".mobileprovision"}
               and not any(part in SKIP_DIRS for part in p.relative_to(ROOT).parts)]
        self.assertEqual(bad, [])


class UnsafeSourcingTests(unittest.TestCase):
    def test_install_and_uninstall_do_not_source_env_files(self):
        for name in ("install.sh", "uninstall.sh"):
            text = (ROOT / name).read_text(encoding="utf-8")
            for bad in ('source "$mf"', 'source "$sf"', 'source "$CTL_DIR/config.env"',
                        'source "$GLOBAL_DIR/config.env"', 'source "$CTL_DIR/install_meta.env"'):
                with self.subTest(file=name, pattern=bad):
                    self.assertNotIn(bad, text)


if __name__ == "__main__":
    unittest.main()
