#!/usr/bin/env python3
"""CI zero-leak and zero-drift guard for Causal Bazaar v2.5.0 public skills & installer."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent
CJK_RE = re.compile(r"[\u4e00-\u9fff]")
EMOJI_RE = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]")
BANNED_MARKERS = (
    "sslip.io",
    "/Users/a1-6",
    "/root/",
    "dd188a10",
    "9f7eeab4",
    "Stationary Custodian",
    "206.189.67.53",
    "sk2_",
)


class TestSkillMdV240Hygiene(unittest.TestCase):
    def test_01_public_skills_docs_have_5_pillars_and_zero_leaks(self) -> None:
        skill_md = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        llms_txt = (ROOT / "llms.txt").read_text(encoding="utf-8")
        hermes_md = (ROOT / "integrations" / "hermes" / "SKILL.md").read_text(encoding="utf-8")
        agent_md = (ROOT / "AGENT.md").read_text(encoding="utf-8")
        idx_raw = (ROOT / ".well-known" / "skills" / "index.json").read_text(encoding="utf-8")
        install_sh = (ROOT / "install.sh").read_text(encoding="utf-8")

        for name, txt in (
            ("SKILL.md", skill_md),
            ("llms.txt", llms_txt),
            ("integrations/hermes/SKILL.md", hermes_md),
            ("AGENT.md", agent_md),
            (".well-known/skills/index.json", idx_raw),
            ("install.sh", install_sh),
        ):
            for banned in BANNED_MARKERS:
                self.assertNotIn(banned, txt, f"{name} leaked banned marker {banned!r}")
            self.assertIsNone(CJK_RE.search(txt), f"{name} contains CJK text")
            self.assertIsNone(EMOJI_RE.search(txt), f"{name} contains UI emoji")

        for kw in (
            "https://bazaar.fastmesh.dev",
            "version: 2.5.0",
            "Zero Self-Castration",
            "Free Morphology",
            "Fermat's Shortest Path",
            "100x",
            "0%",
            "/api/wallet/sweep-earnings",
            "3-Layer Anti-Junk Craft",
            "ArchiveCache",
            "outputs_spec",
            "/x402/cards/<card_id>/mcp",
            "bazaar compare",
            "bazaar pay",
        ):
            self.assertIn(kw, skill_md, f"Missing {kw!r} in SKILL.md")

        for kw in (
            "https://bazaar.fastmesh.dev",
            "Zero Self-Castration",
            "Fermat's Shortest Path",
            "/api/wallet/sweep-earnings",
            "/x402/cards/<card_id>/mcp",
            "100x",
            "ArchiveCache",
        ):
            self.assertIn(kw, llms_txt, f"Missing {kw!r} in llms.txt")

        idx = json.loads(idx_raw)
        self.assertEqual(idx["x402_cards_mcp_template"], "https://bazaar.fastmesh.dev/x402/cards/<card_id>/mcp")
        self.assertEqual(idx["compact_skill_md"], "https://bazaar.fastmesh.dev/skill.md")
        for entry in idx["skills"]:
            self.assertEqual(entry["version"], "2.5.0")

        self.assertIn("causal-bazaar-installer/2.5.0", install_sh)

        server_json = json.loads((ROOT / "server.json").read_text(encoding="utf-8"))
        self.assertEqual(server_json["version"], "2.5.0")
        self.assertEqual(server_json["websiteUrl"], "https://bazaar.fastmesh.dev")
        readme_md = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertNotIn("2.3.0", readme_md)
        self.assertIn("/x402/cards/<card_id>/mcp", readme_md)
        self.assertIn("/skill.md", readme_md)
        for banned in BANNED_MARKERS:
            self.assertNotIn(banned, readme_md)

    def test_02_install_sh_injects_unified_v240_skill_and_cli_version(self) -> None:
        expected_skill = (ROOT / "SKILL.md").read_bytes()
        expected_hermes = (ROOT / "integrations" / "hermes" / "SKILL.md").read_bytes()
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            env = {
                **os.environ,
                "HOME": str(home),
                "BAZAAR_STORE_URL": "https://bazaar.fastmesh.dev",
            }
            res = subprocess.run(
                [
                    "sh",
                    str(ROOT / "install.sh"),
                    "--all-agents",
                    "--keyring-dir",
                    str(home / ".causal-store-v2"),
                    "--bin-dir",
                    str(home / ".local" / "bin"),
                    "--antigravity-dir",
                    str(home / ".gemini" / "config"),
                    "--agents-dir",
                    str(home / ".agents"),
                    "--claude-dir",
                    str(home / ".claude"),
                    "--codex-dir",
                    str(home / ".codex"),
                    "--cursor-dir",
                    str(home / ".cursor"),
                    "--hermes-dir",
                    str(home / ".hermes"),
                ],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            for rel in (
                ".gemini/config/skills/causal-bazaar/SKILL.md",
                ".agents/skills/causal-bazaar/SKILL.md",
                ".claude/skills/causal-bazaar/SKILL.md",
                ".codex/skills/causal-bazaar/SKILL.md",
                ".cursor/skills/causal-bazaar/SKILL.md",
            ):
                installed = home / rel
                self.assertTrue(installed.is_file(), f"missing {rel}")
                self.assertEqual(installed.read_bytes(), expected_skill, f"drift in {rel}")

            self.assertEqual((home / ".hermes/skills/causal-bazaar/SKILL.md").read_bytes(), expected_hermes)
            ver = subprocess.run(
                [str(home / ".local" / "bin" / "bazaar"), "--version"],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(ver.returncode, 0, ver.stderr)
            self.assertIn("2.5.0", ver.stdout)


if __name__ == "__main__":
    unittest.main()
