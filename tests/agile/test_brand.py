"""Keep both plugin hosts, the project installer and the published brand in sync."""

import json
from pathlib import Path
import struct
import unittest

from .support import ROOT, SKILL, workflow


class BrandTest(unittest.TestCase):
    def test_hosts_share_a_name_version_and_source(self):
        plugin = SKILL.parents[1]
        portable = json.loads((plugin / "plugin.json").read_text())
        claude = json.loads((plugin / ".claude-plugin/plugin.json").read_text())
        self.assertEqual(plugin.name, "agile-agent-workflow")
        self.assertEqual(SKILL.name, plugin.name)
        self.assertEqual(workflow.SKILL_NAME, SKILL.name)
        for key in ("name", "version", "author", "description", "homepage", "repository", "license"):
            self.assertEqual(portable[key], claude[key])
        self.assertEqual(portable["name"], SKILL.name)
        self.assertEqual(portable["version"], workflow.__version__)
        self.assertEqual(portable["author"]["name"], "nguyenduchoan")
        openai = portable["extensions"]["com.openai"]
        self.assertIs(openai["requires_local_executor"], True)
        self.assertEqual(openai["interface"]["displayName"], "Agile Agent Workflow")
        self.assertEqual(claude["displayName"], openai["interface"]["displayName"])
        metadata = (SKILL / "agents/openai.yaml").read_text()
        self.assertIn('display_name: "Agile Agent Workflow"', metadata)
        self.assertIn("$" + SKILL.name, metadata)
        self.assertIn("# Agile Agent Workflow\n", (SKILL / "SKILL.md").read_text())
        self.assertIn("## Agile Agent Workflow " + workflow.__version__ + " - ", (ROOT / "CHANGELOG.md").read_text())

    def test_plugin_contains_only_the_two_manifests_and_the_skill(self):
        plugin = SKILL.parents[1]
        entries = (SKILL / "skill-manifest.txt").read_text().splitlines()
        expected = {Path("plugin.json"), Path(".claude-plugin/plugin.json")}
        expected.update(SKILL.relative_to(plugin) / entry for entry in entries)
        files = {path.relative_to(plugin) for path in plugin.rglob("*")
                 if path.is_file() and "__pycache__" not in path.parts}
        self.assertEqual(files, expected)

    def test_brand_assets_resolve_in_both_hosts(self):
        plugin = SKILL.parents[1]
        portable = json.loads((plugin / "plugin.json").read_text())
        claude = json.loads((plugin / ".claude-plugin/plugin.json").read_text())
        interface = portable["extensions"]["com.openai"]["interface"]
        for icon in (claude["icon"], interface["logo"], interface["composerIcon"]):
            self.assertEqual(plugin / icon, SKILL / "assets/logo.png")
        metadata = (SKILL / "agents/openai.yaml").read_text()
        for asset in ("mark.svg", "logo.png"):
            self.assertIn('"./assets/' + asset + '"', metadata)
            self.assertTrue((SKILL / "assets" / asset).is_file())
        for image, size in ((SKILL / "assets/logo.png", (512, 512)), (ROOT / "brand/social-preview.png", (1280, 640))):
            header = image.read_bytes()[:24]
            self.assertEqual(header[:8], b"\x89PNG\r\n\x1a\n")
            self.assertEqual(struct.unpack(">II", header[16:]), size)
