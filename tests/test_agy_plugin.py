from __future__ import annotations

import json
import re
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "plugin-agy"

# All seven roles omit frontmatter `model:`: on agy 1.6.1 (measured 2026-12-20),
# any explicit frontmatter `model:` (both `flash` and `inherit`) silently
# overrides `invoke_subagent`'s `Model` argument, whereas omitting `model:`
# lets per-call `Model` take effect and falls back to inheriting the parent.
ROLES = {
    "pilotfish-scout",
    "pilotfish-mech-executor",
    "pilotfish-executor",
    "pilotfish-plan-verifier",
    "pilotfish-verifier",
    "pilotfish-security-reviewer",
    "pilotfish-security-executor",
}
SKILLS = {"pilotfish-swarm"}
HARDCODED_MODEL_ID = re.compile(
    r"\b(?:gemini-\d|gemini-[a-z]+-(?:low|medium|high|xhigh)|"
    r"claude-(?:opus|sonnet|haiku)|"
    r"gemini\s+(?:neon|carbon|helium|hydrogen|\d))",
    re.I,
)
# Names the agy 1.5.15 loader resolved in a live run. An alias next to its
# canonical name (view_file + read_file) fails with "tool name conflict", and
# manage_task is always granted, so neither belongs in a role file.
KNOWN_TOOLS = {"read_file", "edit_file", "write_file", "run_command", "search_web"}
WRITE_TOOLS = {"edit_file", "write_file"}
NON_WRITERS = {
    "pilotfish-scout",
    "pilotfish-plan-verifier",
    "pilotfish-verifier",
    "pilotfish-security-reviewer",
}
LEAF = "You are a leaf agent. Do the whole assignment yourself in this conversation and never delegate."
RULE_FILE_CAP = 24_000  # bytes; agy truncates a rule file above this


def frontmatter(path: Path) -> dict[str, str]:
    text = path.read_text(encoding="utf-8")
    match = re.match(r"---\n(.*?)\n---\n", text, re.S)
    assert match, f"{path.name}: no frontmatter"
    return dict(line.split(": ", 1) for line in match.group(1).splitlines())


class AgyPluginTest(unittest.TestCase):
    def test_manifest_parses_and_is_versioned(self) -> None:
        manifest = json.loads((PLUGIN / "plugin.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["name"], "pilotfish")
        self.assertRegex(manifest["version"], r"^\d+\.\d+\.\d+$")

    def test_roles_are_leaf_subagents_with_dynamic_model_and_tools(self) -> None:
        files = {p.stem: p for p in (PLUGIN / "agents").glob("*.md")}
        self.assertEqual(set(files), ROLES)
        for name, path in files.items():
            with self.subTest(role=name):
                meta = frontmatter(path)
                self.assertEqual(meta["name"], name)
                self.assertNotIn("model", meta)
                self.assertNotIn("effort", meta)
                self.assertEqual(meta["subagent"], "true")
                self.assertEqual(meta["mainAgent"], "false")
                tools = re.fullmatch(r"\[(.*)\]", meta["tools"]).group(1).split(", ")
                self.assertEqual(len(tools), len(set(tools)))
                self.assertLessEqual(set(tools), KNOWN_TOOLS)
                if name in NON_WRITERS:
                    self.assertFalse(set(tools) & WRITE_TOOLS)
                    # The only capability boundary these roles have: run_command can write.
                    self.assertEqual(meta.get("commandExecutionPolicy"), "sandbox")
                body = path.read_text(encoding="utf-8")
                self.assertIn(LEAF, body)
                self.assertIsNone(HARDCODED_MODEL_ID.search(body))

    def test_policy_fits_the_rule_cap_and_names_only_real_roles(self) -> None:
        policy_bytes = (PLUGIN / "rules" / "AGENTS.md").read_bytes()
        self.assertLessEqual(len(policy_bytes), RULE_FILE_CAP)
        policy_text = policy_bytes.decode("utf-8")
        pattern = r"pilotfish-[a-z]+(?:-[a-z]+)?"
        self.assertEqual(set(re.findall(pattern, policy_text)), ROLES | SKILLS)
        self.assertIsNone(HARDCODED_MODEL_ID.search(policy_text))
        for path in (PLUGIN / "agents").glob("*.md"):
            body = path.read_text(encoding="utf-8")
            self.assertLessEqual(set(re.findall(pattern, body)), ROLES, path.name)

    def test_swarm_skill_covers_all_roles_and_avoids_hardcoded_models(self) -> None:
        skill_dirs = {p.parent.name: p for p in (PLUGIN / "skills").glob("*/SKILL.md")}
        self.assertEqual(set(skill_dirs), SKILLS)
        skill_path = skill_dirs["pilotfish-swarm"]
        raw = skill_path.read_bytes()
        self.assertLessEqual(len(raw), RULE_FILE_CAP)
        text = raw.decode("utf-8")
        match = re.match(r"---\n(.*?)\n---\n(.*)", text, re.S)
        self.assertIsNotNone(match)
        assert match is not None
        header, body = match.group(1), match.group(2)
        self.assertIn("name: pilotfish-swarm", header)
        self.assertIn("description:", header)
        self.assertLessEqual(len(body.encode("utf-8")), RULE_FILE_CAP)
        self.assertIsNone(HARDCODED_MODEL_ID.search(text))
        self.assertIn('swarm{action:"models", all:true}', text)
        self.assertIn('swarm{action:"model"', text)
        self.assertIn("@coordinator", text)
        self.assertIn("pdd-kit", text)
        self.assertIn("read-only by", text.lower())
        pdd_section = text.split("### PDD cross-family adversaries", 1)[1].split("\n## ", 1)[0]
        self.assertIn('workspace: "branch"', pdd_section)
        self.assertIn("without merging", pdd_section)
        self.assertIn("pause and ask the user", pdd_section)
        closeout = text.split("**Clean closeout**:", 1)[1]
        self.assertIn("PDD cross-family", closeout)
        self.assertIn("**never** merge", closeout)
        self.assertIn("discard the branch", closeout)
        for role in ROLES:
            self.assertIn(f"`{role}`", text)
            rel_link = f"../../agents/{role}.md"
            self.assertIn(rel_link, text)
            self.assertTrue((skill_path.parent / rel_link).resolve().is_file())

    def test_every_template_rule_has_a_parity_row_quoting_the_agy_policy(self) -> None:
        # The agy policy is a hand rewrite of the template, and v1.7.0 shipped
        # it without the "Plan opens restating intent" rule. docs/agy-parity.md
        # has one row per template rule unit (the same units and keys as
        # docs/enforcement.md) quoting the agy clause that carries it. This
        # fails when a template rule has no current row, or a quoted clause is
        # gone from the agy policy. It cannot check that the quote means the
        # same, and it does not watch an agy clause that no row quotes.
        # tests/test_policy.py keeps docs/enforcement.md's keys equal to the
        # template's rule lines, so equal keys here mean one row per template rule.
        enforcement = (ROOT / "docs" / "enforcement.md").read_text(encoding="utf-8")
        expected = re.findall(r"(?m)^\| \d+ \| `([0-9a-f]{8})` \|", enforcement)
        self.assertEqual(len(expected), len(set(expected)))
        table = (ROOT / "docs" / "agy-parity.md").read_text(encoding="utf-8")
        rows = re.findall(r"(?m)^\| \d+ \| `([0-9a-f]{8})` \| [^|]+ \| ([^|]+) \| [^|]+ \|$", table)
        self.assertEqual(
            sorted(key for key, _ in rows),
            sorted(expected),
            "a template rule changed: reread its row in docs/agy-parity.md against "
            "plugin-agy/rules/AGENTS.md, then update its Key.",
        )
        policy = (PLUGIN / "rules" / "AGENTS.md").read_text(encoding="utf-8")
        for key, cell in rows:
            quotes = re.findall(r"“([^”]+)”", cell)
            self.assertTrue(quotes, key)
            for quote in quotes:
                self.assertIn(quote, policy, f"row {key}")

    def test_model_floor_hook_warns_only_on_the_weak_tiers(self) -> None:
        hooks = json.loads((PLUGIN / "hooks.json").read_text(encoding="utf-8"))
        (handler,) = hooks["pilotfish-model-floor"]["SessionStart"]
        compact, spaced = (",", ":"), (", ", ": ")
        cases = [
            ("gemini-4-hydrogen-tiered-high", compact, True),
            ("gemini-3.8-flash-high", compact, True),
            ("gemini-3.5-flash-lite", compact, True),
            ("models/Gemini-4-Hydrogen (High)", compact, True),
            ("gemini-4-hydrogen-medium", spaced, True),
            ("gemini-helium-low", compact, True),
            ("gemini-helium-high", compact, True),
            ("gemini-helium-tiered-xhigh", compact, True),
            ("gemini-4-neon-low", compact, True),
            ("gemini-4-carbon-low", spaced, True),
            ("claude-opus-5-5-low", compact, True),
            ("Gemini Neon (Low)", compact, True),
            ("gemini-pro-orchestrator-neon", compact, True),
            ("Orchestrator (Neon)", spaced, True),
            ("gemini-4-neon-high", compact, False),
            ("gemini-4-neon-medium", compact, False),
            ("gemini-4-neon-xhigh", compact, False),
            ("gemini-4-carbon-high", compact, False),
            ("gemini-4-carbon-medium", compact, False),
            ("claude-opus-5-5-high", compact, False),
            ("claude-opus-5-5-medium", compact, False),
            ("auto", spaced, False),
        ]
        for model, separators, warns in cases:
            with self.subTest(model=model, separators=separators):
                # A decoy inside the user's text must not decide the result.
                payload = json.dumps(
                    {"lastUserInput": 'x "modelName":"flash"', "modelName": model, "transcriptPath": "/t"},
                    separators=separators,
                )
                # agy runs a plugin hook with the plugin folder as its directory.
                out = subprocess.run(
                    handler["command"], shell=True, cwd=PLUGIN, input=payload,
                    capture_output=True, text=True, check=True,
                ).stdout
                steps = json.loads(out).get("injectSteps", [])
                self.assertEqual(bool(steps), warns)
                if warns:
                    msg = steps[0]["systemMessage"]["systemMessage"]
                    self.assertIn(model, msg)
                    self.assertIn("invoke_subagent", msg)
                    self.assertIn("pilotfish-swarm", msg)
                    self.assertIn("do NOT ignore it", msg)
                    self.assertIn("pilotfish-security-reviewer", msg)

if __name__ == "__main__":
    unittest.main()
