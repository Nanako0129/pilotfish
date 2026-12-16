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
CHILD_ARGS = PLUGIN / "extensions" / "child-args.ts"

READ_ONLY = ["read", "grep", "find", "ls"]
# Independent copy of the allowlist table: the test, not the code under test, says what each role may do.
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
THINKING = ["off", "minimal", "low", "medium", "high", "xhigh", "max"]
HARDCODED_MODEL_ID = re.compile(r"\b(?:gemini-\d|claude-(?:opus|sonnet|haiku))", re.I)
LEAF = "You are a leaf agent. Do the whole assignment yourself in this conversation and never delegate."
# POLICY.md is injected into the system prompt of every main-session turn; this is a self-imposed budget
# (the agy rule-file cap, 24,000 bytes), not a measured pi limit.
POLICY_CAP = 24_000

RUNNER = """
import { readFileSync } from "node:fs";
const m = await import(process.argv[1]);
const { fn, args } = JSON.parse(readFileSync(0, "utf-8"));
try { console.log(JSON.stringify({ ok: typeof m[fn] === "function" ? m[fn](...args) : m[fn] })); }
catch (e) { console.log(JSON.stringify({ err: String(e.message) })); }
"""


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
    """Run an export of child-args.ts under a node that strips TS types natively (22.18+ or 23.6+)."""
    if not NODE_LOADS_TS:
        # Only the argv tests need node; the file and parity checks still run without it.
        raise unittest.SkipTest("the plugin-pi argv tests need a node that loads .ts files (22.18+ or 23.6+)")
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", RUNNER, CHILD_ARGS.as_uri()],
        input=json.dumps({"fn": fn, "args": list(args)}),
        capture_output=True, text=True, check=True,
    )
    return json.loads(proc.stdout)


def build(role: str, task: str = "do it", **opts):
    # Shell roles refuse an unset childExtensions; default to an explicit [] unless a test unsets it.
    opts.setdefault("childExtensions", [])
    if opts["childExtensions"] is UNSET:
        del opts["childExtensions"]
    return call("buildChildArgs", role, {"task": task, "promptFile": "/tmp/p/prompt.md", **opts})


UNSET = object()


def frontmatter(path: Path) -> dict[str, str]:
    match = re.match(r"---\n(.*?)\n---\n", path.read_text(encoding="utf-8"), re.S)
    assert match, f"{path.name}: no frontmatter"
    return dict(line.split(": ", 1) for line in match.group(1).splitlines())


def expected_argv(role: str, task: str = "do it") -> list[str]:
    return [
        "--mode", "json", "-p", "--no-session", "--no-extensions", "--no-mcp",
        "--exclude-tools", "mcp__*", "--no-approve",
        "--tools", ",".join(EXPECTED_TOOLS[role]),
        "--append-system-prompt", "/tmp/p/prompt.md",
    ]


class PiChildArgsTest(unittest.TestCase):
    def test_exact_argv_per_role(self) -> None:
        for role in ROLES:
            with self.subTest(role=role):
                self.assertEqual(build(role), {"ok": expected_argv(role)})

    def test_read_only_roles_lack_write_tools_and_extensions(self) -> None:
        for role in READ_ONLY_ROLES:
            with self.subTest(role=role):
                # Even a configured, valid childExtensions list must not reach a read-only role.
                argv = build(role, childExtensions=["/opt/gate.ts"])["ok"]
                tools = argv[argv.index("--tools") + 1].split(",")
                self.assertFalse(set(tools) & {"bash", "write", "edit"})
                self.assertNotIn("-e", argv)
                self.assertNotIn("--extension", argv)

    def test_no_role_can_reach_mcp_through_codemode_or_tool_search(self) -> None:
        for role in ROLES:
            with self.subTest(role=role):
                argv = build(role)["ok"]
                tools = argv[argv.index("--tools") + 1].split(",")
                self.assertTrue({"codemode", "tool_search"}.isdisjoint(tools))
                self.assertFalse([t for t in tools if "*" in t or t.startswith(("mcp__", "+", "-"))])
                self.assertEqual(argv[argv.index("--exclude-tools") + 1], "mcp__*")  # bare: spawned with shell:false

    def test_task_never_enters_argv(self) -> None:
        # The task goes to the child's stdin (pilotfish.ts): not in the process list, no ARG_MAX, literal.
        for task in ["--approve", "@/etc/passwd", "-e /tmp/evil.ts", "--tools bash", "secret brief"]:
            with self.subTest(task=task):
                argv = build("executor", task)["ok"]
                self.assertEqual(argv, expected_argv("executor"))
                self.assertFalse([a for a in argv if task in a])

    def test_child_extensions_are_absolute_and_outside_the_plugin(self) -> None:
        for role in BASH_ROLES:
            with self.subTest(role=role):
                argv = build(role, childExtensions=["/opt/gate.ts", "/opt/other/gate2.ts"])["ok"]
                tail = argv[argv.index("-e"):]
                self.assertEqual(tail, ["-e", "/opt/gate.ts", "-e", "/opt/other/gate2.ts"])
        inside = str(PLUGIN / "extensions" / "pilotfish.ts")
        bad = [
            "gate.ts", "./gate.ts", "../gate.ts", "builtin:mcp", "npm:some-pkg", "",
            str(PLUGIN), inside, str(PLUGIN / "extensions" / ".." / "extensions" / "pilotfish.ts"),
        ]
        for entry in bad:
            with self.subTest(entry=entry):
                self.assertIn("err", build("executor", childExtensions=[entry]))
        self.assertIn("err", build("executor", childExtensions=[42]))
        # Bypass shapes from review: a `..x` directory inside the plugin, a case variant on a
        # case-insensitive disk, and another copy of the package (another worktree or clone).
        for entry in [str(PLUGIN / "..x" / "gate.ts"), inside.lower() if Path(inside.lower()).exists() else inside]:
            with self.subTest(entry=entry):
                self.assertIn("err", build("executor", childExtensions=[entry]))
        with tempfile.TemporaryDirectory() as copy:
            (Path(copy) / "package.json").write_text('{"name": "pilotfish-pi"}', encoding="utf-8")
            (Path(copy) / "extensions").mkdir()
            self.assertIn("err", build("executor", childExtensions=[str(Path(copy) / "extensions" / "pilotfish.ts")]))

    def test_shell_roles_refuse_unset_child_extensions(self) -> None:
        for role in BASH_ROLES:
            with self.subTest(role=role):
                for unset in (UNSET, None):
                    result = build(role, childExtensions=unset)
                    self.assertIn("err", result)
                    self.assertIn('Set "childExtensions" in', result["err"])  # the remedy, not any error naming the key
                self.assertNotIn("-e", build(role, childExtensions=[])["ok"])
        for role in READ_ONLY_ROLES:
            with self.subTest(role=role):
                self.assertEqual(build(role, childExtensions=UNSET)["ok"], expected_argv(role))

    def test_malformed_tool_lists_throw(self) -> None:
        self.assertEqual(call("validateTools", ["read", "bash"]), {"ok": ["read", "bash"]})
        for tools in [[], ["*"], ["-bash"], ["+bash"], ["read", "*"], ["mcp__x"], ["codemode"], ["tool_search"],
                      ["read", "read"], ["Bash"], ["read,bash"], "read"]:
            with self.subTest(tools=tools):
                self.assertIn("err", call("validateTools", tools))

    def test_role_must_be_one_of_the_seven(self) -> None:
        for role in ["../x", "../../etc/passwd", "scout/../x", "", "Scout", "constructor", "__proto__", "toString", "pilotfish-scout"]:
            with self.subTest(role=role):
                self.assertIn("err", build(role))

    def test_model_override_is_exact_provider_id_level(self) -> None:
        argv = build("scout", model="google-ai-ultra/gemini-3.5-flash-lite")["ok"]
        self.assertEqual(argv[argv.index("--provider"):argv.index("--provider") + 4],
                         ["--provider", "google-ai-ultra", "--model", "gemini-3.5-flash-lite"])
        self.assertNotIn("--thinking", argv)
        argv = build("scout", model="google-ai-ultra/gemini-3.5-flash-lite:high")["ok"]
        self.assertEqual(argv[argv.index("--model") + 1], "gemini-3.5-flash-lite")
        self.assertEqual(argv[argv.index("--thinking") + 1], "high")
        # A colon that is not a thinking level belongs to the id.
        argv = build("scout", model="ollama/llama3:8b")["ok"]
        self.assertEqual(argv[argv.index("--model") + 1], "llama3:8b")
        # The user's pinned level beats the per-call argument (the policy passes one on every call).
        argv = build("scout", model="a/b:high", thinking="low")["ok"]
        self.assertEqual(argv[argv.index("--thinking") + 1], "high")
        argv = build("scout", model="a/b", thinking="low")["ok"]
        self.assertEqual(argv[argv.index("--thinking") + 1], "low")
        # The parent's own model passes through unparsed, a level-like suffix included.
        argv = build("scout", parentModel={"provider": "zai", "id": "GLM-5.1-FP8:high"})["ok"]
        self.assertEqual(argv[argv.index("--provider"):argv.index("--provider") + 4],
                         ["--provider", "zai", "--model", "GLM-5.1-FP8:high"])
        self.assertNotIn("--thinking", argv)
        # Real catalogue ids carry `@` and `~`; the shape check must pass them (existence is checked
        # against pi's model registry in pilotfish.ts, which this pure-module test cannot load).
        for model, mid in [("cloudflare-workers-ai/@cf/cloudflare/clef", "@cf/cloudflare/clef"),
                           ("openrouter/~anthropic/claude-sonnet-latest", "~anthropic/claude-sonnet-latest")]:
            argv = build("scout", model=model)["ok"]
            self.assertEqual(argv[argv.index("--model") + 1], mid)
        for model in ["sonnet", "sonnet:high", "gemini", "/id", "p/", "p/a b", "--x/y", "p/--x", "p/id\n", "p//", ""]:
            with self.subTest(model=model):
                self.assertIn("err", build("scout", model=model))

    def test_thinking_is_one_of_the_documented_levels(self) -> None:
        for level in THINKING:
            argv = build("scout", thinking=level)["ok"]
            self.assertEqual(argv[argv.index("--thinking") + 1], level)
        for level in ["", "ultra", "--tools", "HIGH"]:
            with self.subTest(level=level):
                self.assertIn("err", build("scout", thinking=level))

    def test_prompt_file_is_required(self) -> None:
        self.assertIn("err", call("buildChildArgs", "scout", {"promptFile": ""}))

    def test_child_stdin_keeps_the_brief_as_text(self) -> None:
        # pi dispatches a prompt starting with "/" as a command, skill or template, and drops a blank one.
        for task in ["/review the diff", "/skill:x", "--approve", "@/etc/passwd", "plain brief"]:
            with self.subTest(task=task):
                self.assertEqual(call("childStdin", task), {"ok": f"Task: {task}"})
        for task in ["", "   \n\t", None, 1]:
            with self.subTest(task=task):
                self.assertIn("err", call("childStdin", task))

    def test_extension_providers_fail_closed(self) -> None:
        ext = ["acme", "anthropic"]
        # A provider no extension touches passes for every role.
        for role in ROLES:
            self.assertNotIn("err", call("checkProviderReachable", role, "google", ext, None))
        # Read-only roles never load extensions, so an extension provider is refused even with a list.
        for role in READ_ONLY_ROLES:
            with self.subTest(role=role):
                result = call("checkProviderReachable", role, "anthropic", ext, ["/opt/acme.ts"])
                self.assertIn("err", result)
                self.assertIn("Pin models.", result["err"])
        # Bash roles pass only when they load extensions back.
        for role in BASH_ROLES:
            with self.subTest(role=role):
                for exts in (None, []):
                    self.assertIn("err", call("checkProviderReachable", role, "acme", ext, exts))
                self.assertNotIn("err", call("checkProviderReachable", role, "acme", ext, ["/opt/acme.ts"]))


class PiPluginFilesTest(unittest.TestCase):
    def test_role_files_match_the_table(self) -> None:
        files = {p.stem: p for p in (PLUGIN / "agents").glob("*.md")}
        self.assertEqual(set(files), {f"pilotfish-{r}" for r in ROLES})
        for role, tools in EXPECTED_TOOLS.items():
            with self.subTest(role=role):
                path = files[f"pilotfish-{role}"]
                meta = frontmatter(path)
                self.assertEqual(meta["name"], f"pilotfish-{role}")
                self.assertEqual(meta["tools"].split(","), tools)
                self.assertTrue(meta["description"])
                self.assertIn(LEAF, path.read_text(encoding="utf-8"))
        self.assertEqual(call("ROLE_TOOLS"), {"ok": EXPECTED_TOOLS})  # last: skipped without node

    def test_role_files_name_only_real_roles(self) -> None:
        pattern = r"pilotfish-[a-z]+(?:-[a-z]+)?"
        for path in (PLUGIN / "agents").glob("*.md"):
            self.assertLessEqual(set(re.findall(pattern, path.read_text(encoding="utf-8"))), {f"pilotfish-{r}" for r in ROLES}, path.name)

    def test_package_declares_peers_only(self) -> None:
        pkg = json.loads((PLUGIN / "package.json").read_text(encoding="utf-8"))
        self.assertNotIn("dependencies", pkg)
        self.assertTrue(pkg["peerDependencies"])
        self.assertEqual(set(pkg["peerDependencies"].values()), {"*"})
        for entry in pkg["pi"]["extensions"]:
            self.assertTrue((PLUGIN / entry).is_file(), entry)

    def test_license_is_the_repo_license(self) -> None:
        self.assertEqual((PLUGIN / "LICENSE").read_bytes(), (ROOT / "LICENSE").read_bytes())

    def test_extension_source_facts_that_need_a_live_pi_to_observe(self) -> None:
        # Not a guard: pilotfish.ts needs the pi host to load, so these facts are only
        # checked live (plugin-pi/docs/live-check.md). This scan only notices a deletion of the lines that carry them.
        src = (PLUGIN / "extensions" / "pilotfish.ts").read_text(encoding="utf-8")
        for needle in ["shell: false", "mode: 0o600", "mkdtemp", "finally", "before_agent_start", "buildChildArgs(", "adapted from pi's"]:
            self.assertIn(needle, src)

    def test_readme_names_the_mcp_bypass_tools(self) -> None:
        readme = (PLUGIN / "README.md").read_text(encoding="utf-8")
        for needle in ["codemode", "tool_search", "childExtensions", "pilotfish.json", "pi install", "stdin"]:
            self.assertIn(needle, readme)

    def test_policy_fits_the_cap_and_names_only_real_roles(self) -> None:
        raw = (PLUGIN / "rules" / "POLICY.md").read_bytes()
        self.assertLessEqual(len(raw), POLICY_CAP)
        text = raw.decode("utf-8")
        self.assertNotRegex(text, r"pilotfish-[a-z]")
        self.assertIsNone(HARDCODED_MODEL_ID.search(text))
        self.assertIn("pilotfish_agent", text)
        for role in ROLES:
            self.assertIn(f"`{role}`", text)
        for gone in ["invoke_subagent", "swarm", "TypeName", "Workspace: branch"]:
            self.assertNotIn(gone, text)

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
