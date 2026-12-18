from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "plugin-pi"
ROLES_TS = PLUGIN / "extensions" / "roles.ts"

READ_ONLY = ["read", "grep", "find", "ls"]
# Independent copy of the tool table: the test, not the code under test, says what each role may do.
EXPECTED_TOOLS = {
    "scout": READ_ONLY,
    "plan-verifier": READ_ONLY,
    "security-reviewer": READ_ONLY,
    "verifier": READ_ONLY + ["bash"],
    "mech-executor": READ_ONLY + ["bash", "edit", "write"],
    "executor": READ_ONLY + ["bash", "edit", "write"],
    "security-executor": READ_ONLY + ["bash", "edit", "write"],
}
ROLES = set(EXPECTED_TOOLS)
BASH_ROLES = {r for r, t in EXPECTED_TOOLS.items() if "bash" in t}
READ_ONLY_ROLES = ROLES - BASH_ROLES
# Every field a definition may carry. A new field is a new capability: add it here only on purpose.
DEFINITION_FIELDS = {"description", "systemPrompt", "tools", "extensions", "defaultContext", "subagentOnlyExtensions"}
# Provider and model names that must not be hard-coded anywhere under plugin-pi (users differ; README uses placeholders).
MODEL_ID = re.compile(r"\b(?:gemini-\w|claude-(?:opus|sonnet|haiku|\d)|gpt-\d|gpt-oss|deepseek-|glm-\d|qwen\d|llama\d|mistral-)", re.I)
LEAF = "You are a leaf agent. Do the whole assignment yourself in this conversation and never delegate."
# POLICY.md is injected into the system prompt of every main-session turn; this is a self-imposed budget
# (the agy rule-file cap, 24,000 bytes), not a measured pi limit.
POLICY_CAP = 24_000

RUNNER = """
import { readFileSync } from "node:fs";
const m = await import(process.argv[1]);
const { fn, args } = JSON.parse(readFileSync(0, "utf-8"));
try {
  const a = args.map((x) => (x && x.__unset ? undefined : x));
  const out = fn === "buildRegistrations"
    ? m.buildRegistrations(m.loadRolePrompts(), a[0], a[1] && { chosen: a[1].chosen, omit: new Set(a[1].omit) })
    : fn === "pickModel" // args: entries, catalog [{provider,id,api?}], authed ["p/id"], extension providers
      ? m.pickModel(a[0], (p, id) => a[1].find((x) => x.provider === p && x.id === id), (x) => a[2].includes(`${x.provider}/${x.id}`), new Set(a[3]))
      : typeof m[fn] === "function" ? m[fn](...a) : m[fn];
  console.log(JSON.stringify({ ok: out }));
} catch (e) { console.log(JSON.stringify({ err: String(e.message) })); }
"""
UNSET = {"__unset": True}


def _node_loads_ts() -> bool:
    if shutil.which("node") is None:
        return False
    out = subprocess.run(["node", "--version"], capture_output=True, text=True).stdout.strip().lstrip("v")
    try:
        major, minor = (int(x) for x in out.split(".")[:2])
    except ValueError:  # a broken shim prints nothing usable: skip, do not take the module down
        return False
    return (major, minor) >= (23, 6) or (major == 22 and minor >= 18)


NODE_LOADS_TS = _node_loads_ts()


def call(fn: str, *args):
    """Run an export of roles.ts under a node that strips TS types natively (22.18+ or 23.6+)."""
    if not NODE_LOADS_TS:
        # Only the roles.ts tests need node; the file and parity checks still run without it.
        raise unittest.SkipTest("the plugin-pi roles tests need a node that loads .ts files (22.18+ or 23.6+)")
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", RUNNER, ROLES_TS.as_uri()],
        input=json.dumps({"fn": fn, "args": list(args)}),
        capture_output=True, text=True, check=True,
    )
    return json.loads(proc.stdout)


def register(child_extensions=UNSET, models=None) -> dict:
    """buildRegistrations(loadRolePrompts(), childExtensions, models) as {name: definition}."""
    result = call("buildRegistrations", child_extensions, *([models] if models else []))
    assert "ok" in result, result
    return {r["name"]: r["definition"] for r in result["ok"]}


def ok(result):
    assert "ok" in result, result
    return result["ok"]


def frontmatter(path: Path) -> dict[str, str]:
    match = re.match(r"---\n(.*?)\n---\n", path.read_text(encoding="utf-8"), re.S)
    assert match, f"{path.name}: no frontmatter"
    return dict(line.split(": ", 1) for line in match.group(1).splitlines())


def readme_json_blocks() -> list[dict]:
    text = (PLUGIN / "README.md").read_text(encoding="utf-8")
    return [json.loads(b) for b in re.findall(r"```json\n(.*?)```", text, re.S)]


class PiRolesTest(unittest.TestCase):
    def test_every_definition_carries_exactly_the_table(self) -> None:
        defs = register([])
        self.assertEqual(set(defs), {f"pilotfish-{r}" for r in ROLES})
        for role, tools in EXPECTED_TOOLS.items():
            with self.subTest(role=role):
                d = defs[f"pilotfish-{role}"]
                self.assertEqual(d["tools"], tools)
                self.assertEqual(d.get("extensions"), [])  # no ambient extensions, foreground or background
                self.assertEqual(d.get("defaultContext"), "fresh")
                self.assertTrue(set(d) <= DEFINITION_FIELDS, set(d) - DEFINITION_FIELDS)
                for absent in ("model", "thinking", "subagent", "allowNestedSubagents", "maxSubagentDepth", "mcpDirectTools"):
                    self.assertNotIn(absent, d)
                self.assertNotIn("subagent", d["tools"])
                self.assertTrue({"codemode", "tool_search"}.isdisjoint(d["tools"]))
                self.assertFalse([t for t in d["tools"] if "*" in t or t.startswith(("mcp__", "+", "-"))])
                meta = frontmatter(PLUGIN / "agents" / f"pilotfish-{role}.md")
                self.assertEqual(d["description"], meta["description"])
                self.assertIn(LEAF, d["systemPrompt"])
                self.assertNotIn("name: pilotfish", d["systemPrompt"])  # frontmatter stripped

    def test_bash_roles_carry_the_child_extensions_and_read_only_roles_never_do(self) -> None:
        for listed in ([], ["/opt/gate.ts", "/opt/other/gate2.ts"]):
            defs = register(listed)
            for role in ROLES:
                with self.subTest(role=role, listed=listed):
                    d = defs[f"pilotfish-{role}"]
                    if role in BASH_ROLES:
                        self.assertEqual(d["subagentOnlyExtensions"], listed)
                    else:
                        self.assertNotIn("subagentOnlyExtensions", d)

    def test_bash_roles_are_omitted_while_child_extensions_is_unset(self) -> None:
        for unset in (UNSET, None):
            with self.subTest(unset=unset):
                self.assertEqual(set(register(unset)), {f"pilotfish-{r}" for r in READ_ONLY_ROLES})

    def test_child_extensions_must_be_a_list_of_absolute_paths_outside_the_plugin(self) -> None:
        self.assertEqual(call("checkExtension", "/opt/gate.ts"), {"ok": "/opt/gate.ts"})
        inside = str(PLUGIN / "extensions" / "pilotfish.ts")
        bad = [
            "gate.ts", "./gate.ts", "../gate.ts", "builtin:mcp", "npm:some-pkg", "", 42, None,
            str(PLUGIN), inside, str(PLUGIN / "extensions" / ".." / "extensions" / "pilotfish.ts"),
            str(PLUGIN / "..x" / "gate.ts"),
        ]
        for entry in bad:
            with self.subTest(entry=entry):
                self.assertIn("err", call("checkExtension", entry))
                self.assertIn("err", call("buildRegistrations", [entry]))
        lower = inside.lower()
        if Path(lower).exists():  # a case variant on a case-insensitive disk
            self.assertIn("err", call("checkExtension", lower))
        for shape in ("/opt/gate.ts", {"0": "/opt/gate.ts"}):
            with self.subTest(shape=shape):
                self.assertIn("err", call("buildRegistrations", shape))
        with tempfile.TemporaryDirectory() as copy:  # another copy of the package (worktree or clone)
            (Path(copy) / "package.json").write_text('{"name": "pilotfish-pi"}', encoding="utf-8")
            (Path(copy) / "extensions").mkdir()
            self.assertIn("err", call("checkExtension", str(Path(copy) / "extensions" / "pilotfish.ts")))


class PiPlaceholderTest(unittest.TestCase):
    def test_placeholder_holds_a_name_and_cannot_run(self) -> None:
        d = ok(call("placeholder", "pilotfish-executor", "no childExtensions"))
        self.assertEqual(d, {
            "description": "pilotfish-executor is not available this session (no childExtensions); do not launch it",
            "systemPrompt": "Reply only: NOT CONFIGURED.",
            "tools": [],  # an explicit empty allowlist, never omitted (omitted = pi's default tools)
            "extensions": [],
            "defaultContext": "fresh",
            "outputMode": "file-only",  # no `output`: rejected before the model step; settings cannot change it
            "model": "pilotfish-withheld/none",
        })
        self.assertEqual(call("PLACEHOLDER_MODEL"), {"ok": "pilotfish-withheld/none"})


class PiModelChainsTest(unittest.TestCase):
    def test_entry_syntax(self) -> None:
        cases = {
            "acme/fast:low": {"provider": "acme", "id": "fast", "thinking": "low"},
            "acme/fast": {"provider": "acme", "id": "fast"},
            "router/vendor/fast:max": {"provider": "router", "id": "vendor/fast", "thinking": "max"},  # first `/` splits
            "local/fast:8b": {"provider": "local", "id": "fast:8b"},  # not a level: part of the id
            "local/fast:8b:high": {"provider": "local", "id": "fast:8b", "thinking": "high"},
        }
        for raw, want in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(call("parseEntry", raw), {"ok": want})
        for bad in ("fast", "/fast", "acme/", "acme/:low", 5, None):
            with self.subTest(bad=bad):
                self.assertIn("err", call("parseEntry", bad))

    def test_models_are_validated_per_role(self) -> None:
        self.assertEqual(ok(call("parseModels", UNSET)), {"chains": {}, "invalid": {}, "unknownKeys": []})
        for bad in ("x", [], 3, None):  # JSON null too: only a missing key means "no chains"
            with self.subTest(bad=bad):
                self.assertIn("err", call("parseModels", bad))  # caller then registers no role
        out = ok(call("parseModels", {
            "pilotfish-scout": ["acme/fast:low", "beta/fast"],
            "pilotfish-executor": [],
            "pilotfish-verifier": ["acme/fast", "nope"],
            "pilotfish-plan-verifier": "acme/fast",
            "pilotfish-security-reviewer": ["acme/fast:low", "beta/fast", "acme/fast:high"],  # a model twice
            "pilotfish-typo": ["acme/fast"],
        }))
        self.assertEqual(out["chains"], {"pilotfish-scout": [
            {"provider": "acme", "id": "fast", "thinking": "low"}, {"provider": "beta", "id": "fast"}]})
        self.assertEqual(set(out["invalid"]), {"pilotfish-executor", "pilotfish-verifier", "pilotfish-plan-verifier",
                                               "pilotfish-security-reviewer"})
        self.assertIn("appears twice", out["invalid"]["pilotfish-security-reviewer"])
        self.assertEqual(out["unknownKeys"], ["pilotfish-typo"])

    def test_pick_takes_the_first_usable_entry_and_keeps_the_rest_in_order(self) -> None:
        e = lambda p, i, t=None: {"provider": p, "id": i, **({"thinking": t} if t else {})}
        catalog = [e("noauth", "m"), e("ext", "m"), {"provider": "virt", "id": "m", "api": "pi-virtual"},
                   e("a", "m"), e("b", "m"), e("c", "m")]
        authed = ["ext/m", "virt/m", "a/m", "b/m", "c/m"]
        chain = [e("missing", "m"), e("noauth", "m"), e("ext", "m"), e("virt", "m"), e("a", "m", "low"), e("b", "m"), e("c", "m", "high")]
        out = ok(call("pickModel", chain, catalog, authed, ["ext"]))
        self.assertEqual(out["chosen"], e("a", "m", "low"))
        self.assertEqual(out["rest"], [e("b", "m"), e("c", "m", "high")])
        self.assertEqual([s["reason"] for s in out["skipped"]], [
            "not found", "no credentials configured", "provider registered or changed by an extension", "virtual model"])
        none = ok(call("pickModel", chain[:4], catalog, authed, ["ext"]))
        self.assertNotIn("chosen", none)
        self.assertEqual(none["rest"], [])

    def test_registration_carries_the_chosen_model_and_omits_failed_chains(self) -> None:
        defs = register([], {"chosen": {"pilotfish-scout": {"provider": "a", "id": "m", "thinking": "low"},
                                        "pilotfish-executor": {"provider": "b", "id": "m"}},
                             "omit": ["pilotfish-verifier", "pilotfish-plan-verifier"]})
        self.assertEqual(set(defs), {f"pilotfish-{r}" for r in ROLES} - {"pilotfish-verifier", "pilotfish-plan-verifier"})
        self.assertEqual((defs["pilotfish-scout"]["model"], defs["pilotfish-scout"]["thinking"]), ("a/m", "low"))
        self.assertEqual(defs["pilotfish-executor"]["model"], "b/m")
        self.assertNotIn("thinking", defs["pilotfish-executor"])
        for name in ("pilotfish-security-reviewer", "pilotfish-mech-executor"):
            self.assertNotIn("model", defs[name])
            self.assertNotIn("thinking", defs[name])


class PiPluginFilesTest(unittest.TestCase):
    def test_role_files_are_prompt_bodies_with_name_and_description_only(self) -> None:
        files = {p.stem: p for p in (PLUGIN / "agents").glob("*.md")}
        self.assertEqual(set(files), {f"pilotfish-{r}" for r in ROLES})
        for role in ROLES:
            with self.subTest(role=role):
                path = files[f"pilotfish-{role}"]
                meta = frontmatter(path)
                self.assertEqual(set(meta), {"name", "description"})  # tools live in roles.ts, never in a file
                self.assertEqual(meta["name"], f"pilotfish-{role}")
                self.assertTrue(meta["description"])
                self.assertIn(LEAF, path.read_text(encoding="utf-8"))
        self.assertEqual(call("ROLE_TOOLS"), {"ok": EXPECTED_TOOLS})  # last: skipped without node

    def test_role_files_name_only_real_roles(self) -> None:
        pattern = r"pilotfish-[a-z]+(?:-[a-z]+)?"
        for path in (PLUGIN / "agents").glob("*.md"):
            self.assertLessEqual(set(re.findall(pattern, path.read_text(encoding="utf-8"))), {f"pilotfish-{r}" for r in ROLES}, path.name)

    def test_package_declares_peers_only_and_exports_no_agents(self) -> None:
        pkg = json.loads((PLUGIN / "package.json").read_text(encoding="utf-8"))
        self.assertNotIn("dependencies", pkg)
        self.assertNotIn("subagents", pkg)  # no `subagents.agents` export: roles are registered at runtime
        self.assertTrue(pkg["peerDependencies"])
        self.assertEqual(set(pkg["peerDependencies"].values()), {"*"})
        self.assertEqual(pkg["pi"]["extensions"], ["./extensions/pilotfish.ts"])
        for entry in pkg["pi"]["extensions"]:
            self.assertTrue((PLUGIN / entry).is_file(), entry)
        self.assertFalse((PLUGIN / "extensions" / "child-args.ts").exists())

    def test_license_is_the_repo_license(self) -> None:
        self.assertEqual((PLUGIN / "LICENSE").read_bytes(), (ROOT / "LICENSE").read_bytes())

    def test_extension_source_facts_that_need_a_live_pi_to_observe(self) -> None:
        # Not a guard: pilotfish.ts needs the pi host to load, so these facts are only checked live
        # (plugin-pi/docs/live-check.md). This scan only notices a deletion of the lines that carry them.
        src = (PLUGIN / "extensions" / "pilotfish.ts").read_text(encoding="utf-8")
        for needle in ["PI_SUBAGENT_CHILD", "REGISTER_EVENT", "session_start", "session_shutdown", "before_agent_start",
                       "pilotfish_policy", "getRegisteredProviderIds", "buildRegistrations("]:
            self.assertIn(needle, src)
        self.assertLess(src.index("PI_SUBAGENT_CHILD"), src.index("pi.on("))  # the child guard comes first
        for gone in ["pilotfish_agent", "spawn", "registerTool"]:
            self.assertNotIn(gone, src)

    def test_no_model_id_anywhere_under_plugin_pi(self) -> None:
        # The live-check record names the models a measured run used; that is evidence, not configuration.
        for path in PLUGIN.rglob("*"):
            if path.is_file() and path.name not in ("LICENSE", "live-check.md"):
                with self.subTest(path=str(path.relative_to(PLUGIN))):
                    self.assertIsNone(MODEL_ID.search(path.read_text(encoding="utf-8")))

    def test_readme_model_scope_example_names_exactly_the_role_table(self) -> None:
        scopes = [b["subagents"]["modelScope"] for b in readme_json_blocks() if "modelScope" in b.get("subagents", {})]
        self.assertEqual(len(scopes), 1)
        scope = scopes[0]
        self.assertIs(scope["enforce"], True)
        self.assertIs(scope["strict"], True)
        # Agent keys are exact names, not globs; `inherit` and `scoped` expand to the parent's model.
        self.assertEqual(set(scope["agents"]), {f"pilotfish-{r}" for r in ROLES})
        allows = [scope.get("allow", [])] + [a["allow"] for a in scope["agents"].values()]
        for allow in allows:
            self.assertIsInstance(allow, list)
            self.assertTrue(set(allow).isdisjoint({"inherit", "scoped"}))
        for a in scope["agents"].values():
            self.assertTrue(a["allow"])

    def test_readme_settings_example_overrides_only_model_and_thinking_of_real_roles(self) -> None:
        blocks = [b["subagents"] for b in readme_json_blocks() if "agentOverrides" in b.get("subagents", {})]
        self.assertEqual(len(blocks), 1)
        overrides = blocks[0]["agentOverrides"]
        self.assertTrue(overrides)
        self.assertLessEqual(set(overrides), {f"pilotfish-{r}" for r in ROLES})
        for name, fields in overrides.items():
            self.assertLessEqual(set(fields), {"model", "thinking"}, name)

    def test_readme_states_the_conditions_a_user_must_know(self) -> None:
        readme = (PLUGIN / "README.md").read_text(encoding="utf-8")
        for needle in ["pi-subagents", "pi install", "agentOverrides", "modelScope", "childExtensions", "pilotfish.json",
                       "disabledFeatures", "session-sharing", "agent-management", "autoResume", "Lost from v1",
                       "agentScope", "codemode", "tool_search"]:
            self.assertIn(needle, readme)
        for role in ROLES:
            self.assertIn(f"`{role}`", readme)

    def test_policy_fits_the_cap_and_names_only_real_roles(self) -> None:
        raw = (PLUGIN / "rules" / "POLICY.md").read_bytes()
        self.assertLessEqual(len(raw), POLICY_CAP)
        text = raw.decode("utf-8")
        names = set(re.findall(r"pilotfish-[a-z<][a-z>-]*", text))
        self.assertLessEqual(names, {f"pilotfish-{r}" for r in ROLES} | {"pilotfish-<role>"})
        self.assertIsNone(MODEL_ID.search(text))
        for role in ROLES:
            self.assertIn(f"`{role}`", text)
        for gone in ["pilotfish_agent", "invoke_subagent", "swarm", "TypeName", "Workspace: branch"]:
            self.assertNotIn(gone, text)

    def test_policy_carries_the_pi_subagents_call_rules(self) -> None:
        text = (PLUGIN / "rules" / "POLICY.md").read_text(encoding="utf-8")
        for needle in [
            'subagent({agent: "pilotfish-<role>"', 'options: {context: "fresh"}', "Never pass `machine` or `share`",
            "never put a pilotfish role in a workflow", "Never pass `agentScope`", "Pass `cwd` only for this session's project or one of its worktrees",
            "wait for each result and read it before any work that depends on it", "keeps running after the turn",
            "Never `eject`, `disable`, `update`", "stored on disk", "has no path scope", "Never pick a provider an extension registers",
            "`provider/id[:level]`", "do not rely on it and tell the user",
        ]:
            self.assertIn(needle, text)

    def test_every_template_rule_has_a_parity_row_quoting_the_pi_policy(self) -> None:
        # Same check as tests/test_agy_plugin.py, against plugin-pi/rules/POLICY.md: one row per
        # template rule unit (keys from docs/enforcement.md), each quoting a clause still in the policy.
        enforcement = (ROOT / "docs" / "enforcement.md").read_text(encoding="utf-8")
        expected = re.findall(r"(?m)^\| \d+ \| `([0-9a-f]{8})` \|", enforcement)
        self.assertEqual(len(expected), len(set(expected)))
        table = (PLUGIN / "docs" / "pi-parity.md").read_text(encoding="utf-8")
        rows = re.findall(r"(?m)^\| \d+ \| `([0-9a-f]{8})` \| [^|]+ \| ([^|]+) \| [^|]+ \|$", table)
        self.assertEqual(
            sorted(key for key, _ in rows), sorted(expected),
            "a template rule changed: reread its row in plugin-pi/docs/pi-parity.md against "
            "plugin-pi/rules/POLICY.md, then update its Key.",
        )
        policy = (PLUGIN / "rules" / "POLICY.md").read_text(encoding="utf-8")
        for key, cell in rows:
            quotes = re.findall(r"“([^”]+)”", cell)
            self.assertTrue(quotes, key)
            for quote in quotes:
                self.assertIn(quote, policy, f"row {key}")


if __name__ == "__main__":
    unittest.main()
