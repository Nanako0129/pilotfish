from __future__ import annotations

import json
import os
import re
import shutil
import socket
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "plugin"
HOOK = PLUGIN / "hooks" / "emit-sessionstart.sh"
INSTALL = ROOT / "install" / "PLUGIN-INSTALL.md"
INSTALL_ZH = ROOT / "install" / "PLUGIN-INSTALL.zh-TW.md"
LEGACY_INSTALL = ROOT / "install" / "AGENT-INSTALL.md"
POLICY = (PLUGIN / "policy" / "sessionstart.txt").read_bytes()
SENTINEL = "¶".encode()
MIGRATION_URL = (
    "https://github.com/Nanako0129/pilotfish/blob/main/"
    "install/PLUGIN-INSTALL.md#migrate-from-global-v1"
)
LEGACY_DIAGNOSTIC = (
    f"pilotfish Plugin blocked: legacy global pilotfish detected. Follow "
    f"{MIGRATION_URL} to migrate, then restart Claude Code.\n"
).encode()
UNSAFE_DIAGNOSTIC = (
    f"pilotfish Plugin blocked: the effective CLAUDE.md cannot be checked "
    f"safely. Follow {MIGRATION_URL} and restart Claude Code.\n"
).encode()
MODEL_OVERRIDE_DIAGNOSTIC = (
    "pilotfish Plugin blocked: CLAUDE_CODE_SUBAGENT_MODEL is non-empty and "
    "overrides every agent model frontmatter. Unset it, then restart or "
    "relaunch Claude Code.\n"
).encode()
PREFLIGHT_NO_LEGACY = b"No legacy global pilotfish policy detected.\n"
PREFLIGHT_LEGACY = (
    b"Stop: legacy global pilotfish detected; migrate before installing.\n"
)
PREFLIGHT_UNSAFE = b"Stop: CLAUDE.md cannot be checked safely.\n"


def documented_preflight(path: Path) -> str:
    match = re.search(
        r"```bash\n(?P<body>[ ]*pilotfish_plugin_preflight\(\) \{.*?"
        r"\n[ ]*\}\n\n[ ]*pilotfish_plugin_preflight)\n[ ]*```",
        path.read_text(encoding="utf-8"),
        re.DOTALL,
    )
    if match is None:
        raise AssertionError(f"preflight block not found in {path}")
    lines = match.group("body").splitlines()
    margin = len(lines[0]) - len(lines[0].lstrip())
    body = "\n".join(
        line[margin:] if line.startswith(" " * margin) else line for line in lines
    )
    return body.rsplit("\npilotfish_plugin_preflight", 1)[0]


def documented_migration_backup(path: Path) -> str:
    blocks = re.findall(
        r"```bash\n(?P<body>.*?)\n```",
        path.read_text(encoding="utf-8"),
        re.DOTALL,
    )
    matches = [
        block
        for block in blocks
        if 'BACKUP="$CFG/pilotfish-backups/pilotfish-global-$STAMP"' in block
    ]
    if len(matches) != 1:
        raise AssertionError(f"expected one migration backup block in {path}")
    return matches[0]


CLAUDE_BACKUPS_PATTERN = re.compile(
    r"(?:\$\{?(?:CFG|CLAUDE_CONFIG_DIR|HOME)\}?(?:/\.claude)?|~/\.claude)/backups\b"
)


def unexpected_claude_backups_references(
    text: str, allowed_phrases: tuple[str, ...] = ()
) -> list[str]:
    remaining = text
    for phrase in allowed_phrases:
        if len(CLAUDE_BACKUPS_PATTERN.findall(phrase)) != 1:
            raise ValueError(
                f"allowlist phrase must cover exactly one backups reference: {phrase!r}"
            )
        if phrase not in remaining:
            raise ValueError(f"stale allowlist phrase not found: {phrase!r}")
        remaining = remaining.replace(phrase, "<ALLOWED>", 1)
    return [
        f"line {lineno}: {line}"
        for lineno, line in enumerate(remaining.splitlines(), 1)
        if CLAUDE_BACKUPS_PATTERN.search(line)
    ]


def snapshot(root: Path) -> dict[str, tuple[str, int, bytes | str | None]]:
    result = {}
    for path in root.rglob("*"):
        relative = path.relative_to(root).as_posix()
        mode = stat.S_IMODE(path.lstat().st_mode)
        if path.is_symlink():
            result[relative] = ("symlink", mode, os.readlink(path))
        elif path.is_file():
            result[relative] = ("file", mode, path.read_bytes())
        elif path.is_dir():
            result[relative] = ("directory", mode, None)
    return result


class PluginHookTests(unittest.TestCase):
    def invoke_hook(
        self, root: Path, config_root: Path, hook: Path = HOOK
    ) -> subprocess.CompletedProcess[bytes]:
        return subprocess.run(
            ["/bin/sh", str(hook)],
            cwd=root,
            env={
                "CLAUDE_PLUGIN_ROOT": str(PLUGIN),
                "HOME": str(root / "home"),
                "PATH": "/usr/bin:/bin",
                "CLAUDE_CONFIG_DIR": str(config_root),
            },
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )

    def run_preflight(
        self, function: str, root: Path, config_root: Path
    ) -> subprocess.CompletedProcess[bytes]:
        fake_bin = root / "fake-bin"
        fake_bin.mkdir(exist_ok=True)
        fake_claude = fake_bin / "claude"
        fake_claude.write_text(
            "#!/bin/sh\n"
            '[ "$#" -eq 1 ] && [ "$1" = "--version" ] || exit 98\n'
            "printf '%s\\n' '2.1.219 (Claude Code)'\n",
            encoding="utf-8",
        )
        fake_claude.chmod(0o755)
        return subprocess.run(
            ["/bin/sh", "-c", f"{function}\npilotfish_plugin_preflight\n"],
            cwd=root,
            env={
                "HOME": str(root / "home"),
                "PATH": str(fake_bin),
                "CLAUDE_CONFIG_DIR": str(config_root),
            },
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )

    def run_hook(
        self,
        root: Path,
        *,
        config_value: str | None,
        claude_md: str | None,
        config_mode: int | None = None,
        dangling_claude_md: bool = False,
        inherited_path: str = "/usr/bin:/bin",
        extra_env: dict[str, str] | None = None,
    ) -> subprocess.CompletedProcess[bytes]:
        config_root = root / "config"
        config_root.mkdir()
        if claude_md is not None and dangling_claude_md:
            raise ValueError("CLAUDE.md cannot be both regular and dangling")
        if claude_md is not None:
            (config_root / "CLAUDE.md").write_text(claude_md, encoding="utf-8")
        elif dangling_claude_md:
            (config_root / "CLAUDE.md").symlink_to("missing-CLAUDE.md")
        env = {
            "CLAUDE_PLUGIN_ROOT": str(PLUGIN),
            "HOME": str(root / "home"),
            "PATH": inherited_path,
        }
        env.update(extra_env or {})
        (root / "home" / ".claude").mkdir(parents=True)
        if not config_value:
            fallback = root / "home" / ".claude"
            if claude_md is not None:
                (fallback / "CLAUDE.md").write_text(claude_md, encoding="utf-8")
                (config_root / "CLAUDE.md").unlink()
        if config_value is not None:
            env["CLAUDE_CONFIG_DIR"] = (
                config_value.replace("{config}", str(config_root))
            )
        if config_mode is not None:
            config_root.chmod(config_mode)
        try:
            if config_mode is not None and (
                os.geteuid() == 0 or os.access(config_root, os.X_OK)
            ):
                self.skipTest(
                    "current UID or filesystem cannot make the config root "
                    "non-searchable with chmod"
                )
            before = snapshot(root)
            result = subprocess.run(
                ["/bin/sh", str(HOOK)],
                cwd=root,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=False,
            )
            self.assertEqual(snapshot(root), before)
            return result
        finally:
            config_root.chmod(0o700)

    def test_no_legacy_config_emits_exact_policy_once(self) -> None:
        cases = (
            ("unset-none", None, None, None),
            ("empty-home-fallback", "", "# unrelated user policy\n", None),
            ("explicit-plugin-only", "{config}", "# no global pilotfish\n", None),
            ("empty-model-override", "{config}", None, {"CLAUDE_CODE_SUBAGENT_MODEL": ""}),
        )
        for name, config_value, claude_md, extra_env in cases:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as temporary:
                result = self.run_hook(
                    Path(temporary),
                    config_value=config_value,
                    claude_md=claude_md,
                    extra_env=extra_env,
                )
                self.assertEqual(result.returncode, 0)
                self.assertEqual(result.stdout, POLICY)
                self.assertEqual(result.stdout.count(SENTINEL), 1)
                self.assertEqual(result.stderr, b"")

    def test_nonempty_model_override_fails_closed_without_value_or_policy(self) -> None:
        secret = "secret-model-value"
        with tempfile.TemporaryDirectory() as temporary:
            result = self.run_hook(
                Path(temporary),
                config_value="{config}",
                claude_md="<!-- pilotfish:begin -->\n",
                extra_env={"CLAUDE_CODE_SUBAGENT_MODEL": secret},
            )
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout, MODEL_OVERRIDE_DIAGNOSTIC)
        self.assertNotIn(secret.encode(), result.stdout + result.stderr)
        self.assertNotIn(SENTINEL, result.stdout)
        self.assertNotIn(POLICY, result.stdout)
        self.assertEqual(result.stderr, b"")

    def test_legacy_global_config_fails_closed_with_one_migration_diagnostic(self) -> None:
        cases = (
            ("legacy-marker-explicit", "{config}", "<!-- pilotfish:begin -->\n"),
            (
                "known-markerless-policy-home-fallback",
                None,
                "Main-session policy. Named roles (`scout`)\n",
            ),
            (
                "both-markers-explicit",
                "{config}",
                "<!-- pilotfish:begin -->\n<!-- pilotfish v1.3.10 -->\n",
            ),
        )
        for name, config_value, claude_md in cases:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as temporary:
                result = self.run_hook(
                    Path(temporary), config_value=config_value, claude_md=claude_md
                )
                self.assertEqual(result.returncode, 0)
                self.assertEqual(result.stdout, LEGACY_DIAGNOSTIC)
                self.assertEqual(result.stdout.count(MIGRATION_URL.encode()), 1)
                self.assertNotIn(SENTINEL, result.stdout)
                self.assertNotIn(POLICY, result.stdout)
                self.assertEqual(result.stderr, b"")

    def test_relative_config_root_fails_closed_without_policy(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            result = self.run_hook(
                Path(temporary), config_value="relative-config", claude_md=None
            )
        self.assertEqual(result.returncode, 0)
        self.assertIn(b"CLAUDE_CONFIG_DIR must be absolute", result.stdout)
        self.assertEqual(result.stdout.count(MIGRATION_URL.encode()), 1)
        self.assertNotIn(SENTINEL, result.stdout)
        self.assertNotIn(POLICY, result.stdout)
        self.assertEqual(result.stderr, b"")

    def test_non_searchable_config_root_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            result = self.run_hook(
                Path(temporary),
                config_value="{config}",
                claude_md=None,
                config_mode=0o600,
            )
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout, UNSAFE_DIAGNOSTIC)
        self.assertEqual(result.stdout.count(MIGRATION_URL.encode()), 1)
        self.assertNotIn(SENTINEL, result.stdout)
        self.assertNotIn(POLICY, result.stdout)
        self.assertEqual(result.stderr, b"")

    def test_dangling_claude_md_symlink_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            result = self.run_hook(
                Path(temporary),
                config_value="{config}",
                claude_md=None,
                dangling_claude_md=True,
            )
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout, UNSAFE_DIAGNOSTIC)
        self.assertEqual(result.stdout.count(MIGRATION_URL.encode()), 1)
        self.assertNotIn(SENTINEL, result.stdout)
        self.assertNotIn(POLICY, result.stdout)
        self.assertEqual(result.stderr, b"")

    def test_hook_ignores_hostile_inherited_path_for_all_output_classes(self) -> None:
        cases = (
            ("clean", "# unrelated user policy\n", False, POLICY, {}),
            ("legacy", "<!-- pilotfish:begin -->\n", False, LEGACY_DIAGNOSTIC, {}),
            ("unsafe", None, True, UNSAFE_DIAGNOSTIC, {}),
            (
                "model-override",
                None,
                False,
                MODEL_OVERRIDE_DIAGNOSTIC,
                {"CLAUDE_CODE_SUBAGENT_MODEL": "secret-model-value"},
            ),
        )
        for name, claude_md, dangling, expected, case_env in cases:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                fake_bin = root / "fake-bin"
                fake_bin.mkdir()
                marker = root / "fake-utility-ran"
                fake_script = (
                    "#!/bin/sh\n"
                    ': > "$PILOTFISH_FAKE_UTILITY_MARKER"\n'
                    "exit 99\n"
                )
                for utility in ("grep", "cat", "printf"):
                    path = fake_bin / utility
                    path.write_text(fake_script, encoding="utf-8")
                    path.chmod(0o755)

                result = self.run_hook(
                    root,
                    config_value="{config}",
                    claude_md=claude_md,
                    dangling_claude_md=dangling,
                    inherited_path=str(fake_bin),
                    extra_env={
                        "PILOTFISH_FAKE_UTILITY_MARKER": str(marker),
                        **case_env,
                    },
                )
                self.assertEqual(result.returncode, 0)
                self.assertEqual(result.stdout, expected)
                self.assertEqual(result.stderr, b"")
                self.assertNotIn(b"secret-model-value", result.stdout + result.stderr)
                self.assertFalse(marker.exists())

    def test_claude_md_symlink_target_matrix(self) -> None:
        preflights = {
            INSTALL.name: documented_preflight(INSTALL),
            INSTALL_ZH.name: documented_preflight(INSTALL_ZH),
        }
        self.assertEqual(*preflights.values())
        cases = (
            (
                "clean-regular",
                "file",
                "# unrelated user policy\n",
                POLICY,
                (0, PREFLIGHT_NO_LEGACY, b""),
            ),
            (
                "legacy-regular",
                "file",
                "<!-- pilotfish:begin -->\n",
                LEGACY_DIAGNOSTIC,
                (1, b"", PREFLIGHT_LEGACY),
            ),
            (
                "dangling",
                "dangling",
                None,
                UNSAFE_DIAGNOSTIC,
                (1, b"", PREFLIGHT_UNSAFE),
            ),
            (
                "directory",
                "directory",
                None,
                UNSAFE_DIAGNOSTIC,
                (1, b"", PREFLIGHT_UNSAFE),
            ),
            (
                "unix-socket",
                "socket",
                None,
                UNSAFE_DIAGNOSTIC,
                (1, b"", PREFLIGHT_UNSAFE),
            ),
        )
        for name, kind, content, hook_stdout, preflight_result in cases:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                config = root / "config"
                config.mkdir()
                target = root / "target"
                listener = None
                if kind == "file":
                    target.write_text(content or "", encoding="utf-8")
                elif kind == "directory":
                    target.mkdir()
                elif kind == "socket":
                    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                    listener.bind(str(target))
                (config / "CLAUDE.md").symlink_to(target)
                try:
                    hook_result = self.invoke_hook(root, config)
                    self.assertEqual(hook_result.returncode, 0)
                    self.assertEqual(hook_result.stdout, hook_stdout)
                    self.assertEqual(hook_result.stderr, b"")
                    if hook_stdout == POLICY:
                        self.assertEqual(hook_result.stdout.count(SENTINEL), 1)
                    else:
                        self.assertNotIn(SENTINEL, hook_result.stdout)
                        self.assertNotIn(POLICY, hook_result.stdout)

                    observed = []
                    for document, function in preflights.items():
                        with self.subTest(document=document):
                            result = self.run_preflight(function, root, config)
                            actual = (result.returncode, result.stdout, result.stderr)
                            self.assertEqual(actual, preflight_result)
                            observed.append(actual)
                    self.assertEqual(observed[0], observed[1])
                finally:
                    if listener is not None:
                        listener.close()

    def test_unreadable_claude_md_symlink_target_fails_closed(self) -> None:
        preflights = {
            INSTALL.name: documented_preflight(INSTALL),
            INSTALL_ZH.name: documented_preflight(INSTALL_ZH),
        }
        self.assertEqual(*preflights.values())
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config = root / "config"
            config.mkdir()
            target = root / "target"
            target.write_text("# unrelated user policy\n", encoding="utf-8")
            target.chmod(0)
            (config / "CLAUDE.md").symlink_to(target)
            try:
                if os.geteuid() == 0 or os.access(target, os.R_OK):
                    self.skipTest(
                        "current UID or filesystem cannot enforce unreadability "
                        "for a chmod-000 regular target"
                    )

                hook_result = self.invoke_hook(root, config)
                self.assertEqual(hook_result.returncode, 0)
                self.assertEqual(hook_result.stdout, UNSAFE_DIAGNOSTIC)
                self.assertEqual(hook_result.stderr, b"")
                self.assertNotIn(SENTINEL, hook_result.stdout)
                self.assertNotIn(POLICY, hook_result.stdout)

                observed = []
                for document, function in preflights.items():
                    with self.subTest(document=document):
                        result = self.run_preflight(function, root, config)
                        actual = (result.returncode, result.stdout, result.stderr)
                        self.assertEqual(actual, (1, b"", PREFLIGHT_UNSAFE))
                        observed.append(actual)
                self.assertEqual(observed[0], observed[1])
            finally:
                target.chmod(0o600)

    def test_grep_error_fails_closed_for_hook_and_documented_preflights(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config = root / "config"
            config.mkdir()
            (config / "CLAUDE.md").write_text(
                "# unrelated user policy\n", encoding="utf-8"
            )

            hook_source = HOOK.read_text(encoding="utf-8")
            hook_needle = "    grep -F -q \\\n"
            self.assertEqual(hook_source.count(hook_needle), 1)
            forced_hook = root / "forced-grep-error-hook.sh"
            forced_hook.write_text(
                hook_source.replace(
                    hook_needle, "    /bin/sh -c 'exit 2' -- \\\n", 1
                ),
                encoding="utf-8",
            )
            hook_result = self.invoke_hook(root, config, forced_hook)
            self.assertEqual(hook_result.returncode, 0)
            self.assertEqual(hook_result.stdout, UNSAFE_DIAGNOSTIC)
            self.assertEqual(hook_result.stderr, b"")
            self.assertNotIn(SENTINEL, hook_result.stdout)
            self.assertNotIn(POLICY, hook_result.stdout)

            observed = []
            preflight_needle = "PATH=/usr/bin:/bin grep -F -q \\\n"
            for document in (INSTALL, INSTALL_ZH):
                function = documented_preflight(document)
                self.assertEqual(function.count(preflight_needle), 1)
                forced_function = function.replace(
                    preflight_needle,
                    "PATH=/usr/bin:/bin /bin/sh -c 'exit 2' -- \\\n",
                    1,
                )
                result = self.run_preflight(forced_function, root, config)
                actual = (result.returncode, result.stdout, result.stderr)
                self.assertEqual(actual, (1, b"", PREFLIGHT_UNSAFE))
                observed.append(actual)
            self.assertEqual(observed[0], observed[1])

    def test_documented_preflight_exact_client_and_legacy_matrix(self) -> None:
        function = documented_preflight(INSTALL)
        self.assertEqual(function, documented_preflight(INSTALL_ZH))
        self.assertIn("PATH=/usr/bin:/bin grep -F -q", function)
        self.assertIn(
            '[ ! -e "$CFG/CLAUDE.md" ] && [ ! -L "$CFG/CLAUDE.md" ]',
            function,
        )
        self.assertNotIn('elif [ -L "$CFG/CLAUDE.md" ]', function)
        self.assertNotIn("/usr/bin/grep", function)
        self.assertNotIn("sort -V", function)

        client_cases = (
            ("below-floor", "2.1.218 (Claude Code)", 0, None, 1, b"requires Claude Code 2.1.219"),
            ("exact-floor", "2.1.219 (Claude Code)", 0, None, 0, b""),
            ("higher-minor", "2.2.0 (Claude Code)", 0, None, 0, b""),
            ("missing-minor-patch", "3", 0, None, 1, b"first-token numeric X.Y.Z"),
            ("missing-patch", "3.0", 0, None, 1, b"first-token numeric X.Y.Z"),
            ("malformed", "Claude Code 2.1.219", 0, None, 1, b"first-token numeric X.Y.Z"),
            ("command-nonzero", "ignored", 7, None, 1, b"claude --version failed"),
            ("command-unavailable", None, 0, None, 1, b"claude --version failed"),
            ("override-nonempty", "2.1.219", 0, "secret-model-value", 1, b"Unset it yourself"),
            ("override-unset", "2.1.219", 0, None, 0, b""),
            ("override-empty", "2.1.219", 0, "", 0, b""),
        )
        for name, version, command_status, override, status, diagnostic in client_cases:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                config = root / "config"
                config.mkdir()
                fake_bin = root / "fake-bin"
                fake_bin.mkdir()
                if version is not None:
                    fake_claude = fake_bin / "claude"
                    fake_claude.write_text(
                        "#!/bin/sh\n"
                        '[ "$#" -eq 1 ] && [ "$1" = "--version" ] || exit 98\n'
                        f'printf \'%s\\n\' "{version}"\n'
                        f"exit {command_status}\n",
                        encoding="utf-8",
                    )
                    fake_claude.chmod(0o755)
                env = {
                    "HOME": str(root / "home"),
                    "PATH": str(fake_bin),
                    "CLAUDE_CONFIG_DIR": str(config),
                }
                if override is not None:
                    env["CLAUDE_CODE_SUBAGENT_MODEL"] = override
                script = (
                    f"{function}\n"
                    "inherited_path=$PATH\n"
                    "inherited_override_state=${CLAUDE_CODE_SUBAGENT_MODEL+x}\n"
                    "inherited_override_value=${CLAUDE_CODE_SUBAGENT_MODEL-}\n"
                    "pilotfish_plugin_preflight\n"
                    "status=$?\n"
                    '[ "$PATH" = "$inherited_path" ] || exit 97\n'
                    '[ "${CLAUDE_CODE_SUBAGENT_MODEL+x}" = "$inherited_override_state" ] || exit 96\n'
                    '[ "${CLAUDE_CODE_SUBAGENT_MODEL-}" = "$inherited_override_value" ] || exit 95\n'
                    'exit "$status"\n'
                )
                before = snapshot(root)
                result = subprocess.run(
                    ["/bin/sh", "-c", script],
                    cwd=root,
                    env=env,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    check=False,
                )
                self.assertEqual(snapshot(root), before)
                self.assertEqual(result.returncode, status)
                self.assertEqual(
                    result.stdout,
                    b"No legacy global pilotfish policy detected.\n" if status == 0 else b"",
                )
                self.assertIn(diagnostic, result.stderr)
                self.assertNotIn(b"secret-model-value", result.stdout + result.stderr)

        cases = (
            ("missing", None, None, b"No legacy global pilotfish policy detected.\n", b"", 0),
            ("unrelated", "# unrelated\n", None, b"No legacy global pilotfish policy detected.\n", b"", 0),
            ("begin", "<!-- pilotfish:begin -->\n", None, b"", b"Stop: legacy global pilotfish detected; migrate before installing.\n", 1),
            ("end", "<!-- pilotfish:end -->\n", None, b"", b"Stop: legacy global pilotfish detected; migrate before installing.\n", 1),
            ("version", "<!-- pilotfish v1.3.10 -->\n", None, b"", b"Stop: legacy global pilotfish detected; migrate before installing.\n", 1),
            ("header", "Main-session policy. Named roles (`scout`)\n", None, b"", b"Stop: legacy global pilotfish detected; migrate before installing.\n", 1),
            ("relative", None, "relative", b"", b"Stop: CLAUDE_CONFIG_DIR must be absolute.\n", 1),
            ("dangling-symlink", None, "symlink", b"", PREFLIGHT_UNSAFE, 1),
        )
        for name, claude_md, special, stdout, stderr, status in cases:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                config = root / "config"
                config.mkdir()
                if claude_md is not None:
                    (config / "CLAUDE.md").write_text(claude_md, encoding="utf-8")
                elif special == "symlink":
                    (config / "CLAUDE.md").symlink_to("missing-CLAUDE.md")
                fake_bin = root / "fake-bin"
                fake_bin.mkdir()
                fake_claude = fake_bin / "claude"
                fake_claude.write_text(
                    "#!/bin/sh\n"
                    '[ "$#" -eq 1 ] && [ "$1" = "--version" ] || exit 98\n'
                    "printf '%s\\n' '2.1.219 (Claude Code)'\n",
                    encoding="utf-8",
                )
                fake_claude.chmod(0o755)
                fake_marker = root / "fake-grep-ran"
                fake_grep = fake_bin / "grep"
                fake_grep.write_text(
                    "#!/bin/sh\n"
                    ': > "$PILOTFISH_FAKE_UTILITY_MARKER"\n'
                    "exit 99\n",
                    encoding="utf-8",
                )
                fake_grep.chmod(0o755)
                env = {
                    "HOME": str(root / "home"),
                    "PATH": str(fake_bin),
                    "CLAUDE_CONFIG_DIR": (
                        "relative" if special == "relative" else str(config)
                    ),
                    "PILOTFISH_FAKE_UTILITY_MARKER": str(fake_marker),
                }
                script = (
                    f"{function}\n"
                    "inherited_path=$PATH\n"
                    "pilotfish_plugin_preflight\n"
                    "status=$?\n"
                    "[ \"$PATH\" = \"$inherited_path\" ] || exit 97\n"
                    "exit \"$status\"\n"
                )
                before = snapshot(root)
                result = subprocess.run(
                    ["/bin/sh", "-c", script],
                    cwd=root,
                    env=env,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    check=False,
                )
                self.assertEqual(snapshot(root), before)
                self.assertEqual(result.returncode, status)
                self.assertEqual(result.stdout, stdout)
                self.assertEqual(result.stderr, stderr)
                self.assertFalse(fake_marker.exists())

    def test_documented_migration_backup_is_verified_and_fail_closed(self) -> None:
        script = documented_migration_backup(INSTALL)
        self.assertEqual(script, documented_migration_backup(INSTALL_ZH))
        self.assertIn("cp -R -P", script)
        self.assertNotIn("cp -p", script)
        self.assertNotIn("cp -Rp", script)
        self.assertIn('CFG="${CLAUDE_CONFIG_DIR:-$HOME/.claude}"', script)

        english = INSTALL.read_text(encoding="utf-8")
        chinese = INSTALL_ZH.read_text(encoding="utf-8")
        self.assertIn("If any required backup copy", english)
        self.assertIn("stop before removing or installing anything", english)
        self.assertIn("若任何必要的 backup copy 或 verification 失敗", chinese)
        self.assertIn("移除或安裝任何內容之前停止", chinese)

        stamp = "20260823-010203"
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)

            def execute(
                name: str,
                *,
                claude: bool = True,
                settings: bool = True,
                fail_utility: str | None = None,
                collision: bool = False,
                temp_collision: bool = False,
            ) -> tuple[subprocess.CompletedProcess[bytes], Path, Path, dict[str, bytes]]:
                root = base / name
                config = root / "config"
                agents = config / "agents"
                agents.mkdir(parents=True)
                sources = {"agents/scout.md": b"agent bytes\n"}
                if claude:
                    sources["CLAUDE.md"] = b"user policy\n"
                if settings:
                    sources["settings.json"] = b'{"model":"custom"}\n'
                for relative, content in sources.items():
                    path = config / relative
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(content)

                collision_marker = config / "pilotfish-backups" / f"pilotfish-global-{stamp}"
                if collision:
                    collision_marker.mkdir(parents=True)
                    (collision_marker / "keep").write_bytes(b"existing\n")
                if temp_collision:
                    temp = config / "pilotfish-backups" / f".pilotfish-global-{stamp}.tmp"
                    temp.parent.mkdir(parents=True, exist_ok=True)
                    temp.symlink_to("missing-temporary-backup")

                fake_bin = root / "fake-bin"
                fake_bin.mkdir()
                fake_date = fake_bin / "date"
                fake_date.write_text(
                    "#!/bin/sh\n"
                    f"printf '%s\\n' '{stamp}'\n",
                    encoding="utf-8",
                )
                fake_date.chmod(0o755)
                if fail_utility is not None:
                    fake_failure = fake_bin / fail_utility
                    injected = root / "fault-injected"
                    fake_failure.write_text(
                        (
                            "#!/bin/sh\n"
                            "for last; do :; done\n"
                            "printf '%s\\n' partial > \"$last\"\n"
                            f"printf '%s\\n' injected > '{injected}'\n"
                            "exit 71\n"
                        )
                        if fail_utility == "cp"
                        else "#!/bin/sh\nexit 71\n",
                        encoding="utf-8",
                    )
                    fake_failure.chmod(0o755)

                sentinel = root / "mutation-sentinel"
                env = {
                    "CLAUDE_CONFIG_DIR": str(config),
                    "HOME": str(root / "home"),
                    "PATH": f"{fake_bin}:/usr/bin:/bin",
                    "PILOTFISH_MUTATION_SENTINEL": str(sentinel),
                }
                completed = subprocess.run(
                    [
                        "/bin/sh",
                        "-c",
                        script
                        + "\nprintf '%s\\n' mutated > \"$PILOTFISH_MUTATION_SENTINEL\"\n",
                    ],
                    cwd=root,
                    env=env,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    check=False,
                )
                return completed, config, sentinel, sources

            complete, config, sentinel, sources = execute("complete")
            self.assertEqual(complete.returncode, 0, complete.stderr)
            backup = config / "pilotfish-backups" / f"pilotfish-global-{stamp}"
            for relative, content in sources.items():
                self.assertEqual((config / relative).read_bytes(), content)
                self.assertEqual((backup / relative).read_bytes(), content)
            self.assertEqual(list((config / "pilotfish-backups").glob(".pilotfish-global-*")), [])
            self.assertFalse((config / "backups").exists())
            self.assertTrue(sentinel.exists())

            missing, config, sentinel, sources = execute("missing-settings", settings=False)
            self.assertEqual(missing.returncode, 0, missing.stderr)
            backup = config / "pilotfish-backups" / f"pilotfish-global-{stamp}"
            self.assertFalse((backup / "settings.json").exists())
            for relative, content in sources.items():
                self.assertEqual((backup / relative).read_bytes(), content)
            self.assertEqual(list((config / "pilotfish-backups").glob(".pilotfish-global-*")), [])
            self.assertTrue(sentinel.exists())

            for utility, source, without_claude in (
                ("cp", "CLAUDE.md", False),
                ("cmp", "CLAUDE.md", False),
                ("cp", "settings.json", True),
                ("cmp", "settings.json", True),
                ("diff", "agents", False),
            ):
                with self.subTest(failure=utility, source=source):
                    failed, config, sentinel, sources = execute(
                        f"fail-{utility}-{source}",
                        claude=not without_claude,
                        fail_utility=utility,
                    )
                    self.assertNotEqual(failed.returncode, 0)
                    if utility == "cp":
                        self.assertTrue((config.parent / "fault-injected").exists())
                    self.assertFalse(sentinel.exists())
                    self.assertEqual(
                        list((config / "pilotfish-backups").glob("pilotfish-global-*")), []
                    )
                    self.assertEqual(
                        list((config / "pilotfish-backups").glob(".pilotfish-global-*")), []
                    )
                    for relative, content in sources.items():
                        self.assertEqual((config / relative).read_bytes(), content)

            collided, config, sentinel, sources = execute("collision", collision=True)
            self.assertNotEqual(collided.returncode, 0)
            self.assertIn(b"backup destination already exists", collided.stderr)
            self.assertFalse(sentinel.exists())
            collision_backup = config / "pilotfish-backups" / f"pilotfish-global-{stamp}"
            self.assertEqual((collision_backup / "keep").read_bytes(), b"existing\n")
            for relative, content in sources.items():
                self.assertEqual((config / relative).read_bytes(), content)

            collided, config, sentinel, sources = execute(
                "temp-collision", temp_collision=True
            )
            self.assertNotEqual(collided.returncode, 0)
            self.assertIn(b"backup temporary path already exists", collided.stderr)
            self.assertFalse(sentinel.exists())
            self.assertEqual(
                list((config / "pilotfish-backups").glob("pilotfish-global-*")), []
            )
            for relative, content in sources.items():
                self.assertEqual((config / relative).read_bytes(), content)

    def migration_fixture(
        self, root: Path, target_name: str = "dot files/settings.json"
    ) -> tuple[Path, Path, Path]:
        """Legacy config whose settings.json is still to be created, plus a dotfiles target."""
        config = root / "real" / "config"
        (config / "agents").mkdir(parents=True)
        (config / "agents" / "scout.md").write_bytes(b"agent bytes\n")
        (config / "CLAUDE.md").write_text(
            "# user policy\n"
            "<!-- pilotfish:begin -->\nlegacy policy\n<!-- pilotfish:end -->\n",
            encoding="utf-8",
        )
        target = root / target_name
        target.parent.mkdir(parents=True)
        target.write_bytes(
            b'{"model":"opus","fallbackModel":["sonnet"],"theme":"dark"}\n'
        )
        (root / "fake-bin").mkdir()
        return config, target, config / "settings.json"

    def run_migration_backup(
        self,
        root: Path,
        config: Path,
        *,
        approved: str | None = None,
        prefix: str = "",
        shell: str = "/bin/sh",
        config_dir: str | None = None,
        timeout: float | None = None,
    ) -> subprocess.CompletedProcess[bytes]:
        env = {
            "CLAUDE_CONFIG_DIR": str(config) if config_dir is None else config_dir,
            "HOME": str(root / "home"),
            "PATH": f"{root / 'fake-bin'}:/usr/bin:/bin",
        }
        if approved is not None:
            env["PILOTFISH_APPROVED_SETTINGS_TARGET"] = approved
        return subprocess.run(
            [shell, "-c", prefix + documented_migration_backup(INSTALL)],
            cwd=root,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
            timeout=timeout,
        )

    def only_migration_backup(self, config: Path) -> Path:
        entries = list((config / "pilotfish-backups").iterdir())
        self.assertEqual(len(entries), 1, entries)
        self.assertRegex(entries[0].name, r"\Apilotfish-global-\d{8}-\d{6}\Z")
        return entries[0]

    def test_migration_backup_copies_approved_settings_symlink_target(self) -> None:
        def absolute(root: Path, target: Path, link: Path) -> None:
            link.symlink_to(target)

        def relative_chain(root: Path, target: Path, link: Path) -> None:
            (root / "hop.json").symlink_to("dot files/settings.json")
            link.symlink_to("../../hop.json")

        cases = (
            ("absolute", absolute, "dot files/settings.json", False, False),
            ("relative-two-hop", relative_chain, "dot files/settings.json", False, False),
            ("config-root-symlink", relative_chain, "dot files/settings.json", True, False),
            ("documented-quoting", absolute, "user's dot files/settings.json", False, True),
        )
        for name, make_link, target_name, link_root, quoted in cases:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                config, target, link = self.migration_fixture(root, target_name)
                make_link(root, target, link)
                config_root = config
                if link_root:
                    config_root = root / "config-link"
                    config_root.symlink_to("real/config")
                approved = os.path.realpath(target)
                before = snapshot(root)
                if quoted:
                    # Assigned in the same shell, not exported, as the runbook says.
                    literal = approved.replace("'", "'\\''")
                    result = self.run_migration_backup(
                        root,
                        config_root,
                        prefix=f"PILOTFISH_APPROVED_SETTINGS_TARGET='{literal}'\n",
                    )
                else:
                    result = self.run_migration_backup(
                        root, config_root, approved=approved
                    )
                self.assertEqual(result.returncode, 0, result.stderr)
                saved = self.only_migration_backup(config) / "settings.json"
                self.assertFalse(saved.is_symlink())
                self.assertTrue(saved.is_file())
                self.assertEqual(saved.read_bytes(), target.read_bytes())
                after = snapshot(root)
                self.assertEqual({key: after[key] for key in before}, before)

        for shell in ("/bin/sh", "/bin/bash"):
            if not Path(shell).exists():
                continue
            with self.subTest(name="double-leading-slash", shell=shell), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                config, target, link = self.migration_fixture(root)
                link.symlink_to("../../dot files/settings.json")
                approved = os.path.realpath(target)
                result = self.run_migration_backup(
                    root,
                    config,
                    approved=approved,
                    shell=shell,
                    config_dir="/" + str(config),
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                saved = self.only_migration_backup(config) / "settings.json"
                self.assertFalse(saved.is_symlink())
                self.assertTrue(saved.is_file())
                self.assertEqual(saved.read_bytes(), target.read_bytes())

    def test_migration_backup_stops_before_writing_on_unapproved_settings_link(
        self,
    ) -> None:
        regular_error = b"settings.json must resolve to a readable regular file"
        cases = (
            ("dangling", "missing.json", "target", regular_error),
            ("loop", "settings.json", "target", regular_error),
            ("directory", "../../dot files", "target", regular_error),
            ("unset", "../../dot files/settings.json", None, b"is unset"),
            ("other-path", "../../dot files/settings.json", "other", b"not approved target"),
            ("regular-file", None, "target", b"is no longer a symlink to"),
        )
        for name, raw_link, approval, diagnostic in cases:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                config, target, link = self.migration_fixture(root)
                other = root / "other.json"
                other.write_bytes(target.read_bytes())
                if raw_link is None:
                    link.write_bytes(target.read_bytes())
                else:
                    link.symlink_to(raw_link)
                approved = {
                    None: None,
                    "target": os.path.realpath(target),
                    "other": os.path.realpath(other),
                }[approval]
                before = snapshot(root)
                result = self.run_migration_backup(root, config, approved=approved)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(diagnostic, result.stderr)
                self.assertFalse((config / "pilotfish-backups").exists())
                self.assertEqual(snapshot(root), before)

    def test_migration_backup_stops_when_settings_link_is_swapped(self) -> None:
        # Same bytes at the new target: only the path check can notice the swap.
        cases = (
            ("claude-copy", "cp", "*/CLAUDE.md", True, b"changed after the first check"),
            ("settings-copy", "cp", "*/settings.json", False, b"backup verification failed"),
            (
                "settings-copy-same-bytes",
                "cp",
                "*/settings.json",
                True,
                b"changed while it was being backed up",
            ),
            ("publication", "mv", "*", True, b"changed while it was being backed up"),
            (
                "last-comparison",
                "diff",
                "*/pilotfish-global-*/agents",
                True,
                b"changed during the final verification",
            ),
        )
        for name, utility, source, same_bytes, diagnostic in cases:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                config, target, link = self.migration_fixture(root)
                link.symlink_to(target)
                other = root / "other.json"
                other.write_bytes(target.read_bytes() if same_bytes else b"{}\n")
                sources = (target, other, config / "CLAUDE.md", config / "agents/scout.md")
                contents = [path.read_bytes() for path in sources]
                marker = root / "swapped"
                # Not always in /bin: macOS has diff only in /usr/bin.
                real = shutil.which(utility, path="/usr/bin:/bin")
                self.assertIsNotNone(real, utility)
                fake = root / "fake-bin" / utility
                fake.write_text(
                    "#!/bin/sh\n"
                    f'case "$*" in {source})\n'
                    f"  /bin/rm -f '{link}' && /bin/ln -s '{other}' '{link}' && : > '{marker}' ;;\n"
                    "esac\n"
                    f'exec {real} "$@"\n',
                    encoding="utf-8",
                )
                fake.chmod(0o755)
                result = self.run_migration_backup(
                    root, config, approved=os.path.realpath(target)
                )
                self.assertTrue(marker.exists(), result.stderr)
                self.assertEqual(os.readlink(link), str(other))
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(diagnostic, result.stderr)
                self.assertEqual(list((config / "pilotfish-backups").iterdir()), [])
                self.assertEqual([path.read_bytes() for path in sources], contents)

    def test_migration_backup_folder_is_private_from_creation(self) -> None:
        # A 0644 target can rely on a private parent folder; the copy must not lose that.
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config, target, link = self.migration_fixture(root)
            target.chmod(0o644)
            target.parent.chmod(0o700)
            link.symlink_to(target)
            log = root / "staging-modes"
            fake = root / "fake-bin" / "cp"
            fake.write_text(
                "#!/bin/sh\n"
                f"/bin/ls -ld '{config}/pilotfish-backups/'.pilotfish-global-*.tmp >> '{log}'\n"
                'exec /bin/cp "$@"\n',
                encoding="utf-8",
            )
            fake.chmod(0o755)
            result = self.run_migration_backup(
                root, config, approved=os.path.realpath(target), prefix="umask 022\n"
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            staging = log.read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(staging), 3, staging)
            for line in staging:
                self.assertTrue(line.startswith("drwx------"), line)
            backup = self.only_migration_backup(config)
            self.assertEqual(stat.S_IMODE(backup.stat().st_mode), 0o700)

    def test_symlinked_settings_migrate_end_to_end(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config, target, link = self.migration_fixture(root)
            link.symlink_to("../../dot files/settings.json")
            raw_link = os.readlink(link)
            inode = target.stat().st_ino
            original = target.read_bytes()
            approved = os.path.realpath(target)
            preflight = documented_preflight(INSTALL)
            legacy = self.run_preflight(preflight, root, config)
            self.assertEqual(
                (legacy.returncode, legacy.stderr), (1, PREFLIGHT_LEGACY), legacy.stdout
            )

            result = self.run_migration_backup(root, config, approved=approved)
            self.assertEqual(result.returncode, 0, result.stderr)
            backup = self.only_migration_backup(config)

            # Uninstall steps 1 and 2.
            self.assertEqual(os.path.realpath(link), approved)
            self.assertTrue(os.access(approved, os.W_OK))
            (config / "agents" / "scout.md").unlink()
            policy = config / "CLAUDE.md"
            policy.write_text(
                re.sub(
                    r"<!-- pilotfish:begin -->.*?<!-- pilotfish:end -->\n",
                    "",
                    policy.read_text(encoding="utf-8"),
                    flags=re.DOTALL,
                ),
                encoding="utf-8",
            )
            # Uninstall step 3 with the safe write rules of Step 3.2: snapshot, edit a
            # temporary copy, then copy its bytes into the approved target.
            work = root / "work"
            work.mkdir()
            shutil.copyfile(approved, work / "snapshot.json")
            self.assertEqual((work / "snapshot.json").read_bytes(), original)
            merged = json.loads(original)
            del merged["model"], merged["fallbackModel"]
            (work / "merged.json").write_text(json.dumps(merged), encoding="utf-8")
            self.assertEqual(os.path.realpath(link), approved)
            shutil.copyfile(work / "merged.json", approved)

            clean = self.run_preflight(preflight, root, config)
            self.assertEqual(
                (clean.returncode, clean.stdout, clean.stderr),
                (0, PREFLIGHT_NO_LEGACY, b""),
            )
            self.assertTrue(link.is_symlink())
            self.assertEqual(os.readlink(link), raw_link)
            self.assertEqual(target.stat().st_ino, inode)
            self.assertEqual(json.loads(link.read_bytes()), {"theme": "dark"})
            self.assertEqual(policy.read_text(encoding="utf-8"), "# user policy\n")
            self.assertEqual((backup / "settings.json").read_bytes(), original)

    def test_migration_canonical_path_helper_matches_legacy_runbook(self) -> None:
        for helper in ("pilotfish_physical_dir", "pilotfish_canonical_path"):
            helpers = {}
            for path in (LEGACY_INSTALL, INSTALL, INSTALL_ZH):
                found = re.findall(
                    rf"^{helper}\(\) \{{\n.*?^\}}\n",
                    path.read_text(encoding="utf-8"),
                    re.DOTALL | re.MULTILINE,
                )
                self.assertEqual(len(found), 1, f"{path.name}: {helper}")
                helpers[path.name] = found[0]
            self.assertEqual(len(set(helpers.values())), 1, helper)

        # Even inside `if ! ...` (where POSIX disables `set -e`), a failed directory
        # lookup or failed `readlink` must return non-zero and print nothing instead
        # of synthesizing `/<basename>`.
        text = INSTALL.read_text(encoding="utf-8")
        phys = re.search(
            r"^pilotfish_physical_dir\(\) \{\n.*?^\}\n", text, re.DOTALL | re.MULTILINE
        )
        canon = re.search(
            r"^pilotfish_canonical_path\(\) \{\n.*?^\}\n", text, re.DOTALL | re.MULTILINE
        )
        self.assertIsNotNone(phys)
        self.assertIsNotNone(canon)
        helper_src = "set -eu\n" + phys.group(0) + "\n" + canon.group(0) + "\n"
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            missing_dir_target = root / "no-such-dir" / "settings.json"
            probe_missing = subprocess.run(
                [
                    "/bin/sh",
                    "-c",
                    helper_src
                    + f'if ! out=$(pilotfish_canonical_path "{missing_dir_target}"); then\n'
                    + '  printf "FAILED:%s\\n" "$out"\n'
                    + "else\n"
                    + '  printf "PASSED:%s\\n" "$out"\n'
                    + "fi\n",
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=False,
            )
            self.assertEqual(probe_missing.returncode, 0, probe_missing.stderr)
            self.assertEqual(probe_missing.stdout, b"FAILED:\n")

            fake_bin = root / "fake-bin"
            fake_bin.mkdir()
            fake_readlink = fake_bin / "readlink"
            fake_readlink.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
            fake_readlink.chmod(0o755)
            link = root / "settings.json"
            target = root / "real.json"
            target.write_bytes(b"{}\n")
            link.symlink_to(target)
            probe_readlink = subprocess.run(
                [
                    "/bin/sh",
                    "-c",
                    helper_src
                    + f'if ! out=$(pilotfish_canonical_path "{link}"); then\n'
                    + '  printf "FAILED:%s\\n" "$out"\n'
                    + "else\n"
                    + '  printf "PASSED:%s\\n" "$out"\n'
                    + "fi\n",
                ],
                env={"PATH": f"{fake_bin}:/usr/bin:/bin"},
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=False,
            )
            self.assertEqual(probe_readlink.returncode, 0, probe_readlink.stderr)
            self.assertEqual(probe_readlink.stdout, b"FAILED:\n")

    def test_runbooks_document_symlinked_settings_rules(self) -> None:
        # (heading, phrases) for approval, main model and rollback, per language.
        expected = {
            INSTALL: (
                (
                    "## Migrate from global v1",
                    (
                        "show the link and its target in that request",
                        "or the `settings.json` target changed",
                        "a symlinked `agents/`, or any symlink or non-regular special file inside `agents/` always stops the backup",
                        "names the offending path",
                        "without removing or modifying anything",
                        "fully physical path that `realpath` prints",
                        "dangling, loops, or does not end at a readable regular file",
                        "the target is not writable",
                        "not valid JSON. Do not print its contents",
                        "in the same single approval",
                        "outside the physical path of `$CFG`",
                        "other profiles or machines may share",
                        "secrets under `env`",
                        "PILOTFISH_APPROVED_SETTINGS_TARGET='<approved path>'",
                        "in the same shell invocation",
                        "Do not export it",
                        "Never recompute it",
                        "Never reuse a value from an earlier install",
                        "Write each `'` in the path as `'\\''`",
                        "newline or another control character",
                        "reports a different path, show that path and get a new approval",
                        "It does not prove that the user approved it",
                        "Right before Uninstall step 1, check the link, the target, "
                        "writability, and JSON again",
                        "In Uninstall step 3, edit that same approved target",
                    ),
                ),
                (
                    "## Choose the main model before installation",
                    (
                        "every settings file you edit in this section",
                        "user, project, or local",
                        "a parent folder such as `.claude` is a symlink",
                        "Resolve the canonical target before you read the file",
                        "dangling, loops, or is not a regular file",
                        "A missing file is different from a dangling link",
                        "is not itself a symlink, and its folder resolves to an existing directory",
                        "show the physical path where the file will be created",
                        "Get approval, then create the file at that path",
                        "Never print unexpected contents",
                        "outside the project or `$CFG`",
                        "get approval",
                        "AGENT-INSTALL.md#32-settingsjson--merge-key-by-key",
                        "never rename a new file over it",
                        "confirm that the link and its raw target are unchanged",
                        "not writable, changed, or is shared with another profile",
                    ),
                ),
                (
                    "## Manual rollback",
                    (
                        "never copy the backed-up `settings.json` over it",
                        "never rename a file over it",
                        "evidence for those keys, not a replacement file",
                        "If the backup has no `model` key but the current settings do, "
                        "show the current value and ask whether to remove it or keep it",
                        "The backup does not record which file it came from",
                        "confirm that the link still points to the file used in the migration",
                        "If it does not, or the user is not sure, stop",
                        "the current and the restored value of each key",
                        "`model`, `fallbackModel`, `availableModels`",
                        "add missing entries and never replace the list",
                        "(#choose-the-main-model-before-installation)",
                    ),
                ),
            ),
            INSTALL_ZH: (
                (
                    "## 從 global v1 遷移",
                    (
                        "顯示該 link 與其 target",
                        "或 `settings.json` 的 target 已變更",
                        "`agents/` 是 symlink，或 `agents/` 內有任何 symlink 或非 regular file 的特殊檔案",
                        "一律會讓 backup 停止並顯示違規路徑",
                        "在未移除或修改任何內容前保留既有設定不變",
                        "`realpath` 輸出的完整實體路徑",
                        "dangling、形成 loop，或最終不是可讀取的 regular file",
                        "target 不可寫入",
                        "不是有效的 JSON。不要輸出其內容",
                        "同一次批准中",
                        "位於 `$CFG` 的實體路徑之外",
                        "其他 profile 或機器可能共用",
                        "`env` 中的 secrets",
                        "PILOTFISH_APPROVED_SETTINGS_TARGET='<已批准的路徑>'",
                        "同一次 shell invocation",
                        "不要 export",
                        "絕對不要重新計算",
                        "絕對不要沿用先前安裝的值",
                        "路徑中的每個 `'` 都要寫成 `'\\''`",
                        "newline 或其他 control character",
                        "回報不同的路徑，請顯示該路徑並重新取得批准",
                        "不能證明使用者已批准",
                        "就在 Uninstall 步驟 1 之前，請再次檢查 link、target、可寫入性與 JSON",
                        "在 Uninstall 步驟 3 中，請修改同一個已批准的 target",
                    ),
                ),
                (
                    "## 安裝前選擇主模型",
                    (
                        "本節中修改的每個 settings file",
                        "user、project 或 local",
                        "`.claude` 等上層資料夾是 symlink",
                        "讀取檔案前，先解析 canonical target",
                        "dangling、形成 loop，或不是 regular file",
                        "檔案不存在與 dangling link 不同",
                        "本身不是 symlink，且其資料夾解析到既有的目錄",
                        "顯示將建立該檔案的實體路徑",
                        "取得批准後，在該路徑建立檔案",
                        "絕對不要輸出非預期的內容",
                        "位於 project 或 `$CFG` 之外",
                        "取得批准",
                        "AGENT-INSTALL.md#32-settingsjson--merge-key-by-key",
                        "絕對不要用新檔案 rename 覆蓋它",
                        "確認 link 與其 raw target 都沒有改變",
                        "不可寫入、已變更，或與其他 profile 共用",
                    ),
                ),
                (
                    "## 手動 rollback",
                    (
                        "絕對不要把 backup 中的 `settings.json` 複製覆蓋它",
                        "絕對不要用 rename 覆蓋它",
                        "是這些 key 的證據，不是替換用的檔案",
                        "若 backup 沒有 `model` key，但目前的 settings 有，"
                        "請顯示目前的值，並詢問要移除或保留",
                        "Backup 不會記錄它來自哪個檔案",
                        "確認 link 仍指向遷移時使用的檔案",
                        "若不是，或使用者不確定，請停止",
                        "每個 key 目前的值與還原後的值",
                        "`model`、`fallbackModel`、`availableModels`",
                        "只加入缺少的 entries，絕對不要取代整個 list",
                        "(#安裝前選擇主模型)",
                    ),
                ),
            ),
        }
        for path, sections in expected.items():
            document = path.read_text(encoding="utf-8")
            for heading, phrases in sections:
                self.assertEqual(document.count(f"\n{heading}\n"), 1)
                section = document.split(f"\n{heading}\n", 1)[1].split("\n## ", 1)[0]
                section = " ".join(section.split())
                for phrase in phrases:
                    with self.subTest(runbook=path.name, heading=heading, phrase=phrase):
                        self.assertIn(phrase, section)

    def test_migration_backup_stops_before_writing_on_unsafe_agents_entries(
        self,
    ) -> None:
        symlink_cases = (
            (
                "symlinked-agents-dir",
                lambda root, config, target: (
                    shutil.rmtree(config / "agents"),
                    (root / "outside-agents").mkdir(),
                    (root / "outside-agents" / "scout.md").write_bytes(b"outside\n"),
                    (config / "agents").symlink_to(root / "outside-agents"),
                ),
                b"agents must be a directory",
                b"agents must be a directory",
            ),
            (
                "relative-file-symlink",
                lambda root, config, target: (config / "agents" / "rel.md").symlink_to(
                    "scout.md"
                ),
                b"agents contains a symlink:",
                b"rel.md",
            ),
            (
                "absolute-file-symlink",
                lambda root, config, target: (config / "agents" / "abs.md").symlink_to(
                    target
                ),
                b"agents contains a symlink:",
                b"abs.md",
            ),
            (
                "dangling-symlink",
                lambda root, config, target: (
                    config / "agents" / "dangling.md"
                ).symlink_to("missing.md"),
                b"agents contains a symlink:",
                b"dangling.md",
            ),
            (
                "self-loop-symlink",
                lambda root, config, target: (config / "agents" / "loop.md").symlink_to(
                    "loop.md"
                ),
                b"agents contains a symlink:",
                b"loop.md",
            ),
            (
                "folder-symlink",
                lambda root, config, target: (
                    config / "agents" / "linked-dir"
                ).symlink_to(root / "dot files"),
                b"agents contains a symlink:",
                b"linked-dir",
            ),
            (
                "nested-symlink",
                lambda root, config, target: (
                    (config / "agents" / "sub").mkdir(),
                    (config / "agents" / "sub" / "nested.md").symlink_to("../scout.md"),
                ),
                b"agents contains a symlink:",
                b"sub/nested.md",
            ),
            (
                "hidden-dotfile-symlink",
                lambda root, config, target: (
                    config / "agents" / ".hidden.md"
                ).symlink_to("scout.md"),
                b"agents contains a symlink:",
                b".hidden.md",
            ),
        )
        for name, mutate, header, detail in symlink_cases:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                config, target, link = self.migration_fixture(root)
                link.write_bytes(target.read_bytes())
                mutate(root, config, target)
                before = snapshot(root)
                result = self.run_migration_backup(root, config)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(header, result.stderr)
                self.assertIn(detail, result.stderr)
                self.assertFalse((config / "pilotfish-backups").exists())
                self.assertEqual(snapshot(root), before)

        with self.subTest(name="control-bytes-and-utf8-symlink"), tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config, target, link = self.migration_fixture(root)
            link.write_bytes(target.read_bytes())
            tricky_name = "my 'agent' \u4e2d\u6587 \x1b[31mred\r.md"
            (config / "agents" / tricky_name).symlink_to("scout.md")
            before = snapshot(root)
            result = self.run_migration_backup(root, config)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(b"agents contains a symlink:", result.stderr)
            self.assertIn(b"my 'agent' ", result.stderr)
            self.assertIn("\u4e2d\u6587".encode("utf-8"), result.stderr)
            self.assertIn(b"?[31mred?.md", result.stderr)
            self.assertNotIn(b"\x1b", result.stderr)
            self.assertNotIn(b"\r", result.stderr)
            self.assertFalse((config / "pilotfish-backups").exists())
            self.assertEqual(snapshot(root), before)

        with self.subTest(name="fifo-inside-agents"), tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config, target, link = self.migration_fixture(root)
            link.write_bytes(target.read_bytes())
            fifo = config / "agents" / "pipe.md"
            os.mkfifo(fifo)
            before = snapshot(root)
            result = self.run_migration_backup(root, config, timeout=15)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(b"agents contains a non-regular entry:", result.stderr)
            self.assertIn(b"pipe.md", result.stderr)
            self.assertFalse((config / "pilotfish-backups").exists())
            self.assertTrue(stat.S_ISFIFO(fifo.lstat().st_mode))
            self.assertEqual(snapshot(root), before)

        if os.geteuid() != 0:
            with self.subTest(name="unreadable-subdir"), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                config, target, link = self.migration_fixture(root)
                link.write_bytes(target.read_bytes())
                locked = config / "agents" / "locked"
                locked.mkdir()
                (locked / "secret.md").write_bytes(b"secret\n")
                locked_mode = stat.S_IMODE(locked.lstat().st_mode)
                before = snapshot(root)
                locked.chmod(0o000)
                try:
                    result = self.run_migration_backup(root, config)
                finally:
                    locked.chmod(locked_mode)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(b"could not scan agents for symlinks", result.stderr)
                self.assertFalse((config / "pilotfish-backups").exists())
                self.assertEqual(snapshot(root), before)

        for shell in ("/bin/sh", "/bin/bash"):
            if not Path(shell).exists():
                continue
            with self.subTest(name="find-failure", shell=shell), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                config, target, link = self.migration_fixture(root)
                link.write_bytes(target.read_bytes())
                fake_find = root / "fake-bin" / "find"
                fake_find.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
                fake_find.chmod(0o755)
                before = snapshot(root)
                result = self.run_migration_backup(root, config, shell=shell)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(b"could not scan agents for symlinks", result.stderr)
                self.assertFalse((config / "pilotfish-backups").exists())
                self.assertEqual(snapshot(root), before)

    def test_migration_backup_stops_when_agents_symlink_is_injected_mid_run(
        self,
    ) -> None:
        real_cp = shutil.which("cp", path="/usr/bin:/bin")
        real_mv = shutil.which("mv", path="/usr/bin:/bin")
        real_diff = shutil.which("diff", path="/usr/bin:/bin")
        self.assertIsNotNone(real_cp)
        self.assertIsNotNone(real_mv)
        self.assertIsNotNone(real_diff)

        with self.subTest(name="injected-during-claude-copy"), tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config, target, link = self.migration_fixture(root)
            link.write_bytes(target.read_bytes())
            marker = root / "injected"
            fake_cp = root / "fake-bin" / "cp"
            fake_cp.write_text(
                "#!/bin/sh\n"
                'case "$*" in */CLAUDE.md)\n'
                f"  /bin/ln -s '{target}' '{config}/agents/injected.md' && : > '{marker}' ;;\n"
                "esac\n"
                f'exec {real_cp} "$@"\n',
                encoding="utf-8",
            )
            fake_cp.chmod(0o755)
            result = self.run_migration_backup(root, config)
            self.assertTrue(marker.exists(), result.stderr)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(b"agents contains a symlink:", result.stderr)
            self.assertIn(b"agents backup pre-copy verification failed", result.stderr)
            self.assertEqual(list((config / "pilotfish-backups").iterdir()), [])

        with self.subTest(name="injected-during-agents-cp-and-source-restored"), tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config, target, link = self.migration_fixture(root)
            link.write_bytes(target.read_bytes())
            marker = root / "injected"
            diff_log = root / "diff-calls"
            fake_cp = root / "fake-bin" / "cp"
            fake_cp.write_text(
                "#!/bin/sh\n"
                'case "$*" in */agents)\n'
                f"  /bin/ln -s '{target}' '{config}/agents/injected.md'\n"
                f'  {real_cp} "$@"\n'
                "  rc=$?\n"
                f"  /bin/rm -f '{config}/agents/injected.md'\n"
                f"  : > '{marker}'\n"
                "  exit $rc ;;\n"
                "esac\n"
                f'exec {real_cp} "$@"\n',
                encoding="utf-8",
            )
            fake_cp.chmod(0o755)
            fake_diff = root / "fake-bin" / "diff"
            fake_diff.write_text(
                "#!/bin/sh\n"
                f'printf "%s\\n" "$*" >> "{diff_log}"\n'
                f'exec {real_diff} "$@"\n',
                encoding="utf-8",
            )
            fake_diff.chmod(0o755)
            result = self.run_migration_backup(root, config)
            self.assertTrue(marker.exists(), result.stderr)
            self.assertFalse((config / "agents" / "injected.md").exists())
            self.assertFalse((config / "agents" / "injected.md").is_symlink())
            self.assertFalse(diff_log.exists(), "diff must not run on a symlinked backup")
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(b"agents backup contains a symlink:", result.stderr)
            self.assertIn(b"agents backup verification failed", result.stderr)
            self.assertEqual(list((config / "pilotfish-backups").iterdir()), [])

        with self.subTest(name="injected-during-mv"), tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config, target, link = self.migration_fixture(root)
            link.write_bytes(target.read_bytes())
            marker = root / "injected"
            diff_log = root / "diff-calls"
            fake_mv = root / "fake-bin" / "mv"
            fake_mv.write_text(
                "#!/bin/sh\n"
                f"/bin/ln -s '{target}' '{config}/agents/injected.md' && : > '{marker}'\n"
                f'exec {real_mv} "$@"\n',
                encoding="utf-8",
            )
            fake_mv.chmod(0o755)
            fake_diff = root / "fake-bin" / "diff"
            fake_diff.write_text(
                "#!/bin/sh\n"
                f'printf "%s\\n" "$*" >> "{diff_log}"\n'
                f'exec {real_diff} "$@"\n',
                encoding="utf-8",
            )
            fake_diff.chmod(0o755)
            result = self.run_migration_backup(root, config)
            self.assertTrue(marker.exists(), result.stderr)
            self.assertEqual(len(diff_log.read_text(encoding="utf-8").splitlines()), 1)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(b"agents contains a symlink:", result.stderr)
            self.assertIn(b"published agents backup verification failed", result.stderr)
            self.assertEqual(list((config / "pilotfish-backups").iterdir()), [])

        with self.subTest(name="injected-during-published-diff"), tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config, target, link = self.migration_fixture(root)
            link.write_bytes(target.read_bytes())
            marker = root / "injected"
            fake_diff = root / "fake-bin" / "diff"
            fake_diff.write_text(
                "#!/bin/sh\n"
                f'{real_diff} "$@"\n'
                "rc=$?\n"
                'case "$*" in */pilotfish-global-*/agents)\n'
                f"  /bin/ln -s '{target}' '{config}/agents/injected.md' && : > '{marker}' ;;\n"
                "esac\n"
                "exit $rc\n",
                encoding="utf-8",
            )
            fake_diff.chmod(0o755)
            result = self.run_migration_backup(root, config)
            self.assertTrue(marker.exists(), result.stderr)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(b"agents contains a symlink:", result.stderr)
            self.assertIn(b"published agents backup verification failed", result.stderr)
            self.assertEqual(list((config / "pilotfish-backups").iterdir()), [])

    def test_migration_backup_succeeds_for_regular_agents_tree_with_symlinked_config_and_settings(
        self,
    ) -> None:
        for shell in ("/bin/sh", "/bin/bash"):
            if not Path(shell).exists():
                continue
            with self.subTest(shell=shell), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                config, target, link = self.migration_fixture(root)
                nested = config / "agents" / "nested"
                nested.mkdir()
                (nested / "helper.md").write_bytes(b"nested agent bytes\n")
                link.symlink_to("../../dot files/settings.json")
                config_link = root / "config-link"
                config_link.symlink_to("real/config")
                approved = os.path.realpath(target)
                before = snapshot(root)
                result = self.run_migration_backup(
                    root, config_link, approved=approved, shell=shell
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                backup = self.only_migration_backup(config)
                self.assertFalse((backup / "agents").is_symlink())
                self.assertEqual(
                    (backup / "agents" / "scout.md").read_bytes(), b"agent bytes\n"
                )
                self.assertEqual(
                    (backup / "agents" / "nested" / "helper.md").read_bytes(),
                    b"nested agent bytes\n",
                )
                self.assertFalse((backup / "settings.json").is_symlink())
                self.assertEqual(
                    (backup / "settings.json").read_bytes(), target.read_bytes()
                )
                after = snapshot(root)
                self.assertEqual({key: after[key] for key in before}, before)

    def test_runbooks_keep_backups_out_of_claude_code_backups_folder(self) -> None:
        activation = (ROOT / "install" / "ACTIVATION-INSTALL.md").read_text(encoding="utf-8")
        self.assertIn("`$CFG/pilotfish-backups/pilotfish-activation/history/`", activation)
        # `$CFG/backups` may appear only where a runbook names it as the old location.
        old_global = "`$CFG/backups/pilotfish-global-<stamp>/`"
        for name, heading in (
            ("PLUGIN-INSTALL.md", "## Manual rollback"),
            ("PLUGIN-INSTALL.zh-TW.md", "## 手動 rollback"),
        ):
            plugin = (ROOT / "install" / name).read_text(encoding="utf-8")
            rollback = plugin[plugin.index(heading) :].split("\n## ", 1)[0]
            self.assertIn("`$CFG/pilotfish-backups/pilotfish-global-<stamp>/`", rollback, name)
            self.assertIn(old_global, rollback, name)
        allowed = {
            "PLUGIN-INSTALL.md": (old_global,),
            "PLUGIN-INSTALL.zh-TW.md": (old_global,),
            "ACTIVATION-INSTALL.md": (
                "write history backups to `$CFG/backups/`: Claude Code manages that",
                "`$CFG/backups/pilotfish-activation/history/`, if they still exist.",
            ),
            "AGENT-INSTALL.md": (
                "Backups go to `$CFG/pilotfish-backups/`, never to `$CFG/backups/`.",
                "Claude Code manages `$CFG/backups/` itself",
                "Installs made before this change wrote their backups to `$CFG/backups/`;",
                'LEGACY_BACKUPS="$CFG/backups"   # written by older installs',
                "# Backups left in $CFG/backups/ by older installs",
                "differs from its original in `$CFG/backups/`",
                "For an install made before backups moved there, also look in `$CFG/backups/`.",
                '"$CFG/backups"/settings.json.pilotfish-*; do',
            ),
        }
        install_docs = sorted((ROOT / "install").glob("*.md"))
        self.assertTrue(install_docs)
        self.assertLessEqual(set(allowed), {path.name for path in install_docs})
        for path in install_docs:
            with self.subTest(runbook=path.name):
                text = path.read_text(encoding="utf-8")
                self.assertEqual(
                    unexpected_claude_backups_references(
                        text, allowed.get(path.name, ())
                    ),
                    [],
                    f"{path.name}: unexpected Claude Code backups reference",
                )

        # Self-tests for unexpected_claude_backups_references (#126).
        agent_text = LEGACY_INSTALL.read_text(encoding="utf-8")
        uninstall_phrase = (
            "For an install made before backups moved there, also look in `$CFG/backups/`."
        )
        with self.subTest(guard_case="issue-126-same-paragraph-uninstall-step-3"):
            mutated = agent_text.replace(
                uninstall_phrase,
                uninstall_phrase
                + " Save a copy of `settings.json` to `$CFG/backups/`.",
                1,
            )
            offenders = unexpected_claude_backups_references(
                mutated, allowed["AGENT-INSTALL.md"]
            )
            self.assertEqual(len(offenders), 1, offenders)
            self.assertIn("Save a copy of `settings.json` to `$CFG/backups/`.", offenders[0])

        with self.subTest(guard_case="standalone-line"):
            offenders = unexpected_claude_backups_references(
                "Write backups to `$CFG/backups/`.\n", ()
            )
            self.assertEqual(len(offenders), 1, offenders)

        with self.subTest(guard_case="duplicated-allowed-phrase-same-line"):
            line = f"{old_global} and again {old_global}\n"
            offenders = unexpected_claude_backups_references(line, (old_global,))
            self.assertEqual(len(offenders), 1, offenders)

        for spelling in (
            "${CFG}/backups",
            "$CLAUDE_CONFIG_DIR/backups",
            "${CLAUDE_CONFIG_DIR}/backups",
            "~/.claude/backups",
            "$HOME/.claude/backups",
            "${HOME}/.claude/backups",
        ):
            with self.subTest(guard_case="alternative-spelling", spelling=spelling):
                offenders = unexpected_claude_backups_references(
                    f"Store files in {spelling}/old.\n", ()
                )
                self.assertEqual(len(offenders), 1, offenders)

        with self.subTest(guard_case="stale-allowlist-phrase"):
            with self.assertRaises(ValueError):
                unexpected_claude_backups_references(
                    "Backups go to `$CFG/pilotfish-backups/`.\n",
                    (old_global,),
                )

if __name__ == "__main__":
    unittest.main()
