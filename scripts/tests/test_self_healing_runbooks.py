"""Offline checks of docs/operations/self-healing.

Every command and Settings key a runbook names must be listed in its
inventory.json with a source. Every threshold must be a Settings key. Every
flow runbook must have the same sections. With AQ_SERVER_CHECKOUT pointing at
an aq-server checkout, every name the inventory attributes to aq-server main
must exist in that checkout.
"""

import json
import os
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[2]
RUNBOOKS = ROOT / "docs" / "operations" / "self-healing"
INVENTORY = json.loads((RUNBOOKS / "inventory.json").read_text())
FLOWS = ["deploy", "worker-rollout", "repeated-failure", "exhausted-slot", "no-progress"]
SECTIONS = ["Trigger", "Thresholds", "Steps", "Verification", "Failure and rollback", "Evidence"]
SOURCES = set(INVENTORY["sources"])
# AQ command namespaces; a dotted token in one of them is read as a command.
NAMESPACES = {
    "attempt", "host", "judgment", "message", "node", "operation", "playbook",
    "project", "question", "result", "sandbox", "server", "session", "settings",
    "supervisor", "task", "wait", "worker",
}
DOTTED = re.compile(r"^[a-z_]+(\.[a-z_0-9]+)+$")


def documents():
    return {path.stem: path.read_text() for path in sorted(RUNBOOKS.glob("*.md"))}


def code_spans(text):
    return re.findall(r"`([^`\n]+)`", text)


def names(text):
    commands, settings = set(), set()
    for span in code_spans(text):
        if not DOTTED.match(span):
            continue
        head = span.split(".", 1)[0]
        if head in ("global", "project"):
            settings.add(span)
        elif head in NAMESPACES:
            commands.add(span)
    return commands, settings


def sections(text):
    found, current = {}, None
    for line in text.splitlines():
        if line.startswith("## "):
            current = line[3:].strip()
            found[current] = []
        elif current is not None:
            found[current].append(line)
    return found


class RunbookTests(unittest.TestCase):
    def test_every_flow_has_its_runbook_and_sections(self):
        docs = documents()
        for flow in FLOWS:
            with self.subTest(flow=flow):
                self.assertIn(flow, docs)
                self.assertEqual([s for s in sections(docs[flow]) if s in SECTIONS], SECTIONS)
                self.assertIn(f"({flow}.md)", docs["README"])

    def test_every_named_command_and_setting_is_in_the_inventory(self):
        for name, text in documents().items():
            commands, settings = names(text)
            with self.subTest(runbook=name):
                self.assertEqual(sorted(commands - set(INVENTORY["commands"])), [])
                self.assertEqual(sorted(settings - set(INVENTORY["settings"])), [])

    def test_the_inventory_has_no_unused_or_unsourced_entry(self):
        used_commands, used_settings = set(), set()
        for text in documents().values():
            commands, settings = names(text)
            used_commands |= commands
            used_settings |= settings
        self.assertEqual(sorted(set(INVENTORY["commands"]) - used_commands), [])
        self.assertEqual(sorted(set(INVENTORY["settings"]) - used_settings), [])
        for kind in ("commands", "settings"):
            for name, entry in INVENTORY[kind].items():
                with self.subTest(name=name):
                    self.assertIn(entry["source"], SOURCES)

    def test_thresholds_are_settings_not_constants(self):
        docs = documents()
        for flow in FLOWS:
            bullets = [l for l in sections(docs[flow])["Thresholds"] if l.startswith("- ")]
            with self.subTest(flow=flow):
                self.assertTrue(bullets)
                for bullet in bullets:
                    spans = code_spans(bullet)
                    self.assertTrue(spans, bullet)
                    self.assertIn(spans[0], INVENTORY["settings"], bullet)

    def test_host_catalog_commands_exist_in_the_pinned_catalog(self):
        for name, entry in INVENTORY["commands"].items():
            if entry["source"].startswith("aq-host-"):
                registry = json.loads((ROOT / INVENTORY["sources"][entry["source"]]["path"]).read_text())
                with self.subTest(name=name):
                    self.assertIn(name, registry["commands"])

    def test_no_new_host_catalog_is_claimed(self):
        # add07564 adds no host-catalog version (task comment de5c4b88).
        self.assertFalse((ROOT / "contracts" / "aq-host-2.15.0").exists())
        self.assertIn("publishes no catalog 2.15.0", " ".join(documents()["README"].split()))


@unittest.skipUnless(os.environ.get("AQ_SERVER_CHECKOUT"), "AQ_SERVER_CHECKOUT is not set")
class AqServerMainTests(unittest.TestCase):
    """Names attributed to aq-server main exist in the given checkout."""

    @classmethod
    def setUpClass(cls):
        server = Path(os.environ["AQ_SERVER_CHECKOUT"])
        registry = server / "crates" / "aq-command-registry" / "src"
        cls.registry = "\n".join(p.read_text() for p in registry.rglob("*.rs"))
        cls.registry += (server / "protocol" / "commands" / "v1" / "commands.json").read_text()
        cls.sources = "\n".join(p.read_text(errors="replace") for p in (server / "crates").rglob("*.rs"))
        cls.supervisor_limits = (server / "crates" / "aq-role-settings" / "src" / "supervisor.rs").read_text()

    def test_main_commands_exist(self):
        for name, entry in INVENTORY["commands"].items():
            if entry["source"] == "main":
                with self.subTest(name=name):
                    self.assertIn(f'"{name}"', self.registry)

    def test_main_settings_exist(self):
        for key, entry in INVENTORY["settings"].items():
            if entry["source"] != "main":
                continue
            parent, leaf = key.rsplit(".", 1)
            with self.subTest(key=key):
                literal = f'"{key}"' in self.sources
                field = parent == "global.supervisor_limits" and re.search(
                    rf"^\s*{re.escape(leaf)}:", self.supervisor_limits, re.M
                )
                self.assertTrue(literal or field, key)


if __name__ == "__main__":
    unittest.main()
