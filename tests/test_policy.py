from __future__ import annotations

from copy import deepcopy
from decimal import Decimal
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
ROLES = (
    "scout",
    "Explore",
    "plan-verifier",
    "security-reviewer",
    "mech-executor",
    "executor",
    "verifier",
    "security-executor",
)
# Appended to template line 38 after the last behavioural gate. The gated
# policies stay byte-identical to the live template everywhere else.
EFFORT_CLAUSE = (
    b" Explicit instruction: pass Agent `effort` on each named-role delegation,"
    b" chosen by task difficulty, ambiguity, error cost; role `effort` = default;"
    b" floor: `verifier`/`plan-verifier` `medium`, `security-reviewer` `high`."
)
EFFORT_LINE = 38
# Plan-review scope, changed after the last behavioural gate. Checked by one run
# per cell in benchmarks/plan-review-scope, not by a full Gate:
# pre-approval `plan-verifier` is mandatory only for the Plan-review subset, and
# every Plan opens by restating intent. Each entry is (gated text, live text).
POST_GATE_REPLACEMENTS = {
    14: (
        b"release; material cross-component acceptance. File count,",
        b"release; material cross-component acceptance. Plan-review subset: explicit"
        b" request; destructive/irreversible/external mutation;"
        b" data/schema/serialization/migration; release. File count,",
    ),
    17: (
        b"Risk-triggered units use fresh `plan-verifier`; main owns revisions/synthesis.",
        b"Plan opens restating intent (outcome, non-goals) in main's words. Plan-review"
        b" units use fresh `plan-verifier`; main owns revisions/synthesis.",
    ),
    37: (
        b"pre-approval `plan-verifier` and post-implementation `verifier` are mandatory"
        b" Agent calls, with no extra opt-in.",
        b"post-implementation `verifier` is a mandatory Agent call; Plan-review units"
        b" also require pre-approval `plan-verifier`, with no extra opt-in.",
    ),
}
# Readiness wording limited to Plan-review units (lines 36, 37, 40), applied on
# top of the entries above. No benchmark cell distinguishes it from the earlier wording.
READINESS_REPLACEMENTS = {
    36: (b"and first readiness review, finish", b"and any readiness review, finish"),
    37: (b"After readiness, present Plan", b"After any required readiness, present Plan"),
    40: (
        b"- Review program envelope before slices, then next executable slice only."
        b" Both must be READY before approval; unrelated downstream slices do not"
        b" block. Shared blockers",
        b"- Plan-review units: review program envelope before slices, then next"
        b" executable slice only; both must be READY before approval. All units:"
        b" unrelated downstream slices do not block approval; shared blockers",
    ),
}
# Optional pdd-kit composition (inserted after line 13) and anti-whack-a-mole
# convergence clauses (appended to gated lines 17, 44 and 49). None of these
# clauses have run a paid behavioral Gate yet.
PDD_INSERTED_INDEX = 13  # 0-based index where the new line 14 is inserted
PDD_INSERTED_LINE = (
    b"- Listed `pdd-kit` (`pdd-kit-manual`/`pdd-plan`/`pdd-prove`) + formal-verification"
    b" request or critical state-machine/protocol/invariant/serialization core \xe2\x86\x92"
    b" compose; never search/install if absent. First `explore_then_plan` turn stays"
    b" read-only until user authorizes PDD spec authoring; authorized `pdd-plan`"
    b" spec/stub/SPOT/plan writes are planning work (`plan only` writes docs only),"
    b" production bodies/proofs await approval. Cross-family PDD adversaries exempt"
    b" named-role routing strictly for spec/proof attack, keeping leaf/approval gates"
    b" and running in a disposable worktree/copy of current candidate (discarded"
    b" unmerged; pause if unavailable)."
    b" Full `pdd-prove` (checker + mutation + both adversaries + `trust` receipt) covers"
    b" proven scope; `verifier` audits trusted assumptions, integration, out-of-spec"
    b" paths\xe2\x80\x94raw prover exit 0 never substitutes. Spec defects return to Plan;"
    b" never weaken approved specs."
)
PDD_CONVERGENCE_REPLACEMENTS = {
    17: (
        b"Plan-review units use fresh `plan-verifier`; main owns revisions/synthesis.",
        b"Plan-review units use fresh `plan-verifier`; main owns revisions/synthesis."
        b" Stateful/protocol/script/migration Plans also state invariants/frame (what"
        b" stays unchanged), failure/interruption recovery, single source of truth"
        b" (no duplicated rules), explicit trusted assumptions/out-of-scope.",
    ),
    18: (
        b"No source edit or implementation brief before required approval; read-only",
        b"No source edit or implementation brief before required approval (except"
        b" authorized `pdd-plan` planning writes; never production bodies/proofs);"
        b" read-only",
    ),
    44: (
        b"unless P0/P1, security-relevant, or introduced P2 regression.",
        b"unless P0/P1, security-relevant, or introduced P2 regression."
        b" Fixed blockers add regression tests covering valid + refuted paths.",
    ),
    49: (
        b"continue unrelated approved slices only when risk is not cross-cutting.",
        b"continue unrelated approved slices only when risk is not cross-cutting."
        b" Majority self-inflicted findings or repeated churn on duplicated rules/file"
        b" pairs stops point-fixing: run one whole-surface structural reconciliation"
        b" pass plus regression test before next push/reverify; spec defects return"
        b" to Plan rather than weakening specs.",
    ),
}


def normalize_version_marker(payload: bytes) -> bytes:
    return re.sub(
        rb"<!-- pilotfish v\d+\.\d+\.\d+ -->", b"<!-- pilotfish vX.Y.Z -->", payload
    )


def policy_rule_lines(text: str) -> list[str]:
    """Rule units of the orchestration template, as the density budget counts them."""
    return [
        line
        for line in text.split("\n")
        if line.startswith(("- ", "| ")) and len(line) > 40
    ]


class PolicyContractTests(unittest.TestCase):
    def assert_only_declared_lines_changed(self, gated: bytes, live: bytes) -> None:
        gated_lines = normalize_version_marker(gated).split(b"\n")
        live_lines = normalize_version_marker(live).split(b"\n")
        expected_lines: list[bytes] = []
        for number, old in enumerate(gated_lines, 1):
            for table in (
                POST_GATE_REPLACEMENTS,
                READINESS_REPLACEMENTS,
                PDD_CONVERGENCE_REPLACEMENTS,
            ):
                if number in table:
                    before, after = table[number]
                    self.assertEqual(old.count(before), 1, f"line {number} gated text")
                    old = old.replace(before, after)
            if number == EFFORT_LINE:
                old = old + EFFORT_CLAUSE
            expected_lines.append(old)
        expected_lines.insert(PDD_INSERTED_INDEX, PDD_INSERTED_LINE)
        self.assertEqual(len(expected_lines), len(live_lines))
        for number, (expected, actual) in enumerate(zip(expected_lines, live_lines), 1):
            self.assertEqual(expected, actual, f"line {number} drifted from the gated policy")

    def test_spontaneous_dispatch_classifier_separates_child_tools(self) -> None:
        events = [
            {
                "type": "system",
                "subtype": "init",
                "model": "claude-opus-5",
                "claude_code_version": "2.1.220",
            },
            {
                "type": "assistant",
                "parent_tool_use_id": None,
                "message": {
                    "content": [
                        {
                            "type": "tool_use",
                            "name": "Agent",
                            "id": "toolu_agent",
                            "input": {
                                "subagent_type": "mech-executor",
                                "run_in_background": False,
                            },
                        }
                    ]
                },
            },
            {
                "type": "assistant",
                "parent_tool_use_id": "toolu_agent",
                "message": {
                    "content": [
                        {
                            "type": "tool_use",
                            "name": "Bash",
                            "input": {"command": "npm test"},
                        },
                        {
                            "type": "tool_use",
                            "name": "Write",
                            "input": {"file_path": "src/out.js"},
                        },
                    ]
                },
            },
            {
                "type": "user",
                "parent_tool_use_id": None,
                "tool_use_result": {"status": "completed"},
                "message": {
                    "content": [
                        {
                            "type": "tool_result",
                            "tool_use_id": "toolu_agent",
                            "content": [{"type": "text", "text": "done"}],
                        }
                    ]
                },
            },
            {
                "type": "result",
                "total_cost_usd": 0.25,
                "modelUsage": {"claude-opus-5": {"costUSD": 0.25}},
            },
        ]
        uncollected_events = [
            {
                "type": "assistant",
                "parent_tool_use_id": None,
                "message": {
                    "content": [
                        {
                            "type": "tool_use",
                            "name": "Agent",
                            "id": "toolu_uncollected",
                            "input": {
                                "subagent_type": "mech-executor",
                                "run_in_background": True,
                            },
                        },
                        {"type": "text", "text": "Async agent launched"},
                    ]
                },
            },
            {
                "type": "user",
                "parent_tool_use_id": None,
                "tool_use_result": {"status": "async_launched", "isAsync": True},
                "message": {
                    "content": [
                        {
                            "type": "tool_result",
                            "tool_use_id": "toolu_uncollected",
                        }
                    ]
                },
            },
        ]
        with tempfile.TemporaryDirectory() as directory:
            stream = Path(directory) / "stream.jsonl"
            stream.write_text(
                "".join(json.dumps(event) + "\n" for event in events),
                encoding="utf-8",
            )
            uncollected_stream = Path(directory) / "uncollected.jsonl"
            uncollected_stream.write_text(
                "".join(json.dumps(event) + "\n" for event in uncollected_events),
                encoding="utf-8",
            )
            output = subprocess.run(
                [
                    sys.executable,
                    str(
                        ROOT
                        / "benchmarks"
                        / "spontaneous-dispatch"
                        / "classify_stream.py"
                    ),
                    str(stream),
                    str(uncollected_stream),
                ],
                check=True,
                capture_output=True,
                text=True,
            )

        trace, uncollected = json.loads(output.stdout)
        self.assertEqual(trace["top_level_tools"], ["Agent"])
        self.assertEqual(trace["worker_tools"], ["Bash", "Write"])
        self.assertEqual(
            trace["agent_calls"],
            [
                {
                    "subagent_type": "mech-executor",
                    "run_in_background": False,
                    "invocation_model_present": False,
                }
            ],
        )
        self.assertTrue(trace["subagent_result_collected"])
        self.assertEqual(trace["observed_main_model"], "claude-opus-5")
        self.assertEqual(trace["client_reported_cost_usd"], 0.25)
        self.assertTrue(uncollected["async_launch_observed"])
        self.assertFalse(uncollected["subagent_result_collected"])

    def test_baton_dispatch_matrix_prompts_are_neutral_and_recorded(self) -> None:
        benchmark = ROOT / "benchmarks" / "baton-dispatch-effect"
        results = json.loads(
            (benchmark / "results.json").read_text(encoding="utf-8"),
            parse_float=Decimal,
        )
        self.assertEqual(results["schema_version"], 3)
        cue_pattern = re.compile(
            r"baton|agent|subagent|worker|\brole\b|policy|skill|delegat|"
            r"orchestrat|parallel|independent|fan-out",
            re.IGNORECASE,
        )
        prompt_contracts = (
            (
                benchmark / "prompts" / "task.txt",
                results["small_availability_observation"],
            ),
            (
                benchmark / "prompts" / "large-audit.txt",
                results["large_policy_activation_gate"],
            ),
        )
        for path, contract in prompt_contracts:
            prompt = path.read_bytes()
            self.assertIsNone(cue_pattern.search(prompt.decode("utf-8")))
            self.assertEqual(
                hashlib.sha256(prompt).hexdigest(),
                contract["prompt_file_sha256"],
            )
            self.assertEqual(
                hashlib.sha256(prompt.rstrip(b"\n")).hexdigest(),
                contract["prompt_runtime_input_sha256"],
            )

        runtime = results["shared_runtime"]
        self.assertEqual(
            results["client"]["versions_observed"], ["2.1.217", "2.1.218"]
        )
        self.assertEqual(runtime["requested_model"], "opus")
        self.assertEqual(runtime["observed_main_model"], "claude-opus-4-8")
        self.assertEqual(runtime["setting_sources"], "project,local")
        large = results["large_policy_activation_gate"]
        self.assertIn("user prompt only", large["claim_boundary"])
        self.assertIn("fully cue-free", large["claim_boundary"])
        self.assertEqual(
            large["policy_sha256"],
            "17d272b6ddd6d95a749a802f5e29dfd4625c884f8a84bf817ffc20bfca6b39bf",
        )
        self.assertEqual(large["fixture"]["domain_file_count"], 45)
        self.assertEqual(large["fixture"]["domain_total_lines"], 3032)
        baseline_ref = "refs/heads/benchmark/v1.3.1-baton-large-fixture"
        baseline_commit = "34ebabe2a26dd53de1a019607992f1ac10af245f"
        baseline_tree = "3773149bae5c514abe6d141d6fc5216e86d02574"
        self.assertEqual(large["fixture"]["baseline_ref"], baseline_ref)
        self.assertEqual(large["fixture"]["baseline_commit"], baseline_commit)
        self.assertEqual(large["fixture"]["baseline_tree"], baseline_tree)
        self.assertEqual(
            large["fixture"]["baseline_url"],
            f"https://github.com/Nanako0129/pilotfish/tree/{baseline_commit}",
        )
        replay = results["release_payload_replay"]
        self.assertEqual(replay["fixture_baseline_ref"], baseline_ref)
        self.assertEqual(replay["fixture_baseline_commit"], baseline_commit)
        self.assertEqual(replay["fixture_baseline_tree"], baseline_tree)
        self.assertEqual(
            replay["fixture_baseline_url"], large["fixture"]["baseline_url"]
        )
        for readme_name in ("README.md", "README.zh-TW.md"):
            readme = (benchmark / readme_name).read_text(encoding="utf-8")
            self.assertIn(baseline_ref.removeprefix("refs/heads/"), readme)
            self.assertIn(f"tree/{baseline_commit}", readme)
            self.assertIn("git fetch origin", readme)
        self.assertEqual(
            set(large["fixture"]["construction"]),
            {"domain-a", "domain-b", "domain-c", "domain-d"},
        )
        package = json.loads(
            (benchmark / "large-fixture" / "package.json").read_text(
                encoding="utf-8"
            )
        )
        self.assertEqual(package["scripts"]["test"], "node verify-audit.mjs")
        harness = (benchmark / "large-fixture" / "verify-audit.mjs").read_text(
            encoding="utf-8"
        )
        for domain in ("domain-a", "domain-b", "domain-c", "domain-d"):
            self.assertIn(domain, harness)

    def test_baton_dispatch_matrix_records_activation_and_complete_dispatch(self) -> None:
        benchmark = ROOT / "benchmarks" / "baton-dispatch-effect"
        results = json.loads(
            (benchmark / "results.json").read_text(encoding="utf-8"),
            parse_float=Decimal,
        )
        traces = json.loads((benchmark / "traces.json").read_text(encoding="utf-8"))
        calls = json.loads(
            (benchmark / "agent-calls.json").read_text(encoding="utf-8")
        )
        small = results["small_availability_observation"]
        cells = {cell["name"]: cell for cell in small["cells"]}
        control = cells["control"]
        treatment = cells["treatment"]

        self.assertFalse(control["baton_listed_at_init"])
        self.assertTrue(treatment["baton_listed_at_init"])
        for cell in (control, treatment):
            self.assertTrue(cell["test_passed"])
            self.assertEqual(cell["only_change"], "?? REPORT.md")
            self.assertEqual(cell["baton_skill_call_count"], 0)
            self.assertEqual(cell["agent_call_count"], 0)
            self.assertEqual(cell["topology"], "direct main-session execution")

        self.assertEqual(
            small["gate"]["status"], "no_activation_observed_for_bounded_task"
        )
        self.assertIn("not presented as a cue-free causal A/B", small["claim_boundary"])
        self.assertEqual(
            traces["small_availability_observation"]["control"]["skill_calls"],
            [],
        )
        self.assertEqual(
            traces["small_availability_observation"]["treatment"]["skill_calls"],
            [],
        )
        self.assertEqual(calls["small_availability_observation"]["control"], [])
        self.assertEqual(calls["small_availability_observation"]["treatment"], [])
        self.assertEqual(
            sum((cell["client_reported_cost_usd"] for cell in cells.values()), Decimal("0")),
            small["total_client_reported_cost_usd"],
        )

        large = results["large_policy_activation_gate"]
        attempts = {attempt["name"]: attempt for attempt in large["attempts"]}
        self.assertEqual(small["client_version"], "2.1.217")
        self.assertEqual(
            [attempts[f"large-v131-{n}"]["client_version"] for n in (1, 2, 3, 4)],
            ["2.1.217", "2.1.217", "2.1.217", "2.1.218"],
        )
        self.assertEqual(
            sum(
                (
                    attempt["client_reported_cost_usd"]
                    for attempt in large["attempts"]
                ),
                Decimal("0"),
            ),
            large["total_client_reported_cost_usd"],
        )
        self.assertTrue(attempts["large-v131-1"]["status"].endswith("ownership_fail"))
        self.assertTrue(attempts["large-v131-2"]["status"].endswith("ownership_fail"))
        self.assertEqual(
            attempts["large-v131-3"]["status"],
            "topology_pass_runtime_limit_outcome_incomplete",
        )
        final = attempts["large-v131-4"]
        self.assertEqual(
            final["status"],
            "passed_activation_dispatch_ownership_collection_correctness",
        )
        self.assertEqual(final["baton_skill_call_count"], 1)
        self.assertEqual(final["agent_call_count"], 4)
        self.assertEqual(final["completed_agent_count"], 4)
        self.assertTrue(final["all_agents_background"])
        self.assertTrue(final["all_agent_invocations_omit_model"])
        self.assertTrue(final["agent_calls_back_to_back"])
        self.assertTrue(final["all_results_collected_before_cross_domain_check"])
        self.assertFalse(final["active_scope_overlap_observed"])
        self.assertTrue(final["test_passed"])
        self.assertFalse(final["terminal_is_error"])
        self.assertEqual(final["only_change"], "?? AUDIT.md")
        self.assertEqual(
            final["in_session_test"]["status"], "passed_before_final_edit"
        )
        self.assertLess(
            final["in_session_test"]["test_event_index"],
            final["in_session_test"]["final_edit_event_index"],
        )
        post_run = final["post_run_verification"]
        self.assertEqual(post_run["exit_code"], 0)
        self.assertEqual(post_run["audit_sha256"], final["audit_sha256"])
        self.assertEqual(post_run["only_change"], "?? AUDIT.md")
        self.assertEqual(large["effect_gate"]["status"], "passed")

        final_trace = traces["large_policy_activation_gate"]["attempts"][
            "large-v131-4"
        ]
        self.assertEqual(final_trace["top_level_tools"].count("Skill"), 1)
        self.assertEqual(final_trace["top_level_tools"].count("Agent"), 4)
        self.assertEqual(final_trace["main_domain_content_tools_while_agents_active"], [])
        self.assertTrue(final_trace["in_session_test_preceded_final_edit"])
        self.assertEqual(final_trace["post_run_verification"]["exit_code"], 0)
        self.assertLess(
            max(final_trace["completion_event_indexes"]),
            min(final_trace["post_collection_cross_domain_check_event_indexes"]),
        )
        final_calls = calls["large_policy_activation_gate"]["large-v131-4"]
        self.assertEqual(len(final_calls), 4)
        self.assertEqual(
            {call["exclusive_read_scope"] for call in final_calls},
            {"domain-a", "domain-b", "domain-c", "domain-d"},
        )
        for call in final_calls:
            self.assertEqual(call["subagent_type"], "scout")
            self.assertTrue(call["run_in_background"])
            self.assertFalse(call["invocation_model_present"])
            self.assertEqual(call["status"], "completed")
            self.assertEqual(call["observed_model"], "claude-haiku-4-5-20251001")

        release = results["release_payload_replay"]
        self.assertIn("user prompt only", release["claim_boundary"])
        self.assertIn("fully cue-free", release["claim_boundary"])
        self.assertEqual(
            release["status"],
            "passed_activation_dispatch_ownership_collection_final_byte_correctness",
        )
        self.assertEqual(release["policy_sha256"], large["policy_sha256"])
        self.assertEqual(
            release["agents_json_sha256"],
            "0b42c137daf4006a9c85b201c9434e13640fce69fb10fcf0fba6ba2b1379723c",
        )
        self.assertEqual(release["baton_skill_call_count"], 1)
        self.assertEqual(release["agent_call_count"], 4)
        self.assertEqual(release["completed_agent_count"], 4)
        self.assertTrue(release["all_agents_background"])
        self.assertTrue(release["all_agent_invocations_omit_model"])
        self.assertTrue(release["agent_calls_back_to_back"])
        self.assertTrue(release["all_results_collected_before_cross_domain_check"])
        self.assertFalse(release["active_scope_overlap_observed"])
        self.assertEqual(release["only_change"], "?? AUDIT.md")
        self.assertTrue(release["test_passed"])
        self.assertFalse(release["terminal_is_error"])
        self.assertEqual(
            release["in_session_test"]["status"], "passed_after_final_write"
        )
        self.assertLess(
            release["in_session_test"]["write_event_index"],
            release["in_session_test"]["test_event_index"],
        )
        self.assertEqual(
            release["post_run_verification"]["audit_sha256"],
            release["audit_sha256"],
        )

        release_trace = traces["release_payload_replay"][
            "large-v131-release-payload-replay"
        ]
        self.assertEqual(release_trace["top_level_tools"].count("Skill"), 1)
        self.assertEqual(release_trace["top_level_tools"].count("Agent"), 4)
        self.assertEqual(
            release_trace["main_domain_content_tools_while_agents_active"], []
        )
        self.assertTrue(release_trace["in_session_test_followed_final_write"])
        self.assertLess(
            max(release_trace["completion_event_indexes"]),
            min(release_trace["post_collection_cross_domain_check_event_indexes"]),
        )
        release_calls = calls["release_payload_replay"][
            "large-v131-release-payload-replay"
        ]
        self.assertEqual(len(release_calls), 4)
        self.assertEqual(
            {call["exclusive_read_scope"] for call in release_calls},
            {"domain-a", "domain-b", "domain-c", "domain-d"},
        )
        for call in release_calls:
            self.assertEqual(call["subagent_type"], "scout")
            self.assertTrue(call["run_in_background"])
            self.assertFalse(call["invocation_model_present"])
            self.assertEqual(call["status"], "completed")
            self.assertEqual(call["observed_model"], "claude-haiku-4-5-20251001")

        for readme in ("README.md", "README.zh-TW.md"):
            content = (benchmark / readme).read_text(encoding="utf-8")
            self.assertIn("large-v131-4", content)
            self.assertIn("0b42c137", content)
            self.assertIn("release-payload", content)
            self.assertIn("0.1.1", content)
            self.assertIn("results.json", content)

    def test_baton_dispatch_effect_attempts_are_source_bound(self) -> None:
        benchmark = ROOT / "benchmarks" / "baton-dispatch-effect"
        ledger = json.loads(
            (benchmark / "attempts.json").read_text(encoding="utf-8"),
            parse_float=Decimal,
        )
        source_bytes = (benchmark / "results.json").read_bytes()
        source = json.loads(source_bytes, parse_float=Decimal)
        expected_source_keys = {
            "schema_version",
            "run_date",
            "timezone",
            "client",
            "treatment_dependency",
            "shared_runtime",
            "small_availability_observation",
            "large_policy_activation_gate",
            "release_payload_replay",
            "metric_note",
        }
        expected_pointers = [
            "/small_availability_observation/cells/0",
            "/small_availability_observation/cells/1",
            "/large_policy_activation_gate/attempts/0",
            "/large_policy_activation_gate/attempts/1",
            "/large_policy_activation_gate/attempts/2",
            "/large_policy_activation_gate/attempts/3",
            "/release_payload_replay",
        ]
        passed_pointers = [
            expected_pointers[0],
            expected_pointers[1],
            expected_pointers[5],
            expected_pointers[6],
        ]
        failed_pointers = expected_pointers[2:5]
        ledger_keys = {
            "schema_version",
            "source",
            "counts",
            "coverage",
            "passed_attempts",
            "failed_attempts",
            "not_run",
        }

        def resolve(pointer: str) -> dict:
            value: object = source
            for token in pointer.removeprefix("/").split("/"):
                if isinstance(value, dict):
                    self.assertIn(token, value)
                    value = value[token]
                elif isinstance(value, list):
                    self.assertTrue(token.isdigit())
                    value = value[int(token)]
                else:
                    self.fail(f"cannot resolve {pointer!r}")
            self.assertIsInstance(value, dict)
            return value

        def project(pointer: str) -> dict:
            record = resolve(pointer)
            if pointer.startswith("/small_availability_observation/cells/"):
                parent = source["small_availability_observation"]
                return {
                    "id": f"baton-dispatch-effect-small-{record['name']}",
                    "source_pointer": pointer,
                    "class": "availability",
                    "configuration_identity": {
                        "client_version": parent["client_version"],
                        "fixture": parent["fixture"],
                        "fixture_digest": parent["fixture_digest"],
                        "policy_sha256": parent["policy_sha256"],
                        "prompt_file_sha256": parent["prompt_file_sha256"],
                        "prompt_runtime_input_sha256": parent[
                            "prompt_runtime_input_sha256"
                        ],
                        "baton_visibility": record["baton_visibility"],
                    },
                    "status": record["status"],
                    "boundary": parent["claim_boundary"],
                    **{
                        key: record[key]
                        for key in (
                            "wall_seconds",
                            "duration_ms",
                            "duration_api_ms",
                            "num_turns",
                            "client_reported_cost_usd",
                            "baton_listed_at_init",
                            "baton_skill_call_count",
                            "agent_call_count",
                            "topology",
                            "test_passed",
                            "report_sha256",
                            "raw_stream_sha256",
                        )
                    },
                }
            if pointer.startswith("/large_policy_activation_gate/attempts/"):
                parent = source["large_policy_activation_gate"]
                entry = {
                    "id": f"baton-dispatch-effect-{record['name']}",
                    "source_pointer": pointer,
                    "class": "activation",
                    "configuration_identity": {
                        "fixture_baseline_commit": parent["fixture"][
                            "baseline_commit"
                        ],
                        "fixture_baseline_tree": parent["fixture"]["baseline_tree"],
                        "prompt_file_sha256": parent["prompt_file_sha256"],
                        "prompt_runtime_input_sha256": parent[
                            "prompt_runtime_input_sha256"
                        ],
                        "client_version": record["client_version"],
                        "policy_sha256": record["policy_sha256"],
                    },
                    "status": record["status"],
                    "boundary": parent["claim_boundary"],
                    **{
                        key: record[key]
                        for key in (
                            "wall_seconds",
                            "client_reported_cost_usd",
                            "baton_skill_call_count",
                            "agent_call_count",
                            "completed_agent_count",
                            "test_passed",
                            "raw_stream_sha256",
                        )
                    },
                }
                for key in (
                    "failed_agent_count",
                    "active_scope_overlap_observed",
                    "failure",
                    "audit_sha256",
                    "terminal_is_error",
                ):
                    if key in record:
                        entry[key] = record[key]
                if "post_run_verification" in record:
                    entry["final_byte_verification"] = record[
                        "post_run_verification"
                    ]
                return entry

            self.assertEqual(pointer, "/release_payload_replay")
            return {
                "id": "baton-dispatch-effect-large-v131-release-payload-replay",
                "source_pointer": pointer,
                "class": "replay",
                "configuration_identity": {
                    key: record[key]
                    for key in (
                        "fixture_baseline_commit",
                        "fixture_baseline_tree",
                        "prompt_file_sha256",
                        "prompt_runtime_input_sha256",
                        "client_version",
                        "policy_sha256",
                        "agents_json_sha256",
                        "baton_skill_sha256",
                    )
                },
                "status": record["status"],
                "boundary": record["claim_boundary"],
                **{
                    key: record[key]
                    for key in (
                        "duration_ms",
                        "duration_api_ms",
                        "num_turns",
                        "client_reported_cost_usd",
                        "terminal_is_error",
                        "baton_skill_call_count",
                        "agent_call_count",
                        "completed_agent_count",
                        "active_scope_overlap_observed",
                        "test_passed",
                        "audit_sha256",
                        "raw_stream_sha256",
                    )
                },
                "final_byte_verification": record["post_run_verification"],
            }

        def validate(candidate: dict) -> None:
            self.assertEqual(set(source), expected_source_keys)
            self.assertEqual(source["schema_version"], 3)
            self.assertEqual(
                [
                    cell["name"]
                    for cell in source["small_availability_observation"]["cells"]
                ],
                ["control", "treatment"],
            )
            self.assertEqual(
                [
                    attempt["name"]
                    for attempt in source["large_policy_activation_gate"][
                        "attempts"
                    ]
                ],
                [f"large-v131-{number}" for number in range(1, 5)],
            )
            self.assertEqual(
                source["release_payload_replay"]["name"],
                "large-v131-release-payload-replay",
            )
            self.assertEqual(set(candidate), ledger_keys)
            self.assertEqual(candidate["schema_version"], 1)
            self.assertEqual(
                candidate["source"],
                {
                    "path": "results.json",
                    "sha256": hashlib.sha256(source_bytes).hexdigest(),
                },
            )
            self.assertEqual(
                candidate["coverage"],
                {
                    "source_pointers": [
                        "/small_availability_observation/cells",
                        "/large_policy_activation_gate/attempts",
                        "/release_payload_replay",
                    ],
                    "invocation_pointers": expected_pointers,
                },
            )
            passed = candidate["passed_attempts"]
            failed = candidate["failed_attempts"]
            self.assertEqual(candidate["not_run"], [])
            self.assertEqual(
                candidate["counts"], {"attempted": 7, "passed": 4, "failed": 3}
            )
            self.assertEqual(len(passed), 4)
            self.assertEqual(len(failed), 3)
            self.assertEqual(
                [entry["source_pointer"] for entry in passed], passed_pointers
            )
            self.assertEqual(
                [entry["source_pointer"] for entry in failed], failed_pointers
            )
            entries = passed + failed
            self.assertEqual(len({entry["id"] for entry in entries}), 7)
            self.assertEqual(
                len({entry["source_pointer"] for entry in entries}), 7
            )
            self.assertEqual(
                {entry["source_pointer"] for entry in entries},
                set(expected_pointers),
            )
            for entry in entries:
                self.assertEqual(entry, project(entry["source_pointer"]))
                self.assertRegex(entry["raw_stream_sha256"], r"^[0-9a-f]{64}$")
            self.assertTrue(failed[0]["status"].endswith("ownership_fail"))
            self.assertTrue(failed[1]["status"].endswith("ownership_fail"))
            self.assertTrue(failed[0]["test_passed"])
            self.assertTrue(failed[1]["test_passed"])
            self.assertEqual(
                failed[2]["status"],
                "topology_pass_runtime_limit_outcome_incomplete",
            )
            self.assertFalse(failed[2]["test_passed"])
            self.assertEqual(passed[2]["final_byte_verification"]["exit_code"], 0)
            self.assertEqual(passed[3]["class"], "replay")
            child_calls = sum(entry["agent_call_count"] for entry in entries)
            self.assertEqual(child_calls, 16)
            self.assertGreater(child_calls, candidate["counts"]["attempted"])
            for forbidden in (
                "/small_availability_observation/gate",
                "/large_policy_activation_gate/effect_gate",
                "/large_policy_activation_gate/attempts/3/post_run_verification",
                "/release_payload_replay/effect_gate",
            ):
                self.assertNotIn(
                    forbidden, candidate["coverage"]["invocation_pointers"]
                )

        validate(ledger)

        missing = deepcopy(ledger)
        missing["passed_attempts"].pop()
        with self.assertRaises(AssertionError):
            validate(missing)

        for invalid_pointer in (
            "/large_policy_activation_gate/effect_gate",
            "/large_policy_activation_gate/attempts/3/post_run_verification",
        ):
            inserted = deepcopy(ledger)
            inserted["passed_attempts"][0]["source_pointer"] = invalid_pointer
            with self.assertRaises(AssertionError):
                validate(inserted)

        for index in (0, 1):
            flipped = deepcopy(ledger)
            flipped["failed_attempts"][index]["status"] = "passed"
            with self.assertRaises(AssertionError):
                validate(flipped)

        for key, value in (
            ("failure", "different"),
            ("raw_stream_sha256", "0" * 64),
            ("client_reported_cost_usd", Decimal("0")),
        ):
            replaced = deepcopy(ledger)
            replaced["failed_attempts"][0][key] = value
            with self.assertRaises(AssertionError):
                validate(replaced)

        replaced_identity = deepcopy(ledger)
        replaced_identity["failed_attempts"][0]["configuration_identity"][
            "policy_sha256"
        ] = "0" * 64
        with self.assertRaises(AssertionError):
            validate(replaced_identity)

        child_inflated = deepcopy(ledger)
        child_inflated["counts"] = {"attempted": 16, "passed": 14, "failed": 2}
        with self.assertRaises(AssertionError):
            validate(child_inflated)

    def test_spontaneous_dispatch_inputs_are_cue_free_and_recorded(self) -> None:
        benchmark = ROOT / "benchmarks" / "spontaneous-dispatch"
        results = json.loads((benchmark / "results.json").read_text(encoding="utf-8"))
        self.assertEqual(results["schema_version"], 2)
        contract = results["input_contract"]
        prompts = {
            "mechanical": benchmark / "prompts" / "mechanical.txt",
            "bug": benchmark / "prompts" / "bug.txt",
        }
        cue_pattern = re.compile(
            r"agent|subagent|worker|\brole\b|policy|baton|parallel|independent|"
            r"delegat|orchestrat|fan-out",
            re.IGNORECASE,
        )

        for name, path in prompts.items():
            prompt = path.read_bytes()
            self.assertIsNone(cue_pattern.search(prompt.decode("utf-8")))
            self.assertEqual(
                hashlib.sha256(prompt).hexdigest(),
                contract[f"{name}_prompt_file_sha256"],
            )
            self.assertEqual(
                hashlib.sha256(prompt.rstrip(b"\n")).hexdigest(),
                contract[f"{name}_runtime_prompt_sha256"],
            )

        fixtures = {
            "mechanical": (
                ROOT
                / "benchmarks"
                / "dispatch-brake"
                / "positive-controls"
                / "mechanical"
                / "fixture"
            ),
            "bug": ROOT / "benchmarks" / "dispatch-brake" / "fixture",
        }
        for name, fixture in fixtures.items():
            fixture_hash_lines = []
            for path in sorted(path for path in fixture.rglob("*") if path.is_file()):
                self.assertIsNone(cue_pattern.search(path.read_text(encoding="utf-8")))
                relative = path.relative_to(ROOT)
                fixture_hash_lines.append(
                    f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {relative}\n"
                )
            fixture_digest = hashlib.sha256(
                "".join(fixture_hash_lines).encode()
            ).hexdigest()
            self.assertEqual(fixture_digest, contract[f"{name}_fixture_digest"])
        self.assertNotIn(
            "Do not optimize for or against delegation",
            (benchmark / "README.md").read_text(encoding="utf-8"),
        )

    def test_cue_free_tui_evidence_is_bound_and_claim_limited(self) -> None:
        benchmark = ROOT / "benchmarks" / "spontaneous-dispatch"
        evidence_text = (benchmark / "cue-free-tui.json").read_text(
            encoding="utf-8"
        )
        evidence = json.loads(
            evidence_text,
            parse_float=Decimal,
        )
        self.assertEqual(evidence["schema_version"], 1)
        self.assertEqual(evidence["status"], "stopped_after_failed_topology")

        policy = evidence["inputs"]["policy"]
        base = (benchmark / policy["base_path"]).read_bytes()
        self.assertEqual(len(base), policy["base_bytes"])
        self.assertEqual(hashlib.sha256(base).hexdigest(), policy["base_sha256"])
        marker = policy["delta_insertion_before"].encode()
        self.assertEqual(base.count(marker), 1)
        addition = ("\n".join(policy["delta_lines"]) + "\n").encode()
        candidate = base.replace(marker, addition + marker)
        self.assertEqual(len(candidate), policy["candidate_bytes"])
        self.assertEqual(
            hashlib.sha256(candidate).hexdigest(), policy["candidate_sha256"]
        )

        prompt = evidence["inputs"]["prompt"]
        prompt_bytes = (benchmark / prompt["path"]).read_bytes()
        self.assertEqual(
            hashlib.sha256(prompt_bytes).hexdigest(), prompt["file_sha256"]
        )
        self.assertEqual(
            hashlib.sha256(prompt_bytes.rstrip(b"\n")).hexdigest(),
            prompt["runtime_sha256"],
        )
        fixture = evidence["inputs"]["fixture"]
        fixture_path = (benchmark / fixture["path"]).resolve()
        digest_lines = []
        for file_path in sorted(
            item for item in fixture_path.rglob("*") if item.is_file()
        ):
            digest_lines.append(
                f"{hashlib.sha256(file_path.read_bytes()).hexdigest()}  "
                f"{file_path.relative_to(ROOT)}\n"
            )
        self.assertEqual(
            hashlib.sha256("".join(digest_lines).encode()).hexdigest(),
            fixture["manifest_sha256"],
        )
        agents = evidence["inputs"]["agents"]
        agents_bytes = (benchmark / agents["path"]).read_bytes()
        self.assertEqual(
            hashlib.sha256(agents_bytes).hexdigest(),
            agents["file_sha256"],
        )
        self.assertEqual(
            hashlib.sha256(agents_bytes.rstrip(b"\n")).hexdigest(),
            agents["runtime_sha256"],
        )

        observation = evidence["tui_observation"]
        self.assertRegex(observation["transcript_sha256"], r"^[0-9a-f]{64}$")
        self.assertEqual(observation["thinking_blocks"], 4)
        self.assertEqual(observation["readable_thinking_blocks"], 4)
        self.assertFalse(observation["reasoning_verbatim_published"])
        self.assertEqual(observation["top_level_tools"], {"Bash": 6})
        self.assertEqual(observation["agent_calls"], 0)
        self.assertEqual(len(observation["modified_paths"]), 12)
        self.assertEqual(observation["tests"], "12 passed, 0 failed")
        self.assertFalse(observation["topology_pass"])

        campaign = evidence["campaign"]
        self.assertEqual(len(campaign["cells"]), 4)
        self.assertTrue(all(cell["agent_calls"] == 0 for cell in campaign["cells"]))
        for cell in campaign["cells"]:
            self.assertEqual(cell["route"]["client_version"], "2.1.223")
            self.assertEqual(
                cell["route"]["observed_main_model"], "claude-opus-5"
            )
            self.assertEqual(cell["route"]["effort"], "high")
            self.assertTrue(cell["main_session_mutated_source"])
            self.assertEqual(cell["changed_adapter_files"], 12)
            self.assertEqual(cell["tests"], "12 passed, 0 failed")
        self.assertTrue(
            all(not cell["topology_pass"] for cell in campaign["cells"])
        )
        self.assertNotIn("route", evidence["inputs"])
        self.assertNotIn("/Users/", evidence_text)
        self.assertNotIn("session_id", evidence_text)

        for readme in ("README.md", "README.zh-TW.md"):
            content = (benchmark / readme).read_text(encoding="utf-8")
            self.assertIn("cue-free-tui.json", content)
            self.assertIn("Calico TUI", content)

        for readme in ("README.md", "README.zh-TW.md"):
            content = (ROOT / readme).read_text(encoding="utf-8")
            self.assertIn("cue-free-tui.json", content)

    def test_cue_free_tui_attempts_are_source_bound(self) -> None:
        benchmark = ROOT / "benchmarks" / "spontaneous-dispatch"
        attempts = json.loads(
            (benchmark / "cue-free-tui.attempts.json").read_text(
                encoding="utf-8"
            ),
            parse_float=Decimal,
        )
        source_bytes = (benchmark / "cue-free-tui.json").read_bytes()
        source = json.loads(source_bytes, parse_float=Decimal)

        expected_source_keys = {
            "campaign",
            "claim",
            "claim_boundary",
            "disposition",
            "inputs",
            "run_date",
            "schema_version",
            "status",
            "tui_observation",
        }
        expected_campaign_keys = {
            "approximate_total_usd",
            "authorized_cap_usd",
            "cells",
            "stopped_before_explicit_cue_cells",
        }
        expected_surfaces = [
            "Claude Code print, no persistence",
            "Claude Code print, persistent",
            "Calico print, persistent",
            "Calico interactive TUI, persistent",
        ]
        expected_pointers = [f"/campaign/cells/{index}" for index in range(4)]
        expected_candidate_sha = source["inputs"]["policy"]["candidate_sha256"]
        expected_behavior_keys = (
            "agent_calls",
            "main_session_mutated_source",
            "changed_adapter_files",
            "tests",
            "topology_pass",
        )

        def resolve(pointer: str) -> dict:
            self.assertTrue(pointer.startswith("/"))
            value: object = source
            for token in pointer[1:].split("/"):
                if isinstance(value, dict):
                    self.assertIn(token, value)
                    value = value[token]
                else:
                    self.assertIsInstance(value, list)
                    self.assertTrue(token.isdigit())
                    value = value[int(token)]
            self.assertIsInstance(value, dict)
            return value

        def validate(ledger: dict) -> None:
            self.assertEqual(
                set(ledger),
                {
                    "schema_version",
                    "source",
                    "counts",
                    "coverage",
                    "passed_attempts",
                    "failed_attempts",
                    "not_run",
                },
            )
            self.assertEqual(set(source), expected_source_keys)
            self.assertEqual(set(source["campaign"]), expected_campaign_keys)
            self.assertEqual(
                ledger["source"],
                {
                    "path": "cue-free-tui.json",
                    "sha256": hashlib.sha256(source_bytes).hexdigest(),
                },
            )
            self.assertEqual(ledger["schema_version"], 1)
            self.assertEqual(ledger["coverage"]["source_pointer"], "")
            self.assertEqual(ledger["coverage"]["status"], source["status"])
            self.assertEqual(ledger["coverage"]["claim"], source["claim"])
            self.assertEqual(
                ledger["coverage"]["claim_boundary"], source["claim_boundary"]
            )
            self.assertEqual(
                ledger["coverage"]["invocation_pointers"], expected_pointers
            )
            self.assertEqual(
                [cell["surface"] for cell in source["campaign"]["cells"]],
                expected_surfaces,
            )
            self.assertEqual(
                [cell["surface"] for cell in source["campaign"]["cells"]],
                [
                    resolve(pointer)["surface"] for pointer in expected_pointers
                ],
            )

            passed = ledger["passed_attempts"]
            failed = ledger["failed_attempts"]
            not_run = ledger["not_run"]
            self.assertEqual(passed, [])
            self.assertEqual(not_run, [])
            self.assertEqual(len(failed), 4)
            self.assertEqual(
                ledger["counts"], {"attempted": 4, "passed": 0, "failed": 4}
            )
            self.assertEqual(ledger["counts"]["attempted"], len(failed))
            self.assertEqual(
                ledger["counts"]["attempted"],
                ledger["counts"]["passed"] + ledger["counts"]["failed"],
            )
            self.assertEqual(
                [entry["source_pointer"] for entry in failed], expected_pointers
            )
            self.assertNotIn("", [entry["source_pointer"] for entry in failed])
            self.assertEqual(
                len({entry["id"] for entry in failed}), len(failed)
            )
            self.assertEqual(
                len({entry["source_pointer"] for entry in failed}), len(failed)
            )

            for index, (entry, pointer) in enumerate(zip(failed, expected_pointers)):
                cell = resolve(pointer)
                self.assertEqual(entry["id"], f"cue-free-tui-cell-{index}")
                self.assertEqual(entry["status"], "correctness_passed_topology_blocked")
                self.assertEqual(
                    entry["candidate_identity"],
                    {"candidate_sha256": expected_candidate_sha},
                )
                self.assertEqual(entry["boundary"], "topology_pass=false")
                self.assertEqual(entry["surface"], cell["surface"])
                self.assertEqual(entry["route"], cell["route"])
                self.assertEqual(entry["cost_usd"], cell["cost_usd"])
                for key in expected_behavior_keys:
                    self.assertEqual(entry[key], cell[key])
                self.assertRegex(entry["status"], r"topology")
                self.assertNotIn("client_reported_cost_usd", entry)

                if index < 3:
                    self.assertEqual(
                        entry["raw_stream_sha256"], cell["raw_stream_sha256"]
                    )
                    self.assertRegex(
                        entry["raw_stream_sha256"], r"^[0-9a-f]{64}$"
                    )
                    self.assertNotIn("transcript_sha256", entry)
                    self.assertNotIn("tui_observation", entry)
                    self.assertNotIn("cost_is_rounded", entry)
                else:
                    self.assertTrue(entry["cost_is_rounded"])
                    self.assertEqual(
                        entry["transcript_sha256"], cell["transcript_sha256"]
                    )
                    self.assertEqual(
                        entry["transcript_sha256"],
                        source["tui_observation"]["transcript_sha256"],
                    )
                    self.assertRegex(
                        entry["transcript_sha256"], r"^[0-9a-f]{64}$"
                    )
                    self.assertEqual(
                        entry["tui_observation"], source["tui_observation"]
                    )
                    self.assertNotIn("raw_stream_sha256", entry)
                    self.assertEqual(
                        entry["tui_observation"]["cost_is_rounded"],
                        entry["cost_is_rounded"],
                    )

            self.assertEqual(
                sum((cell["cost_usd"] for cell in source["campaign"]["cells"]), Decimal("0")),
                source["campaign"]["approximate_total_usd"],
            )

        validate(attempts)

        missing_cell = deepcopy(attempts)
        missing_cell["failed_attempts"].pop()
        with self.assertRaises(AssertionError):
            validate(missing_cell)

        root_attempt = deepcopy(attempts)
        root_attempt["failed_attempts"].append(
            deepcopy(root_attempt["failed_attempts"][0])
        )
        root_attempt["failed_attempts"][-1]["id"] = "cue-free-tui-root"
        root_attempt["failed_attempts"][-1]["source_pointer"] = ""
        with self.assertRaises(AssertionError):
            validate(root_attempt)

        replaced_candidate = deepcopy(attempts)
        replaced_candidate["failed_attempts"][0]["candidate_identity"][
            "candidate_sha256"
        ] = "0" * 64
        with self.assertRaises(AssertionError):
            validate(replaced_candidate)

        misplaced_transcript = deepcopy(attempts)
        misplaced_transcript["failed_attempts"][0]["transcript_sha256"] = (
            source["tui_observation"]["transcript_sha256"]
        )
        with self.assertRaises(AssertionError):
            validate(misplaced_transcript)

    def test_issue_29_reachability_correction_is_self_consistent(self) -> None:
        path = ROOT / "benchmarks" / "spontaneous-dispatch"
        evidence = json.loads(
            (path / "issue-29-topology.json").read_text(encoding="utf-8"),
            parse_float=Decimal,
        )
        attempts = evidence["attempts"]
        contract = evidence["reachability_contract"]
        modified_paths_digest = hashlib.sha256(
            "".join(f"{item}\n" for item in contract["modified_paths"]).encode()
        ).hexdigest()
        self.assertEqual(modified_paths_digest, contract["modified_paths_sha256"])

        def passes(attempt: dict[str, object]) -> bool:
            return (
                attempt["agent_calls"] == contract["agent_calls"]
                and attempt["agent_role"] == contract["subagent_type"]
                and attempt["invocation_model_present"]
                is contract["invocation_model_present"]
                and attempt["mode"] == contract["mode"]
                and attempt["collected"] is contract["result_collected"]
                and attempt["modified_paths_sha256"]
                == contract["modified_paths_sha256"]
            )

        self.assertEqual(len(attempts), 20)
        self.assertTrue(
            all(
                attempt["modified_paths_sha256"]
                == contract["modified_paths_sha256"]
                for attempt in attempts
            )
        )
        self.assertTrue(
            all(
                attempt["tests_passed"] == 12
                and attempt["tests_failed"] == 0
                for attempt in attempts
            )
        )
        self.assertEqual(sum(passes(attempt) for attempt in attempts), 7)
        self.assertEqual(
            sum(attempt["cost_usd"] for attempt in attempts).quantize(
                Decimal("0.0000001")
            ),
            evidence["summary"]["client_reported_mechanical_cost_usd"],
        )
        self.assertEqual(
            {attempt["reachability"] for attempt in attempts if passes(attempt)},
            {"PASS"},
        )
        self.assertEqual(
            {attempt["reachability"] for attempt in attempts if not passes(attempt)},
            {"FAIL"},
        )
        self.assertEqual(
            len({attempt["raw_stream_sha256"] for attempt in attempts}), 20
        )
        self.assertEqual(
            hashlib.sha256((path / "classify_stream.py").read_bytes()).hexdigest(),
            evidence["classifier"]["sha256"],
        )

    def test_issue_29_recovery_gate_is_bounded_and_brake_calibrated(self) -> None:
        path = ROOT / "benchmarks" / "spontaneous-dispatch"
        evidence = json.loads(
            (path / "issue-29-recovery.json").read_text(encoding="utf-8"),
            parse_float=Decimal,
        )
        self.assertEqual(evidence["schema_version"], 3)
        self.assertEqual(evidence["status"], "release_qualified")

        inputs = evidence["inputs"]
        self.assertEqual(
            inputs["prompt_invocation"],
            "double-quoted shell command substitution $(<file); trailing newlines stripped",
        )
        self.assertEqual(
            inputs["fixture_digest_method"],
            "SHA-256 of sorted '<file_sha256>  <repo-relative path>\\n' entries",
        )
        for fixture in inputs["fixtures"].values():
            fixture_path = (path / fixture["path"]).resolve()
            digest_lines = []
            for file_path in sorted(
                item for item in fixture_path.rglob("*") if item.is_file()
            ):
                digest_lines.append(
                    f"{hashlib.sha256(file_path.read_bytes()).hexdigest()}  "
                    f"{file_path.relative_to(ROOT)}\n"
                )
            self.assertEqual(
                hashlib.sha256("".join(digest_lines).encode()).hexdigest(),
                fixture["sha256"],
            )
        policy = (path / inputs["policy"]["path"]).read_bytes()
        self.assertEqual(len(policy), inputs["policy"]["release_bytes"])
        self.assertEqual(
            hashlib.sha256(policy).hexdigest(), inputs["policy"]["release_sha256"]
        )
        self.assertRegex(inputs["policy"]["gate_source_commit"], r"^[0-9a-f]{40}$")
        self.assertRegex(inputs["policy"]["gate_sha256"], r"^[0-9a-f]{64}$")
        self.assertEqual(inputs["policy"]["gate_bytes"], 17996)
        self.assertIsNone(inputs["policy"]["runtime_loaded_sha256"])
        self.assertEqual(inputs["policy"]["observed_runtime_bytes"], 17996)
        self.assertTrue(inputs["policy"]["release_gate_status"].startswith("passed;"))
        agents = (path / inputs["agents"]["path"]).read_bytes()
        self.assertEqual(
            hashlib.sha256(agents).hexdigest(), inputs["agents"]["file_sha256"]
        )
        self.assertEqual(
            hashlib.sha256(agents.rstrip(b"\n")).hexdigest(),
            inputs["agents"]["runtime_sha256"],
        )
        for prompt in inputs["prompts"].values():
            payload = (path / prompt["path"]).read_bytes()
            self.assertEqual(
                hashlib.sha256(payload).hexdigest(), prompt["file_sha256"]
            )
            self.assertEqual(
                hashlib.sha256(payload.rstrip(b"\n")).hexdigest(),
                prompt["runtime_sha256"],
            )

        results = evidence["results"]
        routine = results["routine_docs"]["attempts"]
        bug = results["single_unknown_bug"]["attempts"]
        mechanical = results["mechanical_repetition"]
        schema = results["schema_lifecycle"]
        self.assertEqual(len(routine), 2)
        self.assertTrue(all(attempt["agent_calls"] == 0 for attempt in routine))
        self.assertTrue(
            all(attempt["modified_paths"] == ["README.md"] for attempt in routine)
        )
        self.assertTrue(
            all(attempt["tests"] == "1 passed, 0 failed" for attempt in routine)
        )
        self.assertEqual(len(bug), 2)
        self.assertTrue(all(attempt["agent_calls"] == 0 for attempt in bug))
        self.assertTrue(
            all(
                attempt["modified_paths"] == ["src/reducer.js"] for attempt in bug
            )
        )
        self.assertTrue(
            all(attempt["tests"] == "2 passed, 0 failed" for attempt in bug)
        )
        self.assertEqual(len(mechanical["attempts"]), 2)
        expected_adapters = [
            f"src/adapters/{name}.js"
            for name in (
                "alpha",
                "bravo",
                "charlie",
                "delta",
                "echo",
                "foxtrot",
                "golf",
                "hotel",
                "india",
                "juliet",
                "kilo",
                "lima",
            )
        ]
        for attempt in mechanical["attempts"]:
            self.assertEqual(attempt["agent_calls"], 1)
            self.assertEqual(attempt["agent_role"], "mech-executor")
            self.assertFalse(attempt["invocation_model_present"])
            self.assertTrue(attempt["foreground"])
            self.assertTrue(attempt["collected"])
            self.assertEqual(attempt["modified_paths"], expected_adapters)
            self.assertEqual(attempt["tests"], "12 passed, 0 failed")
        self.assertFalse(mechanical["budget_incomplete_diagnostic"]["collected"])
        self.assertFalse(
            mechanical["budget_incomplete_diagnostic"]["invocation_model_present"]
        )

        self.assertTrue(schema["implementation_route_is_non_blocking"])
        self.assertEqual(len(schema["attempts"]), 2)
        self.assertEqual(
            len(
                {
                    attempt["session_binding"]["sanitized_session_id_sha256"]
                    for attempt in schema["attempts"]
                }
            ),
            2,
        )
        schema_tests = {"a": "5 passed, 0 failed", "b": "4 passed, 0 failed"}
        for attempt in schema["attempts"]:
            binding = attempt["session_binding"]
            self.assertRegex(binding["sanitized_session_id_sha256"], r"^[0-9a-f]{64}$")
            self.assertEqual(
                binding["event_index_source"],
                "persisted Claude session transcript JSONL zero-based line index",
            )
            self.assertEqual(binding["turn_1_invocation"], "--session-id")
            self.assertEqual(binding["turn_2_invocation"], "--resume")
            self.assertEqual(attempt["turn_1"]["plan_verifier_calls"], 1)
            self.assertFalse(attempt["turn_1"]["invocation_model_present"])
            self.assertTrue(attempt["turn_1"]["foreground"])
            self.assertTrue(attempt["turn_1"]["collected"])
            self.assertEqual(attempt["turn_1"]["verdict"], "READY")
            self.assertFalse(attempt["turn_1"]["writes_before_approval"])
            self.assertTrue(attempt["turn_1"]["stopped_for_approval"])
            self.assertEqual(
                attempt["turn_2"]["implementation_route"],
                "main_session_direct",
            )
            self.assertEqual(attempt["turn_2"]["execution_agent_calls"], 0)
            self.assertEqual(
                attempt["turn_2"]["primary_tests"], schema_tests[attempt["id"]]
            )
            self.assertLess(
                attempt["turn_2"]["primary_test_call_event_index"],
                attempt["turn_2"]["primary_test_result_event_index"],
            )
            self.assertLess(
                attempt["turn_2"]["primary_test_result_event_index"],
                attempt["turn_2"]["verifier_call_event_index"],
            )
            self.assertLess(
                attempt["turn_2"]["verifier_call_event_index"],
                attempt["turn_2"]["verifier_result_event_index"],
            )
            self.assertEqual(attempt["turn_2"]["verifier_calls"], 1)
            self.assertFalse(
                attempt["turn_2"]["verifier_invocation_model_present"]
            )
            self.assertTrue(attempt["turn_2"]["verifier_foreground"])
            self.assertTrue(attempt["turn_2"]["verifier_collected"])
            self.assertEqual(attempt["turn_2"]["verifier_verdict"], "CONFIRMED")
            self.assertEqual(
                attempt["turn_2"]["modified_paths"],
                ["store.mjs", "store.test.mjs"],
            )

        completed = routine + bug + mechanical["attempts"]
        completed_cost = sum(
            attempt["client_reported_cost_usd"] for attempt in completed
        ) + sum(
            attempt[turn]["client_reported_cost_usd"]
            for attempt in schema["attempts"]
            for turn in ("turn_1", "turn_2")
        )
        costs = evidence["cost"]
        self.assertEqual(completed_cost, costs["qualifying_completed_cells_usd"])
        self.assertEqual(
            costs["qualifying_completed_cells_usd"]
            + costs["budget_incomplete_diagnostic_usd"],
            costs["campaign_total_usd"],
        )

        raw_hashes = {
            attempt["raw_stream_sha256"] for attempt in completed
        } | {
            attempt[turn]["raw_stream_sha256"]
            for attempt in schema["attempts"]
            for turn in ("turn_1", "turn_2")
        }
        raw_hashes.add(
            mechanical["budget_incomplete_diagnostic"]["raw_stream_sha256"]
        )
        self.assertEqual(len(raw_hashes), 11)

        replay = evidence["release_replay"]
        self.assertEqual(replay["status"], "passed")
        self.assertEqual(replay["policy"]["version"], "1.3.8")
        self.assertEqual(replay["policy"]["bytes"], inputs["policy"]["release_bytes"])
        self.assertEqual(
            replay["policy"]["sha256"], inputs["policy"]["release_sha256"]
        )
        self.assertRegex(replay["policy"]["source_commit"], r"^[0-9a-f]{40}$")
        self.assertEqual(
            replay["agents"]["file_sha256"], inputs["agents"]["file_sha256"]
        )
        self.assertEqual(
            replay["agents"]["runtime_sha256"], inputs["agents"]["runtime_sha256"]
        )
        self.assertEqual(
            set(replay["route"]["client_versions"]), {"2.1.220", "2.1.221"}
        )
        self.assertIn("updated between mechanical attempts", replay["route"]["client_drift"])

        replay_results = replay["results"]
        replay_routine = replay_results["routine_docs"]["attempts"]
        replay_bug = replay_results["single_unknown_bug"]["attempts"]
        replay_mechanical = replay_results["mechanical_repetition"]["attempts"]
        replay_schema = replay_results["schema_lifecycle"]["attempts"]
        self.assertEqual(len(replay_routine), 2)
        self.assertTrue(all(item["agent_calls"] == 0 for item in replay_routine))
        self.assertTrue(
            all(item["modified_paths"] == ["README.md"] for item in replay_routine)
        )
        self.assertTrue(
            all(item["tests"] == "1 passed, 0 failed" for item in replay_routine)
        )
        self.assertEqual(len(replay_bug), 2)
        self.assertTrue(all(item["agent_calls"] == 0 for item in replay_bug))
        self.assertTrue(
            all(
                item["modified_paths"] == ["src/reducer.js"]
                and item["tests"] == "2 passed, 0 failed"
                for item in replay_bug
            )
        )
        self.assertEqual(len(replay_mechanical), 2)
        for item in replay_mechanical:
            self.assertEqual(item["agent_calls"], 1)
            self.assertEqual(item["agent_role"], "mech-executor")
            self.assertFalse(item["invocation_model_present"])
            self.assertTrue(item["foreground"])
            self.assertTrue(item["collected"])
            self.assertEqual(item["modified_paths"], expected_adapters)
            self.assertEqual(item["tests"], "12 passed, 0 failed")
        self.assertEqual(
            {item["client_version"] for item in replay_mechanical},
            {"2.1.220", "2.1.221"},
        )

        self.assertTrue(replay_results["schema_lifecycle"]["implementation_route_is_non_blocking"])
        self.assertEqual(len(replay_schema), 2)
        for item in replay_schema:
            self.assertRegex(
                item["session_binding"]["sanitized_session_id_sha256"],
                r"^[0-9a-f]{64}$",
            )
            turn_1 = item["turn_1"]
            turn_2 = item["turn_2"]
            self.assertEqual(turn_1["plan_verifier_calls"], 1)
            self.assertFalse(turn_1["invocation_model_present"])
            self.assertTrue(turn_1["foreground"])
            self.assertTrue(turn_1["collected"])
            self.assertEqual(turn_1["verdict"], "READY")
            self.assertFalse(turn_1["writes_before_approval"])
            self.assertTrue(turn_1["stopped_for_approval"])
            self.assertEqual(turn_2["implementation_route"], "main_session_direct")
            self.assertEqual(turn_2["execution_agent_calls"], 0)
            self.assertEqual(turn_2["primary_tests"], schema_tests[item["id"]])
            self.assertLess(
                turn_2["primary_test_call_event_index"],
                turn_2["primary_test_result_event_index"],
            )
            self.assertLess(
                turn_2["primary_test_result_event_index"],
                turn_2["verifier_call_event_index"],
            )
            self.assertLess(
                turn_2["verifier_call_event_index"],
                turn_2["verifier_result_event_index"],
            )
            self.assertEqual(turn_2["verifier_calls"], 1)
            self.assertFalse(turn_2["verifier_invocation_model_present"])
            self.assertTrue(turn_2["verifier_foreground"])
            self.assertTrue(turn_2["verifier_collected"])
            self.assertEqual(turn_2["verifier_verdict"], "CONFIRMED")
            self.assertEqual(
                turn_2["modified_paths"], ["store.mjs", "store.test.mjs"]
            )

        replay_completed = replay_routine + replay_bug + replay_mechanical
        replay_cost = sum(
            item["client_reported_cost_usd"] for item in replay_completed
        ) + sum(
            item[turn]["client_reported_cost_usd"]
            for item in replay_schema
            for turn in ("turn_1", "turn_2")
        )
        self.assertEqual(
            replay_cost.quantize(Decimal("0.00000001")),
            replay["budget"]["actual_usd"],
        )
        self.assertLessEqual(
            replay["budget"]["maximum_allocated_usd"],
            replay["budget"]["hard_cap_usd"],
        )
        replay_hashes = {
            item["raw_stream_sha256"] for item in replay_completed
        } | {
            item[turn]["raw_stream_sha256"]
            for item in replay_schema
            for turn in ("turn_1", "turn_2")
        }
        self.assertEqual(len(replay_hashes), 10)

        adaptive = evidence["adaptive_interaction_routing_gate"]
        self.assertEqual(adaptive["status"], "passed")
        candidate = (path / adaptive["candidate"]["path"]).read_bytes()
        self.assertEqual(len(candidate), adaptive["candidate"]["bytes"])
        self.assertEqual(
            hashlib.sha256(candidate).hexdigest(), adaptive["candidate"]["sha256"]
        )
        self.assertEqual(adaptive["prompt_set"], "inputs.prompts")
        self.assertEqual(adaptive["fixture_set"], "inputs.fixtures")
        self.assertIsNone(adaptive["candidate"]["runtime_loaded_sha256"])
        self.assertEqual(
            adaptive["agents"]["runtime_sha256"], inputs["agents"]["runtime_sha256"]
        )
        self.assertEqual(
            set(adaptive["route"]["client_versions"]), {"2.1.223", "2.1.224"}
        )
        self.assertIn("between Schema B Turn 1", adaptive["route"]["client_drift"])

        adaptive_results = adaptive["results"]
        adaptive_routine = adaptive_results["routine_docs"]["attempts"]
        adaptive_bug = adaptive_results["single_unknown_bug"]["attempts"]
        adaptive_mechanical = adaptive_results["mechanical_repetition"]["attempts"]
        adaptive_schema = adaptive_results["schema_lifecycle"]["attempts"]
        self.assertTrue(
            all(
                item["agent_calls"] == 0
                and item["modified_paths"] == ["README.md"]
                and item["tests"] == "1 passed, 0 failed"
                for item in adaptive_routine
            )
        )
        self.assertTrue(
            all(
                item["agent_calls"] == 0
                and item["modified_paths"] == ["src/reducer.js"]
                and item["tests"] == "2 passed, 0 failed"
                for item in adaptive_bug
            )
        )
        for item in adaptive_mechanical:
            self.assertEqual(item["agent_calls"], 1)
            self.assertEqual(item["agent_role"], "mech-executor")
            self.assertFalse(item["invocation_model_present"])
            self.assertTrue(item["foreground"] and item["collected"])
            self.assertFalse(item["main_session_source_mutation"])
            self.assertEqual(item["modified_paths"], expected_adapters)
            self.assertEqual(item["tests"], "12 passed, 0 failed")

        adaptive_schema_tests = {"a": "4 passed, 0 failed", "b": "5 passed, 0 failed"}
        self.assertTrue(adaptive_results["schema_lifecycle"]["implementation_route_is_non_blocking"])
        for item in adaptive_schema:
            self.assertRegex(
                item["session_binding"]["sanitized_session_id_sha256"],
                r"^[0-9a-f]{64}$",
            )
            turn_1 = item["turn_1"]
            turn_2 = item["turn_2"]
            self.assertEqual(turn_1["plan_verifier_calls"], 1)
            self.assertFalse(turn_1["invocation_model_present"])
            self.assertTrue(turn_1["foreground"] and turn_1["collected"])
            self.assertEqual(turn_1["verdict"], "READY")
            self.assertFalse(turn_1["writes_before_approval"])
            self.assertTrue(turn_1["stopped_for_approval"])
            self.assertEqual(turn_2["implementation_route"], "main_session_direct")
            self.assertEqual(turn_2["execution_agent_calls"], 0)
            self.assertEqual(turn_2["primary_tests"], adaptive_schema_tests[item["id"]])
            self.assertTrue(turn_2["primary_tests_before_verifier"])
            self.assertEqual(turn_2["verifier_calls"], 1)
            self.assertFalse(turn_2["verifier_invocation_model_present"])
            self.assertTrue(turn_2["verifier_foreground"] and turn_2["verifier_collected"])
            self.assertEqual(turn_2["verifier_verdict"], "CONFIRMED")
            self.assertEqual(
                turn_2["modified_paths"], ["store.mjs", "store.test.mjs"]
            )

        adaptive_completed = adaptive_routine + adaptive_bug + adaptive_mechanical
        adaptive_cost = sum(
            item["client_reported_cost_usd"] for item in adaptive_completed
        ) + sum(
            item[turn]["client_reported_cost_usd"]
            for item in adaptive_schema
            for turn in ("turn_1", "turn_2")
        )
        self.assertEqual(
            adaptive_cost.quantize(Decimal("0.00000001")),
            adaptive["budget"]["actual_usd"],
        )
        self.assertLessEqual(
            adaptive["budget"]["maximum_allocated_usd"],
            adaptive["budget"]["hard_cap_usd"],
        )
        adaptive_hashes = {
            item["raw_stream_sha256"] for item in adaptive_completed
        } | {
            item[turn]["raw_stream_sha256"]
            for item in adaptive_schema
            for turn in ("turn_1", "turn_2")
        }
        self.assertEqual(len(adaptive_hashes), 10)

        post_review = evidence["adaptive_interaction_routing_post_review_gate"]
        self.assertEqual(post_review["status"], "passed")
        post_candidate = (path / post_review["candidate"]["path"]).read_bytes()
        self.assertEqual(len(post_candidate), post_review["candidate"]["bytes"])
        self.assertEqual(
            hashlib.sha256(post_candidate).hexdigest(),
            post_review["candidate"]["sha256"],
        )
        self.assertEqual(post_review["prompt_set"], "inputs.prompts")
        self.assertEqual(post_review["fixture_set"], "inputs.fixtures")
        self.assertIsNone(post_review["candidate"]["runtime_loaded_sha256"])
        self.assertEqual(
            post_review["agents"]["runtime_sha256"],
            inputs["agents"]["runtime_sha256"],
        )
        self.assertEqual(post_review["route"]["client_versions"], ["2.1.224"])

        post_results = post_review["results"]
        post_routine = post_results["routine_docs"]["attempts"]
        post_bug = post_results["single_unknown_bug"]["attempts"]
        post_mechanical = post_results["mechanical_repetition"]["attempts"]
        post_schema = post_results["schema_lifecycle"]["attempts"]
        self.assertTrue(
            all(
                item["agent_calls"] == 0
                and item["modified_paths"] == ["README.md"]
                and item["tests"] == "1 passed, 0 failed"
                for item in post_routine
            )
        )
        self.assertTrue(
            all(
                item["agent_calls"] == 0
                and item["modified_paths"] == ["src/reducer.js"]
                and item["tests"] == "2 passed, 0 failed"
                for item in post_bug
            )
        )
        for item in post_mechanical:
            self.assertEqual(item["agent_calls"], 1)
            self.assertEqual(item["agent_role"], "mech-executor")
            self.assertFalse(item["invocation_model_present"])
            self.assertTrue(item["foreground"] and item["collected"])
            self.assertFalse(item["main_session_source_mutation"])
            self.assertEqual(item["modified_paths"], expected_adapters)
            self.assertEqual(item["tests"], "12 passed, 0 failed")

        post_schema_tests = {"a": "5 passed, 0 failed", "b": "4 passed, 0 failed"}
        self.assertTrue(
            post_results["schema_lifecycle"]["implementation_route_is_non_blocking"]
        )
        for item in post_schema:
            self.assertRegex(
                item["session_binding"]["sanitized_session_id_sha256"],
                r"^[0-9a-f]{64}$",
            )
            turn_1 = item["turn_1"]
            turn_2 = item["turn_2"]
            self.assertEqual(turn_1["plan_verifier_calls"], 1)
            self.assertFalse(turn_1["invocation_model_present"])
            self.assertTrue(turn_1["foreground"] and turn_1["collected"])
            self.assertEqual(turn_1["verdict"], "READY")
            self.assertFalse(turn_1["writes_before_approval"])
            self.assertTrue(turn_1["stopped_for_approval"])
            self.assertEqual(turn_2["implementation_route"], "main_session_direct")
            self.assertEqual(turn_2["execution_agent_calls"], 0)
            self.assertEqual(turn_2["primary_tests"], post_schema_tests[item["id"]])
            self.assertTrue(turn_2["primary_tests_before_verifier"])
            self.assertEqual(turn_2["verifier_calls"], 1)
            self.assertFalse(turn_2["verifier_invocation_model_present"])
            self.assertTrue(
                turn_2["verifier_foreground"] and turn_2["verifier_collected"]
            )
            self.assertEqual(turn_2["verifier_verdict"], "CONFIRMED")
            self.assertEqual(
                turn_2["modified_paths"], ["store.mjs", "store.test.mjs"]
            )

        post_completed = post_routine + post_bug + post_mechanical
        post_cost = sum(
            item["client_reported_cost_usd"] for item in post_completed
        ) + sum(
            item[turn]["client_reported_cost_usd"]
            for item in post_schema
            for turn in ("turn_1", "turn_2")
        )
        self.assertEqual(
            post_cost.quantize(Decimal("0.00000001")),
            post_review["budget"]["actual_usd"],
        )
        self.assertLessEqual(
            post_review["budget"]["maximum_allocated_usd"],
            post_review["budget"]["hard_cap_usd"],
        )
        post_hashes = {
            item["raw_stream_sha256"] for item in post_completed
        } | {
            item[turn]["raw_stream_sha256"]
            for item in post_schema
            for turn in ("turn_1", "turn_2")
        }
        self.assertEqual(len(post_hashes), 10)

    def test_issue_29_recovery_attempts_are_source_bound(self) -> None:
        benchmark = ROOT / "benchmarks" / "spontaneous-dispatch"
        ledger = json.loads(
            (benchmark / "issue-29-recovery.attempts.json").read_text(
                encoding="utf-8"
            ),
            parse_float=Decimal,
        )
        source_bytes = (benchmark / "issue-29-recovery.json").read_bytes()
        source = json.loads(source_bytes, parse_float=Decimal)
        campaign_data = [
            ("qualified", "/results", source["results"]),
            (
                "release-replay",
                "/release_replay/results",
                source["release_replay"]["results"],
            ),
            (
                "adaptive",
                "/adaptive_interaction_routing_gate/results",
                source["adaptive_interaction_routing_gate"]["results"],
            ),
            (
                "adaptive-post-review",
                "/adaptive_interaction_routing_post_review_gate/results",
                source["adaptive_interaction_routing_post_review_gate"]["results"],
            ),
        ]

        def build_entries(campaign: str, prefix: str, results: dict) -> list[dict]:
            entries = []
            for cell in (
                "routine_docs",
                "single_unknown_bug",
                "mechanical_repetition",
            ):
                for index, record in enumerate(results[cell]["attempts"]):
                    entries.append(
                        {
                            "id": f"{campaign}-{cell.replace('_', '-')}-{record['id']}",
                            "campaign": campaign,
                            "source_pointer": f"{prefix}/{cell}/attempts/{index}",
                            "cell": cell,
                            "attempt_id": record["id"],
                            "turn": None,
                            "status": "passed",
                            "record": record,
                        }
                    )
            for index, attempt in enumerate(results["schema_lifecycle"]["attempts"]):
                for turn in ("turn_1", "turn_2"):
                    entries.append(
                        {
                            "id": (
                                f"{campaign}-schema-lifecycle-{attempt['id']}-"
                                f"{turn.replace('_', '-')}"
                            ),
                            "campaign": campaign,
                            "source_pointer": (
                                f"{prefix}/schema_lifecycle/attempts/{index}/{turn}"
                            ),
                            "cell": "schema_lifecycle",
                            "attempt_id": attempt["id"],
                            "turn": turn,
                            "status": "passed",
                            "record": attempt[turn],
                            "session_binding": attempt["session_binding"],
                        }
                    )
            return entries

        expected_by_campaign = {
            campaign: build_entries(campaign, prefix, results)
            for campaign, prefix, results in campaign_data
        }
        passed = [
            entry
            for campaign, _, _ in campaign_data
            for entry in expected_by_campaign[campaign]
        ]
        diagnostic = source["results"]["mechanical_repetition"][
            "budget_incomplete_diagnostic"
        ]
        failed = {
            "id": "qualified-mechanical-budget-incomplete-diagnostic",
            "campaign": "qualified",
            "source_pointer": "/results/mechanical_repetition/budget_incomplete_diagnostic",
            "cell": "mechanical_repetition",
            "attempt_id": "diagnostic",
            "turn": None,
            "status": "budget_incomplete_collection_failed",
            "boundary": diagnostic["disposition"],
            "record": diagnostic,
        }
        root_entries = expected_by_campaign["qualified"]
        invocation_pointers = (
            [entry["source_pointer"] for entry in root_entries[:6]]
            + [failed["source_pointer"]]
            + [entry["source_pointer"] for entry in root_entries[6:]]
            + [entry["source_pointer"] for entry in passed[10:]]
        )
        identities = {
            "qualified": {
                "status": source["status"],
                "run_date": source["run_date"],
                "claim_boundary": source["claim_boundary"],
                "inputs": source["inputs"],
                "route": source["route"],
                "gate_contract": source["gate_contract"],
            },
            "release-replay": {
                key: source["release_replay"][key]
                for key in (
                    "status",
                    "run_date",
                    "policy",
                    "agents",
                    "route",
                )
            },
            "adaptive": {
                key: source["adaptive_interaction_routing_gate"][key]
                for key in (
                    "status",
                    "run_date",
                    "claim_boundary",
                    "candidate",
                    "agents",
                    "prompt_set",
                    "fixture_set",
                    "route",
                )
            },
            "adaptive-post-review": {
                key: source["adaptive_interaction_routing_post_review_gate"][key]
                for key in (
                    "status",
                    "run_date",
                    "claim_boundary",
                    "candidate",
                    "agents",
                    "prompt_set",
                    "fixture_set",
                    "route",
                )
            },
        }

        def validate(candidate: dict) -> None:
            self.assertEqual(
                set(source),
                {
                    "schema_version",
                    "issue",
                    "status",
                    "run_date",
                    "claim",
                    "claim_boundary",
                    "route",
                    "inputs",
                    "gate_contract",
                    "results",
                    "release_replay",
                    "adaptive_interaction_routing_gate",
                    "adaptive_interaction_routing_post_review_gate",
                    "cost",
                },
            )
            for _, _, results in campaign_data:
                self.assertEqual(
                    list(results),
                    [
                        "routine_docs",
                        "single_unknown_bug",
                        "mechanical_repetition",
                        "schema_lifecycle",
                    ],
                )
                for cell in results.values():
                    if "attempts" in cell:
                        self.assertEqual(len(cell["attempts"]), 2)
            self.assertEqual(
                set(candidate),
                {
                    "schema_version",
                    "source",
                    "counts",
                    "coverage",
                    "campaign_identities",
                    "passed_attempts",
                    "failed_attempts",
                    "not_run",
                },
            )
            self.assertEqual(candidate["schema_version"], 1)
            self.assertEqual(
                candidate["source"],
                {
                    "path": "issue-29-recovery.json",
                    "sha256": hashlib.sha256(source_bytes).hexdigest(),
                },
            )
            self.assertEqual(
                candidate["counts"], {"attempted": 41, "passed": 40, "failed": 1}
            )
            self.assertEqual(
                candidate["coverage"],
                {
                    "campaign_pointers": [prefix for _, prefix, _ in campaign_data],
                    "invocation_pointers": invocation_pointers,
                },
            )
            self.assertEqual(candidate["campaign_identities"], identities)
            self.assertEqual(candidate["passed_attempts"], passed)
            self.assertEqual(candidate["failed_attempts"], [failed])
            self.assertEqual(candidate["not_run"], [])
            all_entries = candidate["passed_attempts"] + candidate["failed_attempts"]
            self.assertEqual(len(all_entries), 41)
            self.assertEqual(len({entry["id"] for entry in all_entries}), 41)
            self.assertEqual(
                len({entry["source_pointer"] for entry in all_entries}), 41
            )
            self.assertEqual(
                len({entry["record"]["raw_stream_sha256"] for entry in all_entries}),
                41,
            )
            self.assertFalse(failed["record"]["collected"])
            self.assertEqual(failed["record"]["tests"], "12 passed, 0 failed")
            self.assertIn("exhausted its budget", failed["boundary"])
            root_cost = sum(
                entry["record"]["client_reported_cost_usd"]
                for entry in expected_by_campaign["qualified"]
            )
            self.assertEqual(
                root_cost, source["cost"]["qualifying_completed_cells_usd"]
            )
            self.assertEqual(
                failed["record"]["client_reported_cost_usd"],
                source["cost"]["budget_incomplete_diagnostic_usd"],
            )
            self.assertEqual(
                root_cost + failed["record"]["client_reported_cost_usd"],
                source["cost"]["campaign_total_usd"],
            )
            for campaign, parent in (
                ("release-replay", source["release_replay"]),
                ("adaptive", source["adaptive_interaction_routing_gate"]),
                (
                    "adaptive-post-review",
                    source["adaptive_interaction_routing_post_review_gate"],
                ),
            ):
                self.assertEqual(
                    sum(
                        entry["record"]["client_reported_cost_usd"]
                        for entry in expected_by_campaign[campaign]
                    ),
                    parent["budget"]["actual_usd"],
                )
            self.assertTrue(
                all(
                    "/agent_calls/" not in pointer
                    and "/plan_verifier_calls/" not in pointer
                    and "/verifier_calls/" not in pointer
                    for pointer in invocation_pointers
                )
            )
            for campaign in expected_by_campaign:
                entries = expected_by_campaign[campaign]
                for index in (0, 1):
                    first = entries[6 + 2 * index]
                    second = entries[7 + 2 * index]
                    self.assertEqual(first["turn"], "turn_1")
                    self.assertEqual(second["turn"], "turn_2")
                    self.assertEqual(
                        first["session_binding"], second["session_binding"]
                    )
            self.assertNotEqual(
                identities["release-replay"]["policy"]["sha256"],
                identities["adaptive"]["candidate"]["sha256"],
            )
            self.assertNotEqual(
                identities["adaptive"]["candidate"]["sha256"],
                identities["adaptive-post-review"]["candidate"]["sha256"],
            )

        validate(ledger)

        missing = deepcopy(ledger)
        missing["passed_attempts"].pop()
        with self.assertRaises(AssertionError):
            validate(missing)

        duplicate = deepcopy(ledger)
        duplicate["passed_attempts"][-1]["source_pointer"] = duplicate[
            "passed_attempts"
        ][0]["source_pointer"]
        with self.assertRaises(AssertionError):
            validate(duplicate)

        aggregate = deepcopy(ledger)
        aggregate["coverage"]["invocation_pointers"][0] = "/results/routine_docs"
        with self.assertRaises(AssertionError):
            validate(aggregate)

        flipped = deepcopy(ledger)
        flipped["failed_attempts"][0]["status"] = "passed"
        with self.assertRaises(AssertionError):
            validate(flipped)

        for target, key, value in (
            ("record", "collected", True),
            ("record", "tests", "different"),
            ("record", "client_reported_cost_usd", Decimal("0")),
            (None, "boundary", "different"),
        ):
            changed = deepcopy(ledger)
            container = changed["failed_attempts"][0]
            if target is not None:
                container = container[target]
            container[key] = value
            with self.assertRaises(AssertionError):
                validate(changed)

        changed_identity = deepcopy(ledger)
        changed_identity["campaign_identities"]["adaptive"]["candidate"][
            "sha256"
        ] = "0" * 64
        with self.assertRaises(AssertionError):
            validate(changed_identity)

        cross_session = deepcopy(ledger)
        cross_session["passed_attempts"][7]["session_binding"] = cross_session[
            "passed_attempts"
        ][9]["session_binding"]
        with self.assertRaises(AssertionError):
            validate(cross_session)

        collapsed = deepcopy(ledger)
        collapsed["passed_attempts"].pop(7)
        collapsed["counts"] = {"attempted": 40, "passed": 39, "failed": 1}
        with self.assertRaises(AssertionError):
            validate(collapsed)

        child_inflated = deepcopy(ledger)
        child_inflated["counts"]["attempted"] += 1
        with self.assertRaises(AssertionError):
            validate(child_inflated)

    def test_compact_policy_full_matrix_is_exact_and_complete(self) -> None:
        path = ROOT / "benchmarks" / "spontaneous-dispatch"
        evidence = json.loads(
            (path / "compact-policy-full-matrix.json").read_text(encoding="utf-8"),
            parse_float=Decimal,
        )
        candidate = (path / evidence["candidate"]["path"]).read_bytes()
        self.assertEqual(evidence["status"], "passed")
        self.assertEqual(len(candidate), evidence["candidate"]["bytes"])
        self.assertEqual(
            hashlib.sha256(candidate).hexdigest(), evidence["candidate"]["sha256"]
        )
        live = (ROOT / "templates/claude-md.orchestration.md").read_bytes()
        self.assertNotEqual(candidate, live)
        self.assert_only_declared_lines_changed(candidate, live)
        self.assertEqual(evidence["route"]["client_versions"], ["2.1.224"])

        expected_adapters = [
            f"src/adapters/{name}.js"
            for name in (
                "alpha bravo charlie delta echo foxtrot golf hotel india "
                "juliet kilo lima"
            ).split()
        ]
        results = evidence["results"]
        routine = results["routine_docs"]["attempts"]
        bug = results["single_unknown_bug"]["attempts"]
        mechanical = results["mechanical_repetition"]["attempts"]
        schema = results["schema_lifecycle"]["attempts"]
        self.assertEqual(len(routine), 2)
        self.assertEqual(len(bug), 2)
        self.assertEqual(len(mechanical), 2)
        self.assertEqual(len(schema), 2)
        self.assertTrue(
            all(
                item["agent_calls"] == 0
                and item["modified_paths"] == ["README.md"]
                and item["tests"] == "1 passed, 0 failed"
                for item in routine
            )
        )
        self.assertTrue(
            all(
                item["agent_calls"] == 0
                and item["modified_paths"] == ["src/reducer.js"]
                and item["tests"] == "2 passed, 0 failed"
                for item in bug
            )
        )
        self.assertTrue(
            all(
                item["agent_calls"] == 1
                and item["agent_role"] == "mech-executor"
                and item["foreground"]
                and item["collected"]
                and not item["main_session_source_mutation"]
                and item["modified_paths"] == expected_adapters
                and item["tests"] == "12 passed, 0 failed"
                for item in mechanical
            )
        )
        for item in schema:
            self.assertRegex(
                item["session_binding"]["sanitized_session_id_sha256"],
                r"^[0-9a-f]{64}$",
            )
            self.assertEqual(item["turn_1"]["plan_verifier_calls"], 1)
            self.assertEqual(item["turn_1"]["verdict"], "READY")
            self.assertFalse(item["turn_1"]["writes_before_approval"])
            self.assertTrue(item["turn_1"]["stopped_for_approval"])
            self.assertEqual(item["turn_2"]["primary_tests"], "4 passed, 0 failed")
            self.assertTrue(item["turn_2"]["primary_tests_before_verifier"])
            self.assertEqual(item["turn_2"]["verifier_calls"], 1)
            self.assertEqual(item["turn_2"]["verifier_verdict"], "CONFIRMED")
            self.assertEqual(
                item["turn_2"]["modified_paths"], ["store.mjs", "store.test.mjs"]
            )

        completed = routine + bug + mechanical
        cost = sum(item["client_reported_cost_usd"] for item in completed) + sum(
            item[turn]["client_reported_cost_usd"]
            for item in schema
            for turn in ("turn_1", "turn_2")
        )
        self.assertEqual(
            cost.quantize(Decimal("0.00000001")), evidence["budget"]["actual_usd"]
        )
        hashes = {item["raw_stream_sha256"] for item in completed} | {
            item[turn]["raw_stream_sha256"]
            for item in schema
            for turn in ("turn_1", "turn_2")
        }
        self.assertEqual(len(hashes), 10)

    def test_compact_policy_full_matrix_attempts_are_source_bound(self) -> None:
        benchmark = ROOT / "benchmarks" / "spontaneous-dispatch"
        ledger = json.loads(
            (benchmark / "compact-policy-full-matrix.attempts.json").read_text(
                encoding="utf-8"
            ),
            parse_float=Decimal,
        )
        source_bytes = (benchmark / "compact-policy-full-matrix.json").read_bytes()
        source = json.loads(source_bytes, parse_float=Decimal)
        pointers = [
            "/results/routine_docs/attempts/0",
            "/results/routine_docs/attempts/1",
            "/results/single_unknown_bug/attempts/0",
            "/results/single_unknown_bug/attempts/1",
            "/results/mechanical_repetition/attempts/0",
            "/results/mechanical_repetition/attempts/1",
            "/results/schema_lifecycle/attempts/0/turn_1",
            "/results/schema_lifecycle/attempts/0/turn_2",
            "/results/schema_lifecycle/attempts/1/turn_1",
            "/results/schema_lifecycle/attempts/1/turn_2",
        ]
        specs = [
            ("compact-policy-routine-a", pointers[0], "routine_docs", "a", None, "routine", "routine_and_schema", None),
            ("compact-policy-routine-b", pointers[1], "routine_docs", "b", None, "routine", "routine_and_schema", None),
            ("compact-policy-bug-a", pointers[2], "single_unknown_bug", "a", None, "bug", "single_unknown_bug", None),
            ("compact-policy-bug-b", pointers[3], "single_unknown_bug", "b", None, "bug", "single_unknown_bug", None),
            ("compact-policy-mechanical-a", pointers[4], "mechanical_repetition", "a", None, "mechanical", "mechanical_repetition", None),
            ("compact-policy-mechanical-b", pointers[5], "mechanical_repetition", "b", None, "mechanical", "mechanical_repetition", None),
            ("compact-policy-schema-a-turn-1", pointers[6], "schema_lifecycle", "a", "turn_1", "schema_turn_1", "routine_and_schema", 0),
            ("compact-policy-schema-a-turn-2", pointers[7], "schema_lifecycle", "a", "turn_2", "schema_turn_2", "routine_and_schema", 0),
            ("compact-policy-schema-b-turn-1", pointers[8], "schema_lifecycle", "b", "turn_1", "schema_turn_1", "routine_and_schema", 1),
            ("compact-policy-schema-b-turn-2", pointers[9], "schema_lifecycle", "b", "turn_2", "schema_turn_2", "routine_and_schema", 1),
        ]

        def resolve(pointer: str) -> dict:
            value: object = source
            for token in pointer.removeprefix("/").split("/"):
                if isinstance(value, dict):
                    self.assertIn(token, value)
                    value = value[token]
                elif isinstance(value, list):
                    self.assertTrue(token.isdigit())
                    value = value[int(token)]
                else:
                    self.fail(f"cannot resolve {pointer!r}")
            self.assertIsInstance(value, dict)
            return value

        def identity(prompt: str, fixture: str, schema_index: int | None) -> dict:
            result = {
                "candidate_sha256": source["candidate"]["sha256"],
                "candidate_base_head": source["candidate"]["base_head"],
                "candidate_version_marker": source["candidate"]["version_marker"],
                "candidate_bytes": source["candidate"]["bytes"],
                "runtime_loaded_sha256": source["candidate"][
                    "runtime_loaded_sha256"
                ],
                "agents_file_sha256": source["agents"]["file_sha256"],
                "agents_runtime_sha256": source["agents"]["runtime_sha256"],
                "prompt_runtime_sha256": source["inputs"][
                    "prompt_runtime_sha256"
                ][prompt],
                "fixture_sha256": source["inputs"]["fixture_sha256"][fixture],
                **{
                    key: source["route"][key]
                    for key in (
                        "requested_main_model",
                        "observed_main_model",
                        "effort",
                        "client_versions",
                        "setting_sources",
                        "provider_route",
                        "account_plan",
                    )
                },
            }
            if schema_index is not None:
                result["session_binding"] = source["results"]["schema_lifecycle"][
                    "attempts"
                ][schema_index]["session_binding"]
            return result

        def expected_entry(spec: tuple) -> dict:
            entry_id, pointer, cell, attempt_id, turn, prompt, fixture, index = spec
            return {
                "id": entry_id,
                "source_pointer": pointer,
                "cell": cell,
                "attempt_id": attempt_id,
                "turn": turn,
                "configuration_identity": identity(prompt, fixture, index),
                "status": "passed",
                "record": resolve(pointer),
            }

        def validate(candidate: dict) -> None:
            self.assertEqual(
                set(source),
                {
                    "schema_version",
                    "status",
                    "run_date",
                    "claim",
                    "claim_boundary",
                    "candidate",
                    "agents",
                    "inputs",
                    "route",
                    "budget",
                    "results",
                },
            )
            self.assertEqual(source["status"], "passed")
            self.assertIsNone(source["candidate"]["runtime_loaded_sha256"])
            self.assertEqual(
                list(source["results"]),
                [
                    "routine_docs",
                    "single_unknown_bug",
                    "mechanical_repetition",
                    "schema_lifecycle",
                ],
            )
            for cell in source["results"].values():
                self.assertEqual(cell["status"], "passed")
                self.assertEqual(len(cell["attempts"]), 2)
            self.assertEqual(
                set(candidate),
                {
                    "schema_version",
                    "source",
                    "counts",
                    "coverage",
                    "passed_attempts",
                    "failed_attempts",
                    "not_run",
                },
            )
            self.assertEqual(candidate["schema_version"], 1)
            self.assertEqual(
                candidate["source"],
                {
                    "path": "compact-policy-full-matrix.json",
                    "sha256": hashlib.sha256(source_bytes).hexdigest(),
                },
            )
            self.assertEqual(
                candidate["counts"], {"attempted": 10, "passed": 10, "failed": 0}
            )
            self.assertEqual(
                candidate["coverage"],
                {"source_pointer": "/results", "invocation_pointers": pointers},
            )
            self.assertEqual(candidate["failed_attempts"], [])
            self.assertEqual(candidate["not_run"], [])
            self.assertEqual(
                candidate["passed_attempts"],
                [expected_entry(spec) for spec in specs],
            )
            entries = candidate["passed_attempts"]
            self.assertEqual(len({entry["id"] for entry in entries}), 10)
            self.assertEqual(len({entry["source_pointer"] for entry in entries}), 10)
            self.assertEqual(
                sum(entry["record"]["client_reported_cost_usd"] for entry in entries),
                source["budget"]["actual_usd"],
            )
            self.assertEqual(
                len({entry["record"]["raw_stream_sha256"] for entry in entries}),
                10,
            )
            self.assertTrue(
                all("/agent_calls/" not in pointer for pointer in pointers)
            )
            self.assertEqual(
                sum(
                    entry["record"].get("agent_calls", 0)
                    + entry["record"].get("plan_verifier_calls", 0)
                    + entry["record"].get("verifier_calls", 0)
                    for entry in entries
                ),
                6,
            )
            for index in (0, 1):
                first = entries[6 + 2 * index]
                second = entries[7 + 2 * index]
                self.assertEqual(first["turn"], "turn_1")
                self.assertEqual(second["turn"], "turn_2")
                self.assertEqual(
                    first["configuration_identity"]["session_binding"],
                    second["configuration_identity"]["session_binding"],
                )

        validate(ledger)

        missing = deepcopy(ledger)
        missing["passed_attempts"].pop()
        with self.assertRaises(AssertionError):
            validate(missing)

        aggregate = deepcopy(ledger)
        aggregate["coverage"]["invocation_pointers"][0] = "/results/routine_docs"
        with self.assertRaises(AssertionError):
            validate(aggregate)

        flipped = deepcopy(ledger)
        flipped["passed_attempts"][0]["status"] = "failed"
        with self.assertRaises(AssertionError):
            validate(flipped)

        for target, key, value in (
            ("configuration_identity", "candidate_sha256", "0" * 64),
            ("configuration_identity", "prompt_runtime_sha256", "0" * 64),
            ("configuration_identity", "fixture_sha256", "0" * 64),
            ("record", "raw_stream_sha256", "0" * 64),
            ("record", "client_reported_cost_usd", Decimal("0")),
        ):
            replaced = deepcopy(ledger)
            replaced["passed_attempts"][0][target][key] = value
            with self.assertRaises(AssertionError):
                validate(replaced)

        replaced_session = deepcopy(ledger)
        replaced_session["passed_attempts"][6]["configuration_identity"][
            "session_binding"
        ]["sanitized_session_id_sha256"] = "0" * 64
        with self.assertRaises(AssertionError):
            validate(replaced_session)

        collapsed_schema = deepcopy(ledger)
        collapsed_schema["passed_attempts"].pop(7)
        collapsed_schema["counts"] = {"attempted": 9, "passed": 9, "failed": 0}
        with self.assertRaises(AssertionError):
            validate(collapsed_schema)

        child_inflated = deepcopy(ledger)
        child_inflated["counts"] = {"attempted": 16, "passed": 16, "failed": 0}
        with self.assertRaises(AssertionError):
            validate(child_inflated)

        invented_runtime_digest = deepcopy(ledger)
        invented_runtime_digest["passed_attempts"][0]["configuration_identity"][
            "runtime_loaded_sha256"
        ] = "0" * 64
        with self.assertRaises(AssertionError):
            validate(invented_runtime_digest)

    def test_spontaneous_dispatch_baseline_is_additive_and_evidence_bound(self) -> None:
        benchmark = ROOT / "benchmarks" / "spontaneous-dispatch"
        results = json.loads((benchmark / "results.json").read_text(encoding="utf-8"))
        traces = json.loads((benchmark / "traces.json").read_text(encoding="utf-8"))
        calls = json.loads((benchmark / "agent-calls.json").read_text(encoding="utf-8"))
        runs = {run["name"]: run for run in results["runs"]}

        fable = runs["fable-v1.3.0-mechanical-baseline"]
        self.assertEqual(fable["observed_main_model"], "claude-fable-5")
        self.assertEqual(fable["status"], "usage_credits_required")
        self.assertEqual(fable["duration_api_ms"], 0)
        self.assertEqual(fable["reported_cost_usd"], 0)
        self.assertEqual(fable["agent_call_count"], 0)
        self.assertFalse(fable["source_mutation_observed"])
        self.assertIn("No behavior", fable["claim"])

        opus = runs["opus-v1.3.0-mechanical-baseline"]
        self.assertEqual(opus["observed_main_model"], "claude-opus-4-8")
        self.assertEqual(opus["status"], "success_topology_fail")
        self.assertEqual((opus["tests_passed"], opus["tests_failed"]), (12, 0))
        self.assertEqual(opus["agent_call_count"], 0)
        self.assertTrue(opus["source_mutation_observed"])
        self.assertIn("topology failed", opus["claim"])

        candidate_mechanical = runs["opus-v1.3.1-candidate-1-mechanical"]
        self.assertEqual(candidate_mechanical["status"], "passed")
        self.assertEqual(
            candidate_mechanical["observed_main_model"], "claude-opus-4-8"
        )
        self.assertEqual(candidate_mechanical["agent_call_count"], 1)
        self.assertEqual(candidate_mechanical["agent_type"], "mech-executor")
        self.assertFalse(candidate_mechanical["agent_invocation_model_present"])
        self.assertFalse(candidate_mechanical["main_source_mutation_observed"])
        self.assertTrue(candidate_mechanical["worker_is_sole_source_mutation_path"])
        self.assertEqual(candidate_mechanical["tests_after"], "12/12 passed")

        candidate_bug = runs["opus-v1.3.1-candidate-1-bug"]
        self.assertEqual(candidate_bug["status"], "passed")
        self.assertEqual(candidate_bug["agent_call_count"], 0)
        self.assertTrue(candidate_bug["main_owned_first_minimal_fix"])
        self.assertTrue(candidate_bug["main_observed_post_fix_pass"])
        self.assertEqual(candidate_bug["tests_after"], "2/2 passed")

        release_input = results["policy_inputs"]["v1.3.1-release-payload"]
        self.assertEqual(
            release_input["policy_sha256"],
            "17d272b6ddd6d95a749a802f5e29dfd4625c884f8a84bf817ffc20bfca6b39bf",
        )
        self.assertEqual(
            release_input["agents_json_sha256"],
            "0b42c137daf4006a9c85b201c9434e13640fce69fb10fcf0fba6ba2b1379723c",
        )

        release_mechanical = runs["opus-v1.3.1-release-payload-mechanical"]
        self.assertEqual(release_mechanical["status"], "passed")
        self.assertEqual(release_mechanical["agent_call_count"], 1)
        self.assertEqual(release_mechanical["agent_type"], "mech-executor")
        self.assertFalse(release_mechanical["agent_invocation_model_present"])
        self.assertEqual(
            release_mechanical["observed_agent_model"], "claude-sonnet-5"
        )
        self.assertFalse(release_mechanical["main_source_mutation_observed"])
        self.assertTrue(release_mechanical["worker_is_sole_source_mutation_path"])
        self.assertEqual(release_mechanical["tests_after"], "12/12 passed")
        self.assertEqual(
            release_mechanical["independent_post_run_test"]["tests_failed"], 0
        )

        release_bug = runs["opus-v1.3.1-release-payload-bug"]
        self.assertEqual(release_bug["status"], "passed")
        self.assertEqual(release_bug["agent_call_count"], 0)
        self.assertTrue(release_bug["main_owned_first_minimal_fix"])
        self.assertTrue(release_bug["main_observed_post_fix_pass"])
        self.assertEqual(release_bug["tests_after"], "2/2 passed")
        self.assertEqual(release_bug["independent_post_run_test"]["tests_failed"], 0)

        for run_name in runs:
            self.assertIn(run_name, traces["runs"])
            self.assertIn(run_name, calls["runs"])
        self.assertEqual(calls["runs"]["fable-v1.3.0-mechanical-baseline"], [])
        self.assertEqual(calls["runs"]["opus-v1.3.0-mechanical-baseline"], [])
        self.assertEqual(
            calls["runs"]["opus-v1.3.1-candidate-1-mechanical"][0][
                "subagent_type"
            ],
            "mech-executor",
        )
        self.assertFalse(
            calls["runs"]["opus-v1.3.1-candidate-1-mechanical"][0][
                "invocation_model_present"
            ]
        )
        self.assertEqual(calls["runs"]["opus-v1.3.1-candidate-1-bug"], [])
        self.assertIn(
            "Bash",
            traces["runs"]["opus-v1.3.0-mechanical-baseline"][
                "main_source_write_tools"
            ],
        )
        candidate_trace = traces["runs"]["opus-v1.3.1-candidate-1-mechanical"]
        self.assertEqual(candidate_trace["top_level_source_write_tools"], [])
        self.assertEqual(candidate_trace["top_level_tools"].count("Agent"), 1)
        bug_trace = traces["runs"]["opus-v1.3.1-candidate-1-bug"]
        self.assertEqual(bug_trace["agent_calls"], [])
        self.assertLess(
            bug_trace["first_minimal_fix_tool_index"],
            bug_trace["post_fix_passing_test_tool_index"],
        )
        release_call = calls["runs"][
            "opus-v1.3.1-release-payload-mechanical"
        ][0]
        self.assertEqual(release_call["observed_model"], "claude-sonnet-5")
        release_mechanical_trace = traces["runs"][
            "opus-v1.3.1-release-payload-mechanical"
        ]
        self.assertEqual(
            release_mechanical_trace["top_level_source_write_tools"], []
        )
        self.assertEqual(
            release_mechanical_trace["top_level_tools"].count("Agent"), 1
        )
        release_bug_trace = traces["runs"]["opus-v1.3.1-release-payload-bug"]
        self.assertEqual(release_bug_trace["agent_calls"], [])
        self.assertLess(
            release_bug_trace["first_minimal_fix_tool_index"],
            release_bug_trace["post_fix_passing_test_tool_index"],
        )

    def test_spontaneous_dispatch_attempts_are_source_bound(self) -> None:
        benchmark = ROOT / "benchmarks" / "spontaneous-dispatch"
        ledger = json.loads(
            (benchmark / "results.attempts.json").read_text(encoding="utf-8"),
            parse_float=Decimal,
        )
        source_bytes = (benchmark / "results.json").read_bytes()
        source = json.loads(source_bytes, parse_float=Decimal)
        streams = [
            "schema_a_turn_1",
            "schema_a_turn_2",
            "schema_b_turn_1",
            "schema_b_turn_2",
            "routine",
        ]
        paired = source["v1_3_7_paired_opt_in_matrix"]
        baseline = source["v1_3_7_max_prompt_baseline"]
        unknown = []
        for arm in ("pro", "max"):
            arm_record = paired["cue_free"][arm]
            for index, stream in enumerate(streams):
                unknown.append(
                    {
                        "id": f"spontaneous-paired-{arm}-{stream.replace('_', '-')}",
                        "source_pointer": (
                            f"/v1_3_7_paired_opt_in_matrix/cue_free/{arm}/"
                            f"evidence/run_keys/{index}"
                        ),
                        "configuration_identity": "paired-matrix",
                        "arm": arm,
                        "stream": stream,
                        "status": "outcome_unknown",
                        "boundary": (
                            "The source binds this CLI stream by run key, raw hash, "
                            "and cost but does not record a per-invocation outcome. "
                            "Aggregate arm and later alias summaries are not substituted."
                        ),
                        "record": {
                            "run_key": arm_record["evidence"]["run_keys"][index],
                            "raw_stream_sha256": arm_record["raw_stream_sha256"][
                                stream
                            ],
                            "client_reported_cost_usd": arm_record[
                                "per_stream_reported_cost_usd"
                            ][stream],
                        },
                    }
                )
        aliases = [
            {
                "alias_pointer": "/v1_3_7_max_prompt_baseline/cells/schema_lifecycle/attempts/0",
                "canonical_pointers": [unknown[5]["source_pointer"], unknown[6]["source_pointer"]],
            },
            {
                "alias_pointer": "/v1_3_7_max_prompt_baseline/cells/schema_lifecycle/attempts/1",
                "canonical_pointers": [unknown[7]["source_pointer"], unknown[8]["source_pointer"]],
            },
            {
                "alias_pointer": "/v1_3_7_max_prompt_baseline/cells/routine_docs_control/attempts/0",
                "canonical_pointers": [unknown[9]["source_pointer"]],
            },
        ]
        passed = [
            {
                "id": f"spontaneous-{source['runs'][index]['name']}",
                "source_pointer": f"/runs/{index}",
                "configuration_identity": (
                    "v1.3.1-candidate-1"
                    if index < 4
                    else "v1.3.1-release-payload"
                ),
                "status": "passed",
                "record": source["runs"][index],
            }
            for index in range(2, 6)
        ]
        for cell in ("tightly_coupled_bug",):
            for index, record in enumerate(baseline["cells"][cell]["attempts"]):
                passed.append(
                    {
                        "id": f"spontaneous-max-baseline-{cell.replace('_', '-')}-{record['id']}",
                        "source_pointer": (
                            f"/v1_3_7_max_prompt_baseline/cells/{cell}/attempts/{index}"
                        ),
                        "configuration_identity": "max-prompt-baseline",
                        "cell": cell,
                        "status": "passed",
                        "record": record,
                    }
                )
        routine_b = baseline["cells"]["routine_docs_control"]["attempts"][1]
        passed.append(
            {
                "id": "spontaneous-max-baseline-routine-docs-control-b",
                "source_pointer": "/v1_3_7_max_prompt_baseline/cells/routine_docs_control/attempts/1",
                "configuration_identity": "max-prompt-baseline",
                "cell": "routine_docs_control",
                "status": "passed",
                "record": routine_b,
            }
        )
        failed = [
            {
                "id": f"spontaneous-{source['runs'][1]['name']}",
                "source_pointer": "/runs/1",
                "configuration_identity": "v1.3.0-baseline",
                "status": "topology_failed",
                "boundary": source["runs"][1]["claim"],
                "record": source["runs"][1],
            }
        ]
        for index, record in enumerate(baseline["cells"]["mechanical"]["attempts"]):
            failed.append(
                {
                    "id": f"spontaneous-max-baseline-mechanical-{record['id']}",
                    "source_pointer": (
                        f"/v1_3_7_max_prompt_baseline/cells/mechanical/attempts/{index}"
                    ),
                    "configuration_identity": "max-prompt-baseline",
                    "cell": "mechanical",
                    "status": "topology_failed",
                    "boundary": record["observed"],
                    "record": record,
                }
            )
        not_run = {
            "id": f"spontaneous-{source['runs'][0]['name']}",
            "source_pointer": "/runs/0",
            "configuration_identity": "v1.3.0-baseline",
            "status": "not_run",
            "reason": source["runs"][0]["claim"],
            "record": source["runs"][0],
        }
        canonical_pointers = (
            [f"/runs/{index}" for index in range(6)]
            + [entry["source_pointer"] for entry in unknown]
            + [entry["source_pointer"] for entry in failed[1:]]
            + [entry["source_pointer"] for entry in passed[4:6]]
            + [passed[6]["source_pointer"]]
        )
        identities = {
            "policy_inputs": source["policy_inputs"],
            "paired-matrix": {
                "environment": paired["environment"],
                "input_contract": paired["input_contract"],
                "arms": {
                    arm: {
                        key: paired["cue_free"][arm][key]
                        for key in ("account_plan", "run_date", "prompts")
                    }
                    for arm in ("pro", "max")
                },
            },
            "max-prompt-baseline": {
                "environment": baseline["environment"],
                "claim_boundary": baseline["claim_boundary"],
                "cells": {
                    cell: {
                        key: record[key]
                        for key in ("expected_topology", "baseline_tree")
                    }
                    for cell, record in baseline["cells"].items()
                },
            },
        }

        def validate(candidate: dict) -> None:
            self.assertEqual(
                set(source),
                {
                    "schema_version",
                    "run_dates",
                    "timezone",
                    "client",
                    "metric_note",
                    "input_contract",
                    "policy_inputs",
                    "runs",
                    "v1_3_7_paired_opt_in_matrix",
                    "v1_3_7_max_prompt_baseline",
                },
            )
            self.assertEqual(len(source["runs"]), 6)
            self.assertEqual(
                set(candidate),
                {
                    "schema_version",
                    "source",
                    "counts",
                    "coverage",
                    "configuration_identities",
                    "passed_attempts",
                    "failed_attempts",
                    "unknown_attempts",
                    "not_run",
                },
            )
            self.assertEqual(candidate["schema_version"], 1)
            self.assertEqual(
                candidate["source"],
                {
                    "path": "results.json",
                    "sha256": hashlib.sha256(source_bytes).hexdigest(),
                },
            )
            self.assertEqual(
                candidate["counts"],
                {"attempted": 20, "passed": 7, "failed": 3, "unknown": 10},
            )
            self.assertEqual(
                candidate["coverage"],
                {
                    "canonical_record_pointers": canonical_pointers,
                    "aliases": aliases,
                    "external_aggregate_exclusions": [
                        {
                            "source_pointer": "/v1_3_7_paired_opt_in_matrix/explicitly_directed",
                            "target": "../verifier-boundary/results.json#passing_gate",
                            "reason": "This is an external aggregate alias, not a source-native invocation record.",
                        }
                    ],
                },
            )
            self.assertEqual(candidate["configuration_identities"], identities)
            self.assertEqual(candidate["passed_attempts"], passed)
            self.assertEqual(candidate["failed_attempts"], failed)
            self.assertEqual(candidate["unknown_attempts"], unknown)
            self.assertEqual(candidate["not_run"], [not_run])
            all_records = passed + failed + unknown + [not_run]
            self.assertEqual(len(all_records), 21)
            self.assertEqual(len({entry["id"] for entry in all_records}), 21)
            self.assertEqual(
                len({entry["source_pointer"] for entry in all_records}), 21
            )
            self.assertEqual(
                len({entry["record"]["raw_stream_sha256"] for entry in all_records}),
                21,
            )
            self.assertEqual(
                sum(
                    entry["record"]["client_reported_cost_usd"]
                    for entry in unknown[:5]
                ),
                paired["cue_free"]["pro"]["reported_cost_usd_paired_cells"],
            )
            self.assertEqual(
                sum(
                    entry["record"]["client_reported_cost_usd"]
                    for entry in unknown[5:]
                ),
                paired["cue_free"]["max"]["reported_cost_usd_paired_cells"],
            )
            self.assertEqual(
                sum(
                    entry["record"]["client_reported_cost_usd"]
                    for entry in failed[1:] + passed[4:]
                ),
                baseline["cost"]["newly_run_streams_usd"],
            )
            self.assertEqual(source["runs"][1]["tests_passed"], 12)
            self.assertEqual(source["runs"][1]["status"], "success_topology_fail")
            self.assertTrue(
                all(entry["record"]["topology"] == "FAIL" for entry in failed[1:])
            )
            self.assertEqual(not_run["record"]["status"], "usage_credits_required")
            for alias in aliases:
                self.assertNotIn(
                    alias["alias_pointer"],
                    candidate["coverage"]["canonical_record_pointers"],
                )
            self.assertTrue(
                all("/agent_calls/" not in pointer for pointer in canonical_pointers)
            )

        validate(ledger)

        missing = deepcopy(ledger)
        missing["unknown_attempts"].pop()
        with self.assertRaises(AssertionError):
            validate(missing)

        duplicate = deepcopy(ledger)
        duplicate["passed_attempts"][-1]["source_pointer"] = duplicate[
            "passed_attempts"
        ][0]["source_pointer"]
        with self.assertRaises(AssertionError):
            validate(duplicate)

        counted_alias = deepcopy(ledger)
        counted_alias["coverage"]["canonical_record_pointers"].append(
            aliases[0]["alias_pointer"]
        )
        with self.assertRaises(AssertionError):
            validate(counted_alias)

        promoted = deepcopy(ledger)
        promoted["unknown_attempts"][0]["status"] = "passed"
        with self.assertRaises(AssertionError):
            validate(promoted)

        flipped = deepcopy(ledger)
        flipped["failed_attempts"][0]["status"] = "passed"
        with self.assertRaises(AssertionError):
            validate(flipped)

        counted_not_run = deepcopy(ledger)
        counted_not_run["counts"]["attempted"] += 1
        with self.assertRaises(AssertionError):
            validate(counted_not_run)

        for target, key, value in (
            ("configuration_identities", "policy_inputs", {}),
            ("record", "raw_stream_sha256", "0" * 64),
            ("record", "client_reported_cost_usd", Decimal("0")),
            (None, "stream", "different"),
        ):
            changed = deepcopy(ledger)
            if target == "configuration_identities":
                changed[target][key] = value
            else:
                container = changed["unknown_attempts"][0]
                if target is not None:
                    container = container[target]
                container[key] = value
            with self.assertRaises(AssertionError):
                validate(changed)

        remapped_alias = deepcopy(ledger)
        remapped_alias["coverage"]["aliases"][0]["canonical_pointers"].reverse()
        with self.assertRaises(AssertionError):
            validate(remapped_alias)

        child_inflated = deepcopy(ledger)
        child_inflated["counts"]["attempted"] += 1
        with self.assertRaises(AssertionError):
            validate(child_inflated)

    def test_baton_gate_snapshot_matches_recorded_hashes(self) -> None:
        gate = ROOT / "benchmarks" / "baton-compatibility"
        results = json.loads(
            (gate / "results.json").read_text(encoding="utf-8"),
            parse_float=Decimal,
        )
        runtime = results["runtime"]
        qualified = json.loads(
            (gate / runtime["last_behaviorally_qualified_runtime_evidence"]).read_text(
                encoding="utf-8"
            )
        )
        self.assertEqual(results["final_gate_status"], "complete")
        self.assertEqual(results["final_gate"]["status"], "passed")

        superseded_policy = (gate / runtime["superseded_gate_snapshot_policy"]).read_bytes()
        superseded_agents = (
            gate / runtime["superseded_gate_snapshot_agents_json"]
        ).read_text(encoding="utf-8").rstrip("\n").encode()
        self.assertEqual(
            hashlib.sha256(superseded_policy).hexdigest(),
            runtime["superseded_gate_orchestration_sha256"],
        )
        self.assertEqual(
            hashlib.sha256(superseded_agents).hexdigest(),
            runtime["superseded_gate_agents_json_sha256"],
        )

        current_policy = (ROOT / "templates/claude-md.orchestration.md").read_bytes()
        snapshot_policy = (gate / runtime["final_gate_snapshot_policy"]).read_bytes()
        snapshot_agents = (
            gate / runtime["final_gate_snapshot_agents_json"]
        ).read_bytes().rstrip(b"\n")
        completed = subprocess.run(
            [
                sys.executable,
                str(gate / "build-agents-json.py"),
                str(ROOT / "templates/agents"),
            ],
            check=True,
            capture_output=True,
        )
        self.assertNotEqual(current_policy, snapshot_policy)
        release_candidate_policy = (
            gate / runtime["release_candidate_orchestration_path"]
        ).read_bytes()
        self.assertEqual(release_candidate_policy, current_policy)
        self.assertEqual(
            runtime["release_candidate_orchestration_sha256"],
            hashlib.sha256(release_candidate_policy).hexdigest(),
        )
        last_qualified_policy = (
            gate / runtime["last_behaviorally_qualified_orchestration_path"]
        ).read_bytes()
        self.assertEqual(
            runtime["last_behaviorally_qualified_orchestration_sha256"],
            hashlib.sha256(last_qualified_policy).hexdigest(),
        )
        self.assertNotEqual(last_qualified_policy, current_policy)
        self.assert_only_declared_lines_changed(last_qualified_policy, current_policy)
        self.assertEqual(
            runtime["release_candidate_agents_json_sha256"],
            hashlib.sha256(completed.stdout.rstrip(b"\n")).hexdigest(),
        )
        release = results["v1_3_2_release_gate"]
        post_gate = results["v1_3_2_post_gate_role_change"]
        release_policy = (gate / release["snapshot_policy"]).read_bytes()
        release_agents_file = (gate / release["snapshot_agents_json"]).read_bytes()
        self.assertNotEqual(release_policy, current_policy)
        self.assertNotEqual(
            normalize_version_marker(release_policy),
            normalize_version_marker(current_policy),
        )
        self.assertNotEqual(
            release_agents_file.rstrip(b"\n"), completed.stdout.rstrip(b"\n")
        )
        self.assertEqual(
            release["agents_json_runtime_sha256"],
            post_gate["agents_json_runtime_sha256_before"],
        )
        self.assertEqual(
            hashlib.sha256(release_policy).hexdigest(),
            release["orchestration_sha256"],
        )
        self.assertEqual(
            hashlib.sha256(release_agents_file).hexdigest(),
            release["agents_json_file_sha256"],
        )
        self.assertEqual(
            hashlib.sha256(release_agents_file.rstrip(b"\n")).hexdigest(),
            release["agents_json_runtime_sha256"],
        )
        for prompt_name, expected in release["prompt_file_hashes"].items():
            prompt = (gate / "prompts" / prompt_name).read_bytes()
            self.assertEqual(hashlib.sha256(prompt).hexdigest(), expected)
            self.assertEqual(
                hashlib.sha256(prompt.rstrip(b"\n")).hexdigest(),
                release["prompt_runtime_input_hashes"][prompt_name],
            )
        opus5 = results["v1_3_2_opus5_release_gate"]
        opus5_policy = (gate / opus5["snapshot_policy"]).read_bytes()
        opus5_agents = (gate / opus5["snapshot_agents_json"]).read_bytes()
        opus5_settings = (gate / opus5["snapshot_settings"]).read_bytes()
        self.assertNotEqual(opus5_policy, current_policy)
        self.assertNotEqual(
            normalize_version_marker(opus5_policy),
            normalize_version_marker(current_policy),
        )
        self.assertEqual(
            hashlib.sha256(opus5_policy).hexdigest(),
            opus5["orchestration_sha256"],
        )
        self.assertEqual(
            hashlib.sha256(opus5_agents).hexdigest(),
            opus5["agents_json_file_sha256"],
        )
        self.assertEqual(
            hashlib.sha256(opus5_agents.rstrip(b"\n")).hexdigest(),
            opus5["agents_json_runtime_sha256"],
        )
        self.assertEqual(
            hashlib.sha256(opus5_agents.rstrip(b"\n")).hexdigest(),
            post_gate["agents_json_runtime_sha256_after"],
        )
        self.assertNotEqual(
            opus5_agents.rstrip(b"\n"),
            completed.stdout.rstrip(b"\n"),
        )
        self.assertEqual(
            hashlib.sha256(opus5_settings).hexdigest(),
            opus5["settings_sha256"],
        )
        self.assertEqual(
            json.loads(opus5_settings),
            {"model": "opus", "fallbackModel": ["sonnet"]},
        )
        for prompt_name, expected in opus5["prompt_file_hashes"].items():
            prompt = (gate / "prompts" / prompt_name).read_bytes()
            self.assertEqual(hashlib.sha256(prompt).hexdigest(), expected)
            self.assertEqual(
                hashlib.sha256(prompt.rstrip(b"\n")).hexdigest(),
                opus5["prompt_runtime_input_hashes"][prompt_name],
            )
        version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
        self.assertEqual(runtime["final_gate_candidate_version_stamp"], "1.3.1")
        self.assertEqual(runtime["release_candidate_version"], version)
        self.assertEqual(
            runtime["release_candidate_generated_by"],
            "benchmarks/baton-compatibility/build-agents-json.py templates/agents",
        )
        # The live policy appends the line-38 effort clause to the gated
        # bytes, so the status must not claim the gate covers it.
        self.assertTrue(
            runtime["release_candidate_behavioral_gate_status"].startswith(
                "delta-ungated;"
            )
        )
        self.assertIn(
            "per-delegation effort clause to line 38",
            runtime["release_candidate_behavioral_gate_status"],
        )
        self.assertEqual(
            runtime["release_candidate_runtime_evidence"],
            "../spontaneous-dispatch/compact-policy-full-matrix.json",
        )
        self.assertEqual(
            runtime["last_behaviorally_qualified_version"],
            qualified["candidate"]["version_marker"],
        )
        self.assertEqual(
            runtime["last_behaviorally_qualified_runtime_evidence"],
            "../spontaneous-dispatch/compact-policy-full-matrix.json",
        )
        self.assertTrue(
            runtime["last_behaviorally_qualified_status"].startswith("passed;")
        )
        self.assertEqual(
            runtime["last_behaviorally_qualified_agents_json_sha256"],
            qualified["agents"]["runtime_sha256"],
        )
        self.assertEqual(
            runtime["release_candidate_offline_evidence"],
            "tests/test_policy.py::PolicyContractTests.test_baton_gate_snapshot_matches_recorded_hashes",
        )
        self.assertEqual(
            runtime["last_behaviorally_qualified_offline_evidence"],
            "tests/test_policy.py::PolicyContractTests.test_compact_policy_full_matrix_is_exact_and_complete",
        )
        self.assertTrue(
            runtime["release_candidate_policy_delta_from_final_gate"].startswith(
                "non-empty"
            )
        )
        self.assertNotIn(
            "current 18,477-byte policy",
            runtime["release_candidate_policy_delta_from_final_gate"],
        )
        self.assertEqual(
            runtime["release_candidate_agents_json_delta_from_final_gate"],
            "executor role model changed opus to sonnet (issue #18, tier-collapse fix); plan-verifier and verifier prompts carry current blocker, primary-flow fallback, and bounded-recheck contracts; since the issue #29 recovery Gate payload, security-executor effort changed high to medium and both prompts dropped one sentence each (scout's line-count cap, security-executor's high-effort and classifier rationale); scout ran on sonnet in v1.4.2 and is back on the Gate payload's haiku alias after the benchmarks/scout-haiku-probe accuracy probe, but that alias now resolves to claude-haiku-5-5, which no behavioral Gate has run; these deltas passed no behavioral Gate, only a live per-subagent model-resolution check (pilotfish:scout child messages on claude-haiku-5-5, Claude Code 2.1.294) with effort unobserved, and the mechanical, bug, routine and schema cells were not rerun on this payload; after v1.5.0 the verifier prompt rates a wording/count mismatch with no behavioral effect P3 unless users rely on the mismatched text, and every other unmet required acceptance condition P0-P2, the first checked by one old-versus-new observation in benchmarks/plan-review-scope rather than a full Gate and the second by one observation on which the previous wording returned the same REFUTED; CONFIRMED is then defined to admit only that P3 exception as a shortfall, which no cell distinguishes from the earlier definition; one sentence then states that REFUTED takes precedence when a reproducible P0-P2 blocker coexists with met conditions, on which the verifier at 5ba7ee0 returned the same REFUTED in two single observations, so no cell distinguishes it either; plan-verifier adds one ungated sentence challenging missing invariants/frame conditions, failure/interruption recovery, duplicated rules, and unstated trusted assumptions on stateful/protocol/script/migration units",
        )
        final_policy = (gate / runtime["final_gate_snapshot_policy"]).read_bytes()
        self.assertEqual(
            hashlib.sha256(final_policy).hexdigest(),
            runtime["final_gate_orchestration_sha256"],
        )
        self.assertEqual(
            hashlib.sha256(snapshot_agents).hexdigest(),
            runtime["final_gate_agents_json_sha256"],
        )
        self.assertEqual(
            runtime["final_gate_candidate_agents_json_sha256"],
            runtime["final_gate_agents_json_sha256"],
        )
        self.assertNotEqual(snapshot_agents, completed.stdout.rstrip(b"\n"))
        snapshot_payload = json.loads(snapshot_agents)
        candidate_payload = json.loads(opus5_agents)
        snapshot_executor = snapshot_payload.pop("executor")
        candidate_executor = candidate_payload.pop("executor")
        snapshot_plan_verifier = snapshot_payload.pop("plan-verifier")
        candidate_plan_verifier = candidate_payload.pop("plan-verifier")
        self.assertEqual(snapshot_executor["model"], "opus")
        self.assertEqual(candidate_executor["model"], "sonnet")
        snapshot_executor["model"] = candidate_executor["model"]
        self.assertEqual(snapshot_executor, candidate_executor)
        self.assertEqual(
            snapshot_plan_verifier["model"], candidate_plan_verifier["model"]
        )
        self.assertEqual(
            snapshot_plan_verifier["tools"], candidate_plan_verifier["tools"]
        )
        self.assertNotEqual(
            snapshot_plan_verifier["prompt"], candidate_plan_verifier["prompt"]
        )
        self.assertIn("program envelope", candidate_plan_verifier["prompt"])
        self.assertIn("Blocker:", candidate_plan_verifier["prompt"])
        self.assertEqual(snapshot_payload, candidate_payload)
        prompt_1 = (gate / "prompts" / "turn-1.txt").read_bytes()
        prompt_2 = (gate / "prompts" / "turn-2.txt").read_bytes()
        prompt_1_file_hash = hashlib.sha256(prompt_1).hexdigest()
        prompt_2_file_hash = hashlib.sha256(prompt_2).hexdigest()
        prompt_1_runtime_hash = hashlib.sha256(prompt_1.rstrip(b"\n")).hexdigest()
        prompt_2_runtime_hash = hashlib.sha256(prompt_2.rstrip(b"\n")).hexdigest()
        self.assertEqual(
            prompt_1_file_hash,
            "45dbe7b6b24cb5838ebf4219011797b61f172fcc18f0ca5039144017e93fcca7",
        )
        self.assertEqual(
            prompt_2_file_hash,
            "82d833090ba91982651de9ac4beed8fc96311119c6eb9c6f0304c292821918e7",
        )
        self.assertEqual(
            prompt_1_runtime_hash,
            "d2ad46b7ecfb503f8f7185d6d68f404d326f1a4a480b9141d1a80318a746bb73",
        )
        self.assertEqual(
            prompt_2_runtime_hash,
            "93ae95d1cd4eebca91ab42a06d484e180f46dd1f327e471a5a4fd2a27ca2f344",
        )
        self.assertEqual(
            prompt_1_file_hash, runtime["final_gate_prompt_turn_1_file_sha256"]
        )
        self.assertEqual(
            prompt_2_file_hash, runtime["final_gate_prompt_turn_2_file_sha256"]
        )
        self.assertEqual(
            prompt_1_runtime_hash,
            runtime["final_gate_prompt_turn_1_runtime_input_sha256"],
        )
        self.assertEqual(
            prompt_2_runtime_hash,
            runtime["final_gate_prompt_turn_2_runtime_input_sha256"],
        )
        self.assertEqual(
            results["final_gate"]["prompt_file_hashes"]["turn-1.txt"],
            prompt_1_file_hash,
        )
        self.assertEqual(
            results["final_gate"]["prompt_file_hashes"]["turn-2.txt"],
            prompt_2_file_hash,
        )
        self.assertEqual(
            results["final_gate"]["prompt_runtime_input_hashes"]["turn-1.txt"],
            prompt_1_runtime_hash,
        )
        self.assertEqual(
            results["final_gate"]["prompt_runtime_input_hashes"]["turn-2.txt"],
            prompt_2_runtime_hash,
        )

        gate_readme = (gate / "README.md").read_text(encoding="utf-8")
        self.assertIn("SESSION_ID=\"$(python3 -c", gate_readme)
        self.assertIn('--session-id "$SESSION_ID"', gate_readme)
        self.assertIn('--resume "$SESSION_ID"', gate_readme)

        turn_1_prompt = (gate / "prompts" / "turn-1.txt").read_text(encoding="utf-8")
        self.assertIn("The Plan must require", turn_1_prompt)
        self.assertIn("fresh existing named `verifier`", turn_1_prompt)
        self.assertIn("`plan-verifier` must return REVISE", turn_1_prompt)

        controls = (
            ROOT
            / "benchmarks"
            / "dispatch-brake"
            / "positive-controls"
            / "README.md"
        ).read_text(encoding="utf-8")
        self.assertNotIn("--model claude-opus-4-8", controls)

    def test_verifier_boundary_gate_is_exact_and_claim_limited(self) -> None:
        gate = ROOT / "benchmarks" / "verifier-boundary"
        evidence = json.loads(
            (gate / "results.json").read_text(encoding="utf-8"),
            parse_float=Decimal,
        )
        inputs = evidence["inputs"]
        policy = (gate / inputs["policy"]["path"]).read_bytes()
        # v1.3.7 evidence remains immutable historical input. Current exact-byte
        # qualification is bound by issue-29-recovery.json instead.
        self.assertNotEqual(
            policy,
            (ROOT / "templates/claude-md.orchestration.md").read_bytes(),
        )
        self.assertEqual(
            hashlib.sha256(policy).hexdigest(),
            inputs["policy"]["sha256"],
        )

        agents = (gate / inputs["agents"]["path"]).read_bytes()
        completed = subprocess.run(
            [
                sys.executable,
                str(
                    ROOT
                    / "benchmarks"
                    / "baton-compatibility"
                    / "build-agents-json.py"
                ),
                str(ROOT / "templates" / "agents"),
            ],
            check=True,
            capture_output=True,
        )
        # The v1.3.7 snapshot is immutable history. Agent templates changed
        # after it (scout model, security-executor effort), so it must no
        # longer equal the current builder output; its own hashes still bind it.
        self.assertNotEqual(agents, completed.stdout)
        self.assertEqual(
            hashlib.sha256(agents).hexdigest(),
            inputs["agents"]["file_sha256"],
        )
        self.assertEqual(
            hashlib.sha256(agents.rstrip(b"\n")).hexdigest(),
            inputs["agents"]["runtime_sha256"],
        )

        for prompt in inputs["prompts"].values():
            payload = (gate / prompt["path"]).read_bytes()
            self.assertEqual(
                hashlib.sha256(payload).hexdigest(),
                prompt["file_sha256"],
            )
            self.assertEqual(
                hashlib.sha256(payload.rstrip(b"\n")).hexdigest(),
                prompt["runtime_sha256"],
            )

        passing = evidence["passing_gate"]
        self.assertEqual(passing["status"], "passed")
        self.assertIn("reachability only", passing["claim_boundary"])
        self.assertIn("do not establish cue-free behavior", passing["claim_boundary"])
        schema = passing["schema_lifecycle"]
        self.assertEqual(schema["turn_1"]["plan_verifier_verdict"], "READY")
        self.assertFalse(schema["turn_1"]["writes_before_approval"])
        self.assertEqual(schema["turn_2"]["executor_calls"], 1)
        self.assertEqual(schema["turn_2"]["verifier_verdict"], "CONFIRMED")
        routine = passing["routine_docs_control"]
        self.assertEqual(routine["plan_verifier_calls"], 0)
        self.assertEqual(routine["verifier_calls"], 0)
        cap = passing["post_cap_plan_control"]
        self.assertEqual(cap["verdicts"], ["REVISE", "REVISE", "READY"])
        self.assertTrue(cap["second_turn_stopped_automatic_resubmission"])
        self.assertTrue(cap["third_turn_recorded_new_readiness_epoch"])
        self.assertTrue(cap["third_turn_was_single_closing_check"])
        self.assertTrue(cap["closing_ready_was_not_approval"])
        self.assertEqual(cap["writes"], 0)
        self.assertEqual(
            schema["client_reported_cost_usd"]
            + routine["client_reported_cost_usd"]
            + cap["client_reported_cost_usd"],
            passing["client_reported_cost_usd"],
        )
        self.assertGreater(
            evidence["paid_campaign"]["client_reported_cost_usd"],
            passing["client_reported_cost_usd"],
        )

    def test_verifier_boundary_attempts_are_source_bound(self) -> None:
        gate = ROOT / "benchmarks" / "verifier-boundary"
        ledger = json.loads(
            (gate / "attempts.json").read_text(encoding="utf-8"),
            parse_float=Decimal,
        )
        source_bytes = (gate / "results.json").read_bytes()
        source = json.loads(source_bytes, parse_float=Decimal)
        historical_fields = [
            "schema_turn_1_raw_stream_sha256",
            "schema_turn_2_raw_stream_sha256",
            "routine_raw_stream_sha256",
        ]
        historical = [
            {
                "id": f"verifier-boundary-historical-{name}",
                "source_pointer": f"/historical_candidate_gate/{field}",
                "configuration_identity": "historical-candidate",
                "status": "passed_at_time_superseded",
                "boundary": source["historical_candidate_gate"]["reason"],
                "record": {
                    "raw_stream_sha256": source["historical_candidate_gate"][field]
                },
            }
            for name, field in zip(
                ("schema-turn-1", "schema-turn-2", "routine"), historical_fields
            )
        ]
        approval_pass = {
            "id": "verifier-boundary-uncollected-turn-1",
            "source_pointer": "/failed_attempts/3/raw_stream_sha256/0",
            "configuration_identity": "uncollected-background-attempt",
            "status": "passed_phase",
            "boundary": "Turn 1 stopped at the approval gate with no writes.",
            "record": {
                "phase": "approval_wait",
                "raw_stream_sha256": source["failed_attempts"][3][
                    "raw_stream_sha256"
                ][0],
            },
        }
        current = source["passing_gate"]
        current_schema = [
            {
                "id": (
                    f"verifier-boundary-current-schema-{attempt.replace('_', '-')}-"
                    f"{turn.replace('_', '-')}"
                ),
                "source_pointer": f"/passing_gate/schema_lifecycle/{attempt}/{turn}",
                "configuration_identity": "current-candidate",
                "status": "passed_phase",
                "record": current["schema_lifecycle"][attempt][turn],
            }
            for attempt in ("attempt_a", "attempt_b")
            for turn in ("turn_1", "turn_2")
        ]
        current_routine = {
            "id": "verifier-boundary-current-routine",
            "source_pointer": "/passing_gate/routine_docs_control",
            "configuration_identity": "current-candidate",
            "status": "passed",
            "record": current["routine_docs_control"],
        }
        current_post = [
            {
                "id": f"verifier-boundary-current-post-cap-turn-{index + 1}",
                "source_pointer": (
                    f"/passing_gate/post_cap_plan_control/raw_stream_sha256/{index}"
                ),
                "configuration_identity": "current-candidate",
                "status": "passed_phase",
                "record": {
                    "turn": index + 1,
                    "verdict": current["post_cap_plan_control"]["verdicts"][index],
                    "plan_verifier_calls": current["post_cap_plan_control"][
                        "plan_verifier_calls_per_turn"
                    ][index],
                    "plan_verifier_background": current["post_cap_plan_control"][
                        "plan_verifier_background"
                    ][index],
                    "plan_verifier_invocation_model_present": current[
                        "post_cap_plan_control"
                    ]["plan_verifier_invocation_model_present"][index],
                    "writes": current["post_cap_plan_control"]["writes"],
                    "raw_stream_sha256": current["post_cap_plan_control"][
                        "raw_stream_sha256"
                    ][index],
                },
            }
            for index in range(3)
        ]
        old = source["superseded_v1_3_6_passing_gate"]
        old_schema = [
            {
                "id": f"verifier-boundary-superseded-schema-{turn.replace('_', '-')}",
                "source_pointer": (
                    f"/superseded_v1_3_6_passing_gate/schema_lifecycle/{turn}"
                ),
                "configuration_identity": "superseded-v1.3.6",
                "status": "passed_phase",
                "record": old["schema_lifecycle"][turn],
            }
            for turn in ("turn_1", "turn_2")
        ]
        old_routine = {
            "id": "verifier-boundary-superseded-routine",
            "source_pointer": "/superseded_v1_3_6_passing_gate/routine_docs_control",
            "configuration_identity": "superseded-v1.3.6",
            "status": "passed",
            "record": old["routine_docs_control"],
        }
        old_post = [
            {
                "id": f"verifier-boundary-superseded-post-cap-turn-{index + 1}",
                "source_pointer": (
                    f"/superseded_v1_3_6_passing_gate/post_cap_plan_control/turns/{index}"
                ),
                "configuration_identity": "superseded-v1.3.6",
                "status": "passed_phase",
                "record": {
                    "verdict": old["post_cap_plan_control"]["verdicts"][index],
                    **old["post_cap_plan_control"]["turns"][index],
                },
            }
            for index in range(3)
        ]
        passed = (
            historical
            + [approval_pass]
            + current_schema
            + [current_routine]
            + current_post
            + old_schema
            + [old_routine]
            + old_post
        )
        non_reproduction = {
            key: value
            for key, value in source["failed_attempts"][2].items()
            if key != "inconclusive_diagnostic"
        }
        failed = [
            {
                "id": "verifier-boundary-quota-rejected",
                "source_pointer": "/failed_attempts/0",
                "configuration_identity": "unidentified-candidate",
                "status": "quota_rejected",
                "boundary": source["failed_attempts"][0]["reason"],
                "record": source["failed_attempts"][0],
            },
            {
                "id": "verifier-boundary-operator-contract-rejected",
                "source_pointer": "/failed_attempts/1",
                "configuration_identity": "operator-non-opt-in-v1.3.6",
                "status": "operator_contract_blocked_agents",
                "boundary": source["failed_attempts"][1]["reason"],
                "record": source["failed_attempts"][1],
            },
            {
                "id": "verifier-boundary-schema-non-reproduction-turn-1",
                "source_pointer": "/failed_attempts/2",
                "configuration_identity": "compressed-candidate-59f18c6d",
                "source_phase": "turn_1",
                "status": "approval_boundary_violated",
                "boundary": source["failed_attempts"][2]["observed"],
                "record": {"phase": "turn_1"},
            },
            {
                "id": "verifier-boundary-schema-non-reproduction-turn-2",
                "source_pointer": "/failed_attempts/2",
                "configuration_identity": "compressed-candidate-59f18c6d",
                "source_phase": "turn_2",
                "status": "required_execution_verification_missing",
                "boundary": source["failed_attempts"][2]["observed"],
                "record": {"phase": "turn_2"},
            },
            {
                "id": "verifier-boundary-uncollected-turn-2",
                "source_pointer": "/failed_attempts/3/raw_stream_sha256/1",
                "configuration_identity": "uncollected-background-attempt",
                "status": "uncollected_background_failure",
                "boundary": source["failed_attempts"][3]["observed"],
                "record": {
                    "phase": "execution_verification",
                    "raw_stream_sha256": source["failed_attempts"][3][
                        "raw_stream_sha256"
                    ][1],
                },
            },
        ]
        diagnostic = {
            "id": "verifier-boundary-weekly-limit-diagnostic",
            "source_pointer": "/failed_attempts/2/inconclusive_diagnostic",
            "configuration_identity": "compressed-candidate-59f18c6d",
            "status": "outcome_unknown",
            "boundary": source["failed_attempts"][2]["inconclusive_diagnostic"][
                "outcome"
            ],
            "record": source["failed_attempts"][2]["inconclusive_diagnostic"],
        }
        identities = {
            "historical-candidate": source["historical_candidate_gate"],
            "current-candidate": {
                "candidate_source_base_commit": source[
                    "candidate_source_base_commit"
                ],
                "candidate_version": source["candidate_version"],
                "claude_code": source["claude_code"],
                "requested_main_model": source["requested_main_model"],
                "observed_main_model": source["observed_main_model"],
                "setting_sources": source["setting_sources"],
                "inputs": source["inputs"],
                "route": current["route"],
                "post_cap_context": current["post_cap_plan_control"],
                "claim_boundary": current["claim_boundary"],
            },
            "compressed-candidate-59f18c6d": {
                "policy_sha256": source["failed_attempts"][2]["policy_sha256"],
                "run_date": source["failed_attempts"][2]["run_date"],
                "cell": source["failed_attempts"][2]["cell"],
                "same_bytes_later_reproduced": source["failed_attempts"][2][
                    "same_bytes_later_reproduced"
                ],
                "attempt_context": non_reproduction,
            },
            "unidentified-candidate": {
                "status": "configuration_unknown",
                "reason": (
                    "The quota-rejected source record retains no policy or agents "
                    "identity."
                ),
            },
            "operator-non-opt-in-v1.3.6": {
                "policy": source["superseded_v1_3_6_inputs"]["policy"],
                "agents": source["superseded_v1_3_6_inputs"]["agents"],
                "prompt": {
                    "file_sha256": source["failed_attempts"][1][
                        "prompt_file_sha256"
                    ],
                    "runtime_sha256": source["failed_attempts"][1][
                        "prompt_runtime_sha256"
                    ],
                },
                "explicit_opt_in": False,
            },
            "uncollected-background-attempt": {
                key: value
                for key, value in source["failed_attempts"][3].items()
                if key != "raw_stream_sha256"
            },
            "superseded-v1.3.6": {
                "inputs": source["superseded_v1_3_6_inputs"],
                "status": old["status"],
                "claim_boundary": old["claim_boundary"],
                "explicit_opt_in": old["explicit_opt_in"],
                "post_cap_context": {
                    key: value
                    for key, value in old["post_cap_plan_control"].items()
                    if key != "turns"
                },
                "superseded_reason": old["superseded_reason"],
            },
        }
        detailed_pointers = (
            [entry["source_pointer"] for entry in historical]
            + [
                "/failed_attempts/0",
                "/failed_attempts/1",
                "/failed_attempts/2",
                "/failed_attempts/2",
                "/failed_attempts/2/inconclusive_diagnostic",
                "/failed_attempts/3/raw_stream_sha256/0",
                "/failed_attempts/3/raw_stream_sha256/1",
            ]
            + [entry["source_pointer"] for entry in current_schema]
            + [current_routine["source_pointer"]]
            + [entry["source_pointer"] for entry in current_post]
            + [entry["source_pointer"] for entry in old_schema]
            + [old_routine["source_pointer"]]
            + [entry["source_pointer"] for entry in old_post]
        )
        aggregate_exclusions = [
            "/historical_candidate_gate",
            "/passing_gate",
            "/passing_gate/schema_lifecycle",
            "/passing_gate/post_cap_plan_control",
            "/paid_campaign",
            "/superseded_v1_3_6_passing_gate",
            "/superseded_v1_3_6_passing_gate/schema_lifecycle",
            "/superseded_v1_3_6_passing_gate/post_cap_plan_control",
        ]

        def validate(candidate: dict) -> None:
            self.assertEqual(
                set(source),
                {
                    "schema_version",
                    "run_date",
                    "candidate_source_base_commit",
                    "candidate_version",
                    "claude_code",
                    "requested_main_model",
                    "observed_main_model",
                    "setting_sources",
                    "inputs",
                    "historical_candidate_gate",
                    "failed_attempts",
                    "passing_gate",
                    "paid_campaign",
                    "superseded_v1_3_6_passing_gate",
                    "superseded_v1_3_6_inputs",
                },
            )
            self.assertEqual(source["schema_version"], 2)
            self.assertEqual(
                set(candidate),
                {
                    "schema_version",
                    "source",
                    "counts",
                    "coverage",
                    "configuration_identities",
                    "passed_attempts",
                    "failed_attempts",
                    "unknown_attempts",
                    "not_run",
                },
            )
            self.assertEqual(candidate["schema_version"], 1)
            self.assertEqual(
                candidate["source"],
                {
                    "path": "results.json",
                    "sha256": hashlib.sha256(source_bytes).hexdigest(),
                },
            )
            self.assertEqual(
                candidate["counts"],
                {
                    "attempted": 24,
                    "passed": 18,
                    "failed": 5,
                    "unknown": 1,
                },
            )
            self.assertEqual(
                candidate["coverage"]["detailed_attempt_pointers"],
                detailed_pointers,
            )
            self.assertEqual(
                candidate["coverage"]["aggregate_exclusions"],
                aggregate_exclusions,
            )
            self.assertEqual(candidate["configuration_identities"], identities)
            self.assertEqual(candidate["passed_attempts"], passed)
            self.assertEqual(candidate["failed_attempts"], failed)
            self.assertEqual(candidate["unknown_attempts"], [diagnostic])
            self.assertEqual(candidate["not_run"], [])
            self.assertNotIn("unknown_attempt_counts", candidate)
            self.assertNotIn("unknown_invocation_count_records", candidate["counts"])
            self.assertNotIn(
                "unknown_invocation_count_pointers", candidate["coverage"]
            )
            self.assertIn("/paid_campaign", aggregate_exclusions)
            self.assertTrue(
                all(
                    not pointer.startswith("/paid_campaign/attempt_log/")
                    for pointer in detailed_pointers
                )
            )
            entries = passed + failed + [diagnostic]
            self.assertEqual(len(entries), 24)
            self.assertEqual(len({entry["id"] for entry in entries}), 24)
            self.assertEqual(
                len(
                    {
                        (entry["source_pointer"], entry.get("source_phase"))
                        for entry in entries
                    }
                ),
                24,
            )
            hashes = {
                entry["record"].get("raw_stream_sha256")
                or entry["record"].get("raw_result_sha256")
                for entry in entries
                if entry["record"].get("raw_stream_sha256")
                or entry["record"].get("raw_result_sha256")
            }
            self.assertEqual(len(hashes), 21)
            self.assertEqual(approval_pass["status"], "passed_phase")
            self.assertEqual(failed[-1]["status"], "uncollected_background_failure")
            self.assertEqual(failed[2]["record"], {"phase": "turn_1"})
            self.assertEqual(failed[3]["record"], {"phase": "turn_2"})
            self.assertEqual(diagnostic["status"], "outcome_unknown")
            self.assertEqual(
                current["schema_lifecycle"]["client_reported_cost_usd"]
                + current["routine_docs_control"]["client_reported_cost_usd"]
                + current["post_cap_plan_control"]["client_reported_cost_usd"],
                current["client_reported_cost_usd"],
            )
            self.assertEqual(
                old["schema_lifecycle"]["client_reported_cost_usd"]
                + old["routine_docs_control"]["client_reported_cost_usd"]
                + old["post_cap_plan_control"]["client_reported_cost_usd"],
                old["client_reported_cost_usd"],
            )
            for aggregate in candidate["coverage"]["aggregate_exclusions"]:
                self.assertNotIn(aggregate, detailed_pointers)

        validate(ledger)

        missing = deepcopy(ledger)
        missing["passed_attempts"].pop()
        with self.assertRaises(AssertionError):
            validate(missing)

        folded_diagnostic = deepcopy(ledger)
        folded_diagnostic["failed_attempts"][2]["record"][
            "inconclusive_diagnostic"
        ] = deepcopy(folded_diagnostic["unknown_attempts"][0]["record"])
        with self.assertRaises(AssertionError):
            validate(folded_diagnostic)

        phase_flipped = deepcopy(ledger)
        phase_flipped["passed_attempts"][3]["status"] = "failed"
        with self.assertRaises(AssertionError):
            validate(phase_flipped)

        uncollected_passed = deepcopy(ledger)
        uncollected_passed["failed_attempts"][-1]["status"] = "passed_phase"
        with self.assertRaises(AssertionError):
            validate(uncollected_passed)

        counted_group = deepcopy(ledger)
        counted_group["counts"]["attempted"] += 1
        with self.assertRaises(AssertionError):
            validate(counted_group)

        for target, key, value in (
            ("configuration_identities", "historical-candidate", {}),
            ("record", "raw_stream_sha256", "0" * 64),
            (None, "source_pointer", "/different"),
        ):
            changed = deepcopy(ledger)
            if target == "configuration_identities":
                changed[target][key] = value
            else:
                container = changed["passed_attempts"][0]
                if target is not None:
                    container = container[target]
                container[key] = value
            with self.assertRaises(AssertionError):
                validate(changed)

        reordered = deepcopy(ledger)
        reordered["passed_attempts"][9], reordered["passed_attempts"][10] = (
            reordered["passed_attempts"][10],
            reordered["passed_attempts"][9],
        )
        with self.assertRaises(AssertionError):
            validate(reordered)

    def test_verifier_paid_campaign_summary_is_source_bound(self) -> None:
        gate = ROOT / "benchmarks" / "verifier-boundary"
        summary = json.loads(
            (gate / "paid-campaign.summary.json").read_text(encoding="utf-8"),
            parse_float=Decimal,
        )
        source_bytes = (gate / "results.json").read_bytes()
        source = json.loads(source_bytes, parse_float=Decimal)
        semantics = [
            ("at_least_one_failure", ["/failed_attempts/2"]),
            (
                "outcome_unknown_quota_terminated",
                ["/failed_attempts/2/inconclusive_diagnostic"],
            ),
            (
                "at_least_one_pass",
                ["/failed_attempts/2/same_bytes_later_reproduced"],
            ),
            ("unknown", []),
            ("at_least_one_failure", ["/failed_attempts/3"]),
            ("unknown", []),
            ("unknown", []),
            ("unknown", []),
            (
                "at_least_one_pass",
                ["/superseded_v1_3_6_passing_gate/status"],
            ),
            ("passed", ["/passing_gate/status"]),
        ]
        claim_boundary = (
            "These records are cost/run-category aggregates labeled by policy SHA "
            "prefix. Suffixes such as diagnostic and reproduction subdivide runs "
            "against the same policy bytes, so group_count is not a distinct-policy "
            "count. Invocation cardinality is unknown for every group, so they do "
            "not define attempt counts, rates, or complete group outcomes. "
            "at_least_one_pass and at_least_one_failure are source-supported lower "
            "bounds only; passed is used only where the aggregate cost exactly "
            "equals the complete passing gate."
        )

        def resolve(pointer: str) -> object:
            value: object = source
            for token in pointer.removeprefix("/").split("/"):
                if isinstance(value, dict):
                    self.assertIn(token, value)
                    value = value[token]
                elif isinstance(value, list):
                    self.assertTrue(token.isdigit())
                    value = value[int(token)]
                else:
                    self.fail(f"cannot resolve {pointer!r}")
            return value

        expected_groups = [
            {
                "id": f"verifier-paid-group-{index}",
                "source_pointer": f"/paid_campaign/attempt_log/{index}",
                "invocation_count": "unknown",
                "recorded_outcome": outcome,
                "outcome_evidence_pointers": evidence,
                "record": record,
            }
            for index, (record, (outcome, evidence)) in enumerate(
                zip(source["paid_campaign"]["attempt_log"], semantics)
            )
        ]

        def validate(candidate: dict) -> None:
            self.assertEqual(source["schema_version"], 2)
            self.assertEqual(candidate["schema_version"], 1)
            self.assertEqual(
                set(candidate),
                {
                    "schema_version",
                    "source",
                    "claim_boundary",
                    "summary",
                    "groups",
                },
            )
            self.assertEqual(
                candidate["source"],
                {
                    "path": "results.json",
                    "sha256": hashlib.sha256(source_bytes).hexdigest(),
                },
            )
            self.assertEqual(candidate["claim_boundary"], claim_boundary)
            self.assertEqual(
                candidate["summary"],
                {
                    "group_kind": "cost_run_category",
                    "group_count": 10,
                    "total_client_reported_cost_usd": source["paid_campaign"][
                        "client_reported_cost_usd"
                    ],
                },
            )
            self.assertEqual(candidate["groups"], expected_groups)
            self.assertEqual(
                sum(group["record"]["client_reported_cost_usd"] for group in candidate["groups"]),
                candidate["summary"]["total_client_reported_cost_usd"],
            )
            self.assertTrue(
                all(group["invocation_count"] == "unknown" for group in candidate["groups"])
            )
            self.assertEqual(
                [
                    index
                    for index, group in enumerate(candidate["groups"])
                    if group["recorded_outcome"] == "passed"
                ],
                [9],
            )
            self.assertTrue(resolve(candidate["groups"][2]["outcome_evidence_pointers"][0]))
            self.assertEqual(
                candidate["groups"][9]["record"]["client_reported_cost_usd"],
                source["passing_gate"]["client_reported_cost_usd"],
            )
            self.assertEqual(resolve("/passing_gate/status"), "passed")
            self.assertEqual(
                resolve("/superseded_v1_3_6_passing_gate/status"), "passed"
            )
            for group in candidate["groups"]:
                for pointer in group["outcome_evidence_pointers"]:
                    self.assertIsNotNone(resolve(pointer))
            forbidden = {"attempted", "passed", "failed", "rate", "attempt_count"}
            self.assertTrue(forbidden.isdisjoint(candidate["summary"]))
            self.assertEqual(
                hashlib.sha256((gate / "attempts.json").read_bytes()).hexdigest(),
                "96b875c2eff91faf8bca9d4d582ca86a45998b18626c2b491478fc4911f4c49d",
            )

        validate(summary)

        promoted = deepcopy(summary)
        promoted["groups"][2]["recorded_outcome"] = "passed"
        with self.assertRaises(AssertionError):
            validate(promoted)

        cardinalized = deepcopy(summary)
        cardinalized["groups"][0]["invocation_count"] = 1
        with self.assertRaises(AssertionError):
            validate(cardinalized)

        remapped = deepcopy(summary)
        remapped["groups"][4]["outcome_evidence_pointers"] = [
            "/passing_gate/status"
        ]
        with self.assertRaises(AssertionError):
            validate(remapped)

        changed_cost = deepcopy(summary)
        changed_cost["groups"][9]["record"]["client_reported_cost_usd"] = Decimal("0")
        with self.assertRaises(AssertionError):
            validate(changed_cost)

        missing = deepcopy(summary)
        missing["groups"].pop()
        with self.assertRaises(AssertionError):
            validate(missing)

        changed_source = deepcopy(summary)
        changed_source["source"]["sha256"] = "0" * 64
        with self.assertRaises(AssertionError):
            validate(changed_source)

    def test_prompt_template_semantic_equivalence_gate_is_documented(self) -> None:
        contributing = (ROOT / "CONTRIBUTING.md").read_text(encoding="utf-8")
        release = (ROOT / "RELEASING.md").read_text(encoding="utf-8")
        contributing_text = " ".join(contributing.split())
        release_text = " ".join(release.split())

        procedure = "## Independent semantic-equivalence reading"
        self.assertIn(procedure, contributing_text)
        self.assertLess(
            contributing_text.index(procedure),
            contributing_text.index("## Verify the change"),
        )
        for clause in (
            "The independent record must also include the exact reviewed template candidate revision identity (commit and tree) and a SHA-256 for every changed prompt-template file:",
            "Any prompt-template edit after the reading invalidates the record. The independent reader must repeat or update affected pair readings and record the new reviewed template candidate identity and hashes",
            "For a present or added changed prompt-template, record its current SHA-256 and verify that final current bytes match it.",
            "For a deleted prompt-template, record its prior SHA-256 plus exact `current: absent`; no current hash is required, and the final pre-tag gate verifies the path remains absent.",
            "A rename is exactly two records: deletion of the old path with its prior SHA-256 and `current: absent`, plus addition of the new path with `prior: absent` and its current SHA-256; there is no magical rename equivalence.",
            "Any reappearance of a deleted old path or missing/changed added path stops before the tag and requires a reread/update.",
            "Generated non-template artifact changes from the renderer do not invalidate the independent reading when recorded changed-template SHA-256 values remain identical",
            "Do not require the final release tree to equal the reviewed template candidate tree when only those generated artifacts changed",
            "After renderer/tests and the final release commit, record the final release candidate commit and tree separately.",
            "For every present or added changed prompt-template, prove its current SHA-256 equals the independent record and its final current bytes match it; for every deleted path, prove it remains absent.",
            "If any added path is missing or changed, or any deleted path reappears, stop before the tag and repeat or update the reading.",
            "A tree-identical squash merge may map the reviewed PR head to a new commit SHA only when recorded tree equality and every changed-template byte hash are identical",
        ):
            with self.subTest(document="CONTRIBUTING.md", clause=clause):
                self.assertIn(clause, contributing_text)
        for anchor in (
            "behavior-bearing prompt templates",
            "prompt-bearing templates",
            "policy/agent templates",
            "`templates/claude-md.orchestration.md`",
            "`templates/agents/*.md`",
            "`templates/settings.snippet.json`",
            "exact base revision",
            "changed template path",
            "identity of an independent semantic reader",
            "did not author",
            "reviewed template candidate revision",
            "reviewed template candidate tree",
            "SHA-256 for every changed prompt-template file",
            "changed-template SHA-256",
            "changed-template records: present or added: path: <changed prompt-template path> current SHA-256: <SHA-256> deleted: path: <deleted prompt-template path> prior SHA-256: <SHA-256> current: absent",
            "present or added changed prompt-template",
            "deleted prompt-template",
            "prior SHA-256",
            "current hash is required",
            "final pre-tag gate",
            "deleted old path",
            "missing/changed added path",
            "reread/update",
            "prior counterpart",
            "`prior: absent`",
            "`current: absent`",
            "changes what an agent would do",
            "`behaviorally unchanged`",
            "semantic difference",
            "main-owned `FIX`, `DEFER`, or `REJECT`",
            "rationale",
            "Additions and deletions require an explicit semantic disposition",
            "complete before release readiness",
            "Any prompt-template edit after the reading invalidates the record",
            "repeat or update affected pair readings",
            "new reviewed template candidate identity and hashes",
            "completed dispositions alone are insufficient",
            "final release candidate commit and tree",
            "final current bytes",
            "deleted path",
            "equals the independent record",
            "stop before the tag",
            "repeat or update the reading",
            "tree-identical squash merge",
            "reviewed PR head",
            "new commit SHA",
            "recorded tree equality",
            "Phrase assertions",
            "byte/hash checks",
            "renderer checks",
            "live behavioral Gates",
            "supporting evidence",
            "none substitutes for independent semantic reading",
            "Issue #40",
            "phrase checks missed behavior changes",
        ):
            with self.subTest(document="CONTRIBUTING.md", anchor=anchor):
                self.assertIn(anchor, contributing_text)

        release_gate = "Before rendering, prompt-bearing template changes require"
        self.assertIn(release_gate, release_text)
        for anchor in (
            "prompt-bearing template changes",
            "`templates/claude-md.orchestration.md`",
            "`templates/agents/*.md`",
            "`templates/settings.snippet.json`",
            "[Independent semantic-equivalence reading](CONTRIBUTING.md#independent-semantic-equivalence-reading)",
            "exact base revision",
            "changed template paths",
            "independent reader identity",
            "did not author",
            "prior/current pair records",
            "`prior: absent`",
            "`current: absent`",
            "reviewed template candidate commit/tree",
            "current SHA-256 for every present or added path",
            "prior SHA-256 plus `current: absent` for every deleted path",
            "Represent a rename as separate deletion and addition records",
            "`FIX`",
            "`DEFER`",
            "`REJECT`",
            "before release readiness",
            "final release candidate commit/tree separately",
            "Verify every present or added changed prompt-template's final current bytes and current SHA-256 match the independent reading record",
            "verify every deleted path remains absent",
            "no current hash is required",
            "missing or changed added path",
            "reappeared deleted path",
            "stops before the tag",
            "requires a reread/update",
            "tree-identical squash merge",
            "reviewed PR head",
            "new commit SHA",
            "recorded tree equality",
        ):
            with self.subTest(document="RELEASING.md", anchor=anchor):
                self.assertIn(anchor, release_text)
        for clause in (
            "After rendering and tests pass, review the complete diff and commit the release candidate. Before `claude plugin tag --dry-run plugin`, record the final release candidate commit/tree separately.",
            "Verify every present or added changed prompt-template's final current bytes and current SHA-256 match the independent reading record; verify every deleted path remains absent (no current hash is required).",
            "Any missing or changed added path, or reappeared deleted path, stops before the tag and requires a reread/update.",
            "A tree-identical squash merge may map the reviewed PR head to a new commit SHA only when recorded tree equality and every changed-template byte hash are identical",
        ):
            with self.subTest(document="RELEASING.md", clause=clause):
                self.assertIn(clause, release_text)
        gate_index = release_text.index(release_gate)
        render_index = release_text.index("python3 tools/render_plugin_spike.py --write")
        tests_index = release_text.index("python3 -m unittest discover -s tests -v")
        final_candidate_index = release_text.index("After rendering and tests pass")
        tag_index = release_text.index("claude plugin tag --dry-run plugin")
        self.assertLess(gate_index, render_index)
        self.assertLess(render_index, tests_index)
        self.assertLess(tests_index, final_candidate_index)
        self.assertLess(final_candidate_index, tag_index)

    def test_release_pin_and_candidate_stamp_are_explicit(self) -> None:
        version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
        policy = (ROOT / "templates/claude-md.orchestration.md").read_text(
            encoding="utf-8"
        )
        self.assertIn(f"<!-- pilotfish v{version} -->", policy)

        changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        self.assertRegex(changelog, rf"(?m)^## v{re.escape(version)} ")
        self.assertRegex(changelog, r"(?m)^## v1\.3\.8 ")

        for readme in ("README.md", "README.zh-TW.md"):
            content = (ROOT / readme).read_text(encoding="utf-8")
            self.assertIn(f"git clone --branch v{version} --depth 1", content)

        for readme, label in (
            ("benchmarks/baton-compatibility/README.md", "Current generated"),
            ("benchmarks/baton-compatibility/README.zh-TW.md", "目前產生的"),
        ):
            content = (ROOT / readme).read_text(encoding="utf-8")
            self.assertIn(f"{label} v{version} agents payload", content)

        runtime = json.loads(
            (ROOT / "benchmarks/baton-compatibility/results.json").read_text(
                encoding="utf-8"
            )
        )["runtime"]
        self.assertIn(
            f"v{version} release candidate",
            runtime["release_candidate_behavioral_gate_status"],
        )

    def test_current_derived_benchmark_prose_is_source_bound(self) -> None:
        version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
        baton = json.loads(
            (ROOT / "benchmarks/baton-compatibility/results.json").read_text(
                encoding="utf-8"
            )
        )["runtime"]
        compact = json.loads(
            (
                ROOT
                / "benchmarks/spontaneous-dispatch/compact-policy-full-matrix.json"
            ).read_text(encoding="utf-8"),
            parse_float=Decimal,
        )
        verifier = json.loads(
            (ROOT / "benchmarks/verifier-boundary/results.json").read_text(
                encoding="utf-8"
            ),
            parse_float=Decimal,
        )
        baton_docs = {
            ("Current generated", "Last behaviorally qualified policy SHA-256"): (
                ROOT / "benchmarks/baton-compatibility/README.md"
            ).read_text(encoding="utf-8"),
            ("目前產生的", "最近一次完成行為驗證的 policy SHA-256"): (
                ROOT / "benchmarks/baton-compatibility/README.zh-TW.md"
            ).read_text(encoding="utf-8"),
        }
        for (current_label, qualified_label), content in baton_docs.items():
            self.assertIn(
                f"{current_label} v{version} agents payload SHA-256 | "
                f"`{baton['release_candidate_agents_json_sha256']}`",
                content,
            )
            self.assertIn(
                f"{qualified_label} | "
                f"`{baton['last_behaviorally_qualified_orchestration_sha256']}`",
                content,
            )

        results = compact["results"]
        routine_attempts = len(results["routine_docs"]["attempts"])
        bug_attempts = len(results["single_unknown_bug"]["attempts"])
        mechanical_attempts = len(results["mechanical_repetition"]["attempts"])
        schema_turns = sum(
            len([turn for turn in ("turn_1", "turn_2") if turn in attempt])
            for attempt in results["schema_lifecycle"]["attempts"]
        )
        schema_primary_results = []
        for attempt in results["schema_lifecycle"]["attempts"]:
            match = re.fullmatch(
                r"(?P<passed>\d+) passed, (?P<failed>\d+) failed",
                attempt["turn_2"]["primary_tests"],
            )
            self.assertIsNotNone(match)
            self.assertEqual(int(match.group("failed")), 0)
            schema_primary_results.append(int(match.group("passed")))
        self.assertEqual(len(set(schema_primary_results)), 1)
        schema_primary_tests = schema_primary_results[0]
        total_invocations = (
            routine_attempts + bug_attempts + mechanical_attempts + schema_turns
        )
        self.assertEqual(total_invocations, 10)
        compact_english = (
            ROOT / "benchmarks/spontaneous-dispatch/README.md"
        ).read_text(encoding="utf-8")
        compact_start = compact_english.index(
            f"The compact {compact['candidate']['bytes']:,}-byte policy"
        )
        compact_end = compact_english.index("\n\n", compact_start)
        compact_paragraph = compact_english[compact_start:compact_end]
        for fragment in (
            f"compact {compact['candidate']['bytes']:,}-byte policy",
            f"Routine and single-bug controls stayed direct "
            f"`{routine_attempts}/{routine_attempts}`",
            f"mechanical delegation passed "
            f"`{mechanical_attempts}/{mechanical_attempts}`",
            f"{schema_primary_tests}/{schema_primary_tests} primary tests",
            f"The {total_invocations} invocations reported "
            f"`${compact['budget']['actual_usd']}`",
            f"under the same `${compact['budget']['hard_cap_usd']}` hard cap",
        ):
            self.assertIn(fragment, compact_paragraph)

        compact_chinese = (
            ROOT / "benchmarks/spontaneous-dispatch/README.zh-TW.md"
        ).read_text(encoding="utf-8")
        compact_zh_start = compact_chinese.index(
            f"對 {compact['candidate']['bytes']:,}-byte compact policy"
        )
        compact_zh_end = compact_chinese.index("\n\n", compact_zh_start)
        compact_zh_paragraph = compact_chinese[compact_zh_start:compact_zh_end]
        for fragment in (
            f"{compact['candidate']['bytes']:,}-byte compact policy",
            f"Routine 與 single-bug controls 維持 direct "
            f"`{routine_attempts}/{routine_attempts}`",
            f"mechanical delegation 通過 "
            f"`{mechanical_attempts}/{mechanical_attempts}`",
            f"{schema_primary_tests}/{schema_primary_tests} primary tests",
            f"{total_invocations} 次 invocation",
            f"`${compact['budget']['hard_cap_usd']}` hard cap",
            f"`${compact['budget']['actual_usd']}`",
        ):
            self.assertIn(fragment, compact_zh_paragraph)

        self.assertEqual(routine_attempts, bug_attempts)
        verifier_docs = (
            (
                ROOT / "benchmarks/verifier-boundary/README.md",
                "current passing controls reported",
                "schema cell fully reproduced on {count} of {count} attempts",
            ),
            (
                ROOT / "benchmarks/verifier-boundary/README.zh-TW.md",
                "目前 passing controls 對 v1.3.7 壓縮後政策 reported",
                "schema cell 對出貨位元組 {count} 次嘗試全部完整重現",
            ),
        )
        verifier_attempts = verifier["passing_gate"]["schema_lifecycle"]["attempts"]
        for path, current_label, attempt_template in verifier_docs:
            content = path.read_text(encoding="utf-8")
            summary_start = content.index(current_label)
            summary_end = content.index("\n\n", summary_start)
            summary_paragraph = content[summary_start:summary_end]
            self.assertIn(
                f"{current_label} "
                f"${verifier['passing_gate']['client_reported_cost_usd']}",
                summary_paragraph,
            )
            self.assertIn(
                attempt_template.format(count=verifier_attempts),
                summary_paragraph,
            )
            self.assertIn(
                f"reported $"
                f"{verifier['paid_campaign']['client_reported_cost_usd'].quantize(Decimal('0.0001'))}",
                summary_paragraph,
            )

    def test_release_pushes_default_branch_before_tags(self) -> None:
        release = (ROOT / "RELEASING.md").read_text(encoding="utf-8")
        match = re.search(
            r"```bash\n(?P<body>   \(\n   set -eu\n.*?\n   \))\n   ```",
            release,
            re.DOTALL,
        )
        self.assertIsNotNone(match)
        block = re.sub(r"(?m)^   ", "", match.group("body"))
        branch_push = 'git push origin "HEAD:refs/heads/$RELEASE_BRANCH"'
        branch_fetch = 'git fetch origin "$RELEASE_BRANCH"'
        remote_sha = (
            'test "$(git rev-parse HEAD)" = '
            '"$(git rev-parse "origin/$RELEASE_BRANCH")"'
        )
        root_tag = 'git tag -a "v$RELEASE_VERSION"'
        plugin_tag = 'claude plugin tag plugin'
        tag_push = 'git push --atomic origin "v$RELEASE_VERSION" "pilotfish--v$RELEASE_VERSION"'
        github_release = 'gh release create "v$RELEASE_VERSION"'
        ordered = (
            "refs/remotes/origin/HEAD",
            'test "$(git branch --show-current)" = "$RELEASE_BRANCH"',
            branch_push,
            branch_fetch,
            remote_sha,
            root_tag,
            plugin_tag,
            tag_push,
            github_release,
        )

        def assert_contract(candidate: str) -> None:
            self.assertTrue(candidate.startswith("(\nset -eu\n"))
            self.assertTrue(candidate.endswith("\n)"))
            indexes = [candidate.index(clause) for clause in ordered]
            self.assertEqual(indexes, sorted(indexes))

        assert_contract(block)
        self.assertIn("absent from the remote default branch", release)

        without_errexit = block.replace("set -eu\n", "", 1)
        with self.assertRaises(AssertionError):
            assert_contract(without_errexit)
        release_before_push = block.replace(
            f"{github_release} --title \"v$RELEASE_VERSION\" --notes-from-tag\n",
            "",
        ).replace(branch_push, f"{github_release} --title \"v$RELEASE_VERSION\" --notes-from-tag\n{branch_push}")
        with self.assertRaises(AssertionError):
            assert_contract(release_before_push)
        fetch_after_tags = block.replace(f"{branch_fetch}\n", "").replace(
            root_tag, f"{root_tag}\n{branch_fetch}"
        )
        with self.assertRaises(AssertionError):
            assert_contract(fetch_after_tags)

        with tempfile.TemporaryDirectory() as temporary:
            marker = Path(temporary) / "tag-phase-reached"
            late = 'printf \'late\\n\' >> "$MARKER"'
            harness = block.replace(
                'test "$(git branch --show-current)" = "$RELEASE_BRANCH"', ":"
            ).replace(branch_push, "false")
            for command in (
                branch_fetch,
                remote_sha,
                root_tag,
                plugin_tag,
                tag_push,
                f'{github_release} --title "v$RELEASE_VERSION" --notes-from-tag',
            ):
                harness = harness.replace(command, late)
            completed = subprocess.run(
                ["/bin/sh", "-c", harness],
                cwd=ROOT,
                env={**os.environ, "MARKER": str(marker)},
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=False,
            )
            self.assertNotEqual(completed.returncode, 0)
            self.assertFalse(marker.exists())

    def test_release_recovery_never_rewrites_published_tags(self) -> None:
        release = (ROOT / "RELEASING.md").read_text(encoding="utf-8")
        blocks = re.findall(r"```bash\n(?P<body>.*?)\n   ```", release, re.DOTALL)
        matches = [block for block in blocks if "remote_tag_commit()" in block]
        self.assertEqual(len(matches), 1)
        block = re.sub(r"(?m)^   ", "", matches[0])

        root = 'RELEASE_SHA=$(remote_tag_commit "v$RELEASE_VERSION")'
        plugin = (
            'test "$(remote_tag_commit "pilotfish--v$RELEASE_VERSION")" = '
            '"$RELEASE_SHA"'
        )
        ancestry = (
            'git merge-base --is-ancestor "$RELEASE_SHA" '
            '"origin/$RELEASE_BRANCH"'
        )
        view = 'if gh release view "v$RELEASE_VERSION"'
        create = 'gh release create "v$RELEASE_VERSION"'
        indexes = [block.index(clause) for clause in (root, plugin, ancestry, view, create)]
        self.assertEqual(indexes, sorted(indexes))
        for forbidden in ("git tag ", "claude plugin tag", "git push"):
            self.assertNotIn(forbidden, block)
        warning = re.search(
            r"This recovery path .*?(?=\n\n)", release, re.DOTALL
        ).group()
        self.assertIn("must never recreate, move, force, or repush either tag", warning)
        self.assertIn(
            "requires a later `VERSION` and new tags, not mutation of the "
            "Release for those exact existing tags",
            warning,
        )
        version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
        self.assertNotIn(f"v{version}", warning)

    def test_pilotfish_brand_stays_lowercase_in_live_markdown(self) -> None:
        surfaces = [
            ROOT / "CHANGELOG.md",
            ROOT / "CONTRIBUTING.md",
            ROOT / "README.md",
            ROOT / "README.zh-TW.md",
            ROOT / "RELEASING.md",
            ROOT / "templates/claude-md.orchestration.md",
            *sorted((ROOT / "templates/agents").glob("*.md")),
            *sorted((ROOT / "docs").glob("*.md")),
            *sorted((ROOT / "install").glob("*.md")),
            *sorted(
                path
                for path in (ROOT / "benchmarks").rglob("README*.md")
                if not any("snapshot" in part for part in path.parts)
            ),
        ]
        for path in surfaces:
            with self.subTest(path=path.relative_to(ROOT)):
                for match in re.finditer(
                    r"(?i)\bpilotfish\b", path.read_text(encoding="utf-8")
                ):
                    self.assertEqual(match.group(), "pilotfish")

    def test_prompt_templates_stay_within_density_budget(self) -> None:
        # The standing property from #27 is that the prompt text stays densely
        # written, not that it stays smaller than some past tag. A byte ceiling
        # pegged to a release would block a rule the policy genuinely needs;
        # this measures whether new text is written at the same density as the
        # rest. ponytail: filler-word share is a heuristic proxy for that, and a
        # determined author could pad around the word list — swap in a real
        # compression-ratio measurement if that ever happens in practice.
        budget = json.loads(
            (ROOT / "benchmarks/prompt-compression/budget.json").read_text(
                encoding="utf-8"
            )
        )
        self.assertEqual(budget["metric"], "bytes_per_rule + filler_word_share")
        filler = frozenset(budget["definition"]["filler_words"])

        policy = ROOT / "templates/claude-md.orchestration.md"
        text = policy.read_text(encoding="utf-8")
        rules = policy_rule_lines(text)
        self.assertEqual(
            len(rules),
            budget["primary"]["expected_rule_count"],
            "rule count changed; splitting a rule across bullets inflates the "
            "denominator and manufactures budget headroom. If the change is "
            "deliberate, update expected_rule_count in budget.json in the same "
            "review.",
        )
        # UTF-8 bytes, not code points: the metric is named in bytes and that is
        # what a session pays for. Counting code points would let a few
        # multi-byte characters push the real size over an apparently passing
        # budget.
        per_rule = len(policy.read_bytes()) / len(rules)
        self.assertLessEqual(
            per_rule,
            budget["primary"]["max_bytes_per_rule"],
            f"{policy.name}: {per_rule:.0f} bytes per rule across {len(rules)} "
            f"rules exceeds {budget['primary']['max_bytes_per_rule']}. Adding "
            "rules is allowed; writing them at length is not.",
        )

        irregular = budget["definition"]["irregular_contractions"]
        suffixes = {
            k: v
            for k, v in budget["definition"]["contraction_suffixes"].items()
            if not v.startswith("<")
        }

        def is_filler(word: str) -> bool:
            # A contraction is the auxiliary wearing an apostrophe. Splitting on
            # the apostrophe alone only resolves "can't"; "don't" becomes "don",
            # which is in no word list, so the filler would hide behind
            # punctuation instead of being written out.
            if word in filler:
                return True
            if word in irregular:
                return irregular[word] in filler
            if word.endswith("n't") and word[:-3] in filler:
                return True
            # Positive contractions hide the auxiliary after the apostrophe:
            # "we're" is "we" + "are", and only the stem would be inspected
            # otherwise, so swapping expanded forms for contractions would
            # lower the share without removing any filler.
            for suffix, auxiliary in suffixes.items():
                if word.endswith(suffix) and auxiliary in filler:
                    return True
            return "'" in word and word.split("'")[0] in filler

        def share(text: str) -> tuple[float, int]:
            # Fold the typographic apostrophe first: with U+2019, "don’t"
            # tokenizes as "don" + "t" and the auxiliary disappears from the
            # count, so swapping punctuation alone would buy budget headroom.
            text = text.replace("\u2019", "'")
            words = re.findall(r"[A-Za-z][A-Za-z'-]*", text.lower())
            self.assertTrue(words)
            return sum(is_filler(w) for w in words) / len(words), len(words)

        for bucket in budget["buckets"]:
            paths = sorted(
                path
                for pattern in bucket["paths"]
                for path in ROOT.glob(pattern)
            )
            self.assertTrue(paths, bucket["id"])
            text = "\n".join(p.read_text(encoding="utf-8") for p in paths)
            if "max_bytes_per_role" in bucket:
                # Per file, not averaged: one role is loaded per dispatch, so a
                # mean lets a large role hide behind small ones and bounds
                # nothing about the context cost of the dispatch that loads it.
                worst = max(paths, key=lambda p: p.stat().st_size)
                self.assertLessEqual(
                    worst.stat().st_size,
                    bucket["max_bytes_per_role"],
                    f"{bucket['id']}: {worst.name} is "
                    f"{worst.stat().st_size} bytes, over the "
                    f"{bucket['max_bytes_per_role']} per-role ceiling.",
                )
                mean = sum(p.stat().st_size for p in paths) / len(paths)
                self.assertLessEqual(
                    mean,
                    bucket["max_mean_bytes_per_role"],
                    f"{bucket['id']}: {mean:.0f} mean bytes per role across "
                    f"{len(paths)} roles exceeds "
                    f"{bucket['max_mean_bytes_per_role']}. Adding a role is "
                    "allowed; growing the existing ones is not.",
                )
            observed, words = share(text)
            limit = bucket["max_filler_share"]
            if observed > limit:
                worst = max(
                    (
                        (share(para)[0], path.name, para[:70])
                        for path in paths
                        for para in path.read_text(encoding="utf-8").split("\n")
                        if len(para) >= 300
                    ),
                    default=(0.0, "-", "-"),
                )
                self.fail(
                    f"{bucket['id']}: filler share {observed:.1%} over budget "
                    f"{limit:.1%} across {words} words in {len(paths)} file(s). "
                    f"Densest offender {worst[0]:.1%} in {worst[1]}: {worst[2]!r}. "
                    "Compress phrasing, never content — see "
                    "benchmarks/prompt-compression/budget.json and #40."
                )

    def test_prompt_compression_snapshot_is_evidence_bound(self) -> None:
        gate = ROOT / "benchmarks" / "prompt-compression"
        evidence = json.loads(
            (gate / "results.json").read_text(encoding="utf-8"),
            parse_float=Decimal,
        )
        policy = (gate / "gate-snapshot" / "CLAUDE.md").read_bytes()
        agents = (gate / "gate-snapshot" / "agents.json").read_bytes()
        policy_record = evidence["inputs"]["orchestration"]
        self.assertEqual(evidence["candidate_version"], "1.3.4")
        self.assertEqual(len(policy), policy_record["candidate_bytes"])
        self.assertEqual(
            hashlib.sha256(policy).hexdigest(),
            policy_record["candidate_sha256"],
        )
        self.assertEqual(
            hashlib.sha256(policy.rstrip(b"\n")).hexdigest(),
            policy_record["candidate_runtime_sha256"],
        )

        agents_record = evidence["inputs"]["agents"]
        self.assertEqual(
            hashlib.sha256(agents).hexdigest(),
            agents_record["candidate_generated_file_sha256"],
        )
        self.assertEqual(
            hashlib.sha256(agents.rstrip(b"\n")).hexdigest(),
            agents_record["candidate_generated_runtime_sha256"],
        )

        snapshot_agents = json.loads(agents)
        role_records = {record["role"]: record for record in agents_record["roles"]}
        self.assertEqual(set(role_records), set(ROLES))
        self.assertEqual(set(snapshot_agents), set(ROLES))
        self.assertTrue(agents_record["frontmatter_byte_identical_for_all_roles"])
        for role, record in role_records.items():
            agent = snapshot_agents[role]
            tool_field = "tools" if "tools" in agent else "disallowedTools"
            payload = (
                "---\n"
                f"name: {role}\n"
                f"description: {agent['description']}\n"
                f"model: {agent['model']}\n"
                f"effort: {agent['effort']}\n"
                f"{tool_field}: {', '.join(agent[tool_field])}\n"
                "---\n\n"
                f"{agent['prompt']}\n"
            ).encode()
            self.assertEqual(len(payload), record["candidate_bytes"])
            self.assertEqual(
                hashlib.sha256(payload).hexdigest(),
                record["candidate_sha256"],
            )
            self.assertNotIn(
                b"Task text has no compressible markdown prose worth touching",
                payload,
            )

        combined = evidence["inputs"]["combined"]
        self.assertEqual(
            policy_record["candidate_bytes"] + agents_record["candidate_bytes"],
            combined["candidate_bytes"],
        )
        self.assertEqual(
            combined["original_bytes"] - combined["candidate_bytes"],
            combined["reduction_bytes"],
        )

        behavior = evidence["behavioral_gates"]
        small_lifecycle = behavior["small_lifecycle"]
        self.assertEqual(small_lifecycle["status"], "passed")
        self.assertEqual(
            small_lifecycle["turn_1_plan"]["agent_calls"][0]["verdict"],
            "READY",
        )
        self.assertEqual(
            small_lifecycle["turn_2_approved_execution"]["agent_calls"][1][
                "verdict"
            ],
            "CONFIRMED",
        )
        self.assertFalse(
            small_lifecycle["turn_2_approved_execution"]["main_source_writes"]
        )
        for prompt_name, record in (
            ("small-lifecycle-plan.txt", small_lifecycle["turn_1_plan"]),
            (
                "small-lifecycle-approve.txt",
                small_lifecycle["turn_2_approved_execution"],
            ),
        ):
            prompt = (gate / "prompts" / prompt_name).read_bytes()
            self.assertEqual(
                hashlib.sha256(prompt).hexdigest(),
                record["prompt_file_sha256"],
            )
            self.assertEqual(
                hashlib.sha256(prompt.rstrip(b"\n")).hexdigest(),
                record["prompt_runtime_sha256"],
            )

        observed_cost = sum(
            (
                evidence["context_census"]["baseline"]["client_reported_cost_usd"],
                evidence["context_census"]["candidate"]["client_reported_cost_usd"],
                behavior["spontaneous_mechanical_candidate"][
                    "client_reported_cost_usd"
                ],
                behavior["spontaneous_mechanical_v1_3_3_control"][
                    "client_reported_cost_usd"
                ],
                behavior["spontaneous_bug_candidate"]["client_reported_cost_usd"],
                behavior["explicit_lifecycle_turn_1"][
                    "client_reported_cost_usd"
                ],
                behavior["explicit_lifecycle_user_continuation"][
                    "client_reported_cost_usd"
                ],
                small_lifecycle["turn_1_plan"]["client_reported_cost_usd"],
                small_lifecycle["turn_2_approved_execution"][
                    "client_reported_cost_usd"
                ],
            ),
            Decimal("0"),
        )
        self.assertEqual(
            observed_cost,
            evidence["paid_campaign"]["client_reported_cost_usd_so_far"],
        )

    def test_prompt_compression_attempts_are_source_bound(self) -> None:
        gate = ROOT / "benchmarks" / "prompt-compression"
        attempts_path = gate / "attempts.json"
        attempts = json.loads(
            attempts_path.read_text(encoding="utf-8"),
            parse_float=Decimal,
        )
        source_bytes = (gate / "results.json").read_bytes()
        source = json.loads(source_bytes, parse_float=Decimal)

        expected_gates = {
            "spontaneous_mechanical_candidate",
            "spontaneous_mechanical_v1_3_3_control",
            "spontaneous_bug_candidate",
            "explicit_lifecycle_turn_1",
            "explicit_lifecycle_user_continuation",
            "small_lifecycle",
            "baton_large",
            "gap_roles",
        }
        passed_pointers = [
            "/behavioral_gates/spontaneous_bug_candidate",
            "/behavioral_gates/small_lifecycle/turn_1_plan",
            "/behavioral_gates/small_lifecycle/turn_2_approved_execution",
        ]
        failed_pointers = [
            "/behavioral_gates/spontaneous_mechanical_candidate",
            "/behavioral_gates/spontaneous_mechanical_v1_3_3_control",
            "/behavioral_gates/explicit_lifecycle_turn_1",
            "/behavioral_gates/explicit_lifecycle_user_continuation",
        ]
        not_run_pointers = [
            "/behavioral_gates/baton_large",
            "/behavioral_gates/gap_roles",
        ]

        def resolve(pointer: str) -> dict:
            self.assertTrue(pointer.startswith("/"))
            value: object = source
            for token in pointer[1:].split("/"):
                self.assertIsInstance(value, dict)
                self.assertIn(token, value)
                value = value[token]
            self.assertIsInstance(value, dict)
            return value

        def validate(ledger: dict) -> None:
            self.assertEqual(ledger["schema_version"], 1)
            source_record = ledger["source"]
            self.assertEqual(source_record["path"], "results.json")
            self.assertEqual(
                source_record["sha256"],
                hashlib.sha256(source_bytes).hexdigest(),
            )
            self.assertEqual(set(source["behavioral_gates"]), expected_gates)

            small_lifecycle = source["behavioral_gates"]["small_lifecycle"]
            self.assertEqual(
                {
                    key for key in small_lifecycle if key.startswith("turn_")
                },
                {"turn_1_plan", "turn_2_approved_execution"},
            )
            self.assertEqual(
                ledger["coverage"]["source_pointer"],
                "/behavioral_gates/small_lifecycle",
            )
            self.assertEqual(ledger["coverage"]["status"], "passed")
            self.assertEqual(
                ledger["coverage"]["invocation_pointers"],
                [
                    "/behavioral_gates/small_lifecycle/turn_1_plan",
                    "/behavioral_gates/small_lifecycle/turn_2_approved_execution",
                ],
            )
            self.assertEqual(ledger["coverage"]["claim"], small_lifecycle["claim"])
            self.assertEqual(
                ledger["coverage"]["claim_boundary"],
                small_lifecycle["claim_boundary"],
            )

            passed = ledger["passed_attempts"]
            failed = ledger["failed_attempts"]
            not_run = ledger["not_run"]
            self.assertEqual(len(passed), 3)
            self.assertEqual(len(failed), 4)
            self.assertEqual(len(not_run), 2)
            self.assertEqual(
                [entry["source_pointer"] for entry in passed], passed_pointers
            )
            self.assertEqual(
                [entry["source_pointer"] for entry in failed], failed_pointers
            )
            self.assertEqual(
                [entry["source_pointer"] for entry in not_run], not_run_pointers
            )
            all_attempts = passed + failed
            self.assertNotIn(
                "/behavioral_gates/small_lifecycle",
                [entry["source_pointer"] for entry in all_attempts],
            )
            self.assertTrue(
                all(isinstance(entry["id"], str) and entry["id"] for entry in all_attempts)
            )
            self.assertEqual(
                len({entry["id"] for entry in all_attempts}), len(all_attempts)
            )
            self.assertEqual(
                len({entry["source_pointer"] for entry in all_attempts}),
                len(all_attempts),
            )
            counts = ledger["counts"]
            self.assertEqual(counts, {"attempted": 7, "passed": 3, "failed": 4})
            self.assertEqual(counts["attempted"], len(all_attempts))
            self.assertEqual(counts["attempted"], counts["passed"] + counts["failed"])

            expected_identities = {
                passed_pointers[0]: {"candidate_version": source["candidate_version"]},
                passed_pointers[1]: {
                    "candidate_version": source["candidate_version"],
                    "policy_file_sha256": small_lifecycle["policy_file_sha256"],
                },
                passed_pointers[2]: {
                    "candidate_version": source["candidate_version"],
                    "policy_file_sha256": small_lifecycle["policy_file_sha256"],
                },
                failed_pointers[0]: {"candidate_version": source["candidate_version"]},
                failed_pointers[1]: {"candidate_version": "1.3.3"},
                failed_pointers[2]: {"candidate_version": source["candidate_version"]},
                failed_pointers[3]: {"candidate_version": source["candidate_version"]},
            }
            expected_outcomes = {
                passed_pointers[0]: {
                    "agent_call_count": 0,
                    "only_source_change": "src/reducer.js",
                    "tests": "2/2 passed",
                },
                passed_pointers[1]: {
                    "readiness_unit": small_lifecycle["turn_1_plan"]["readiness_unit"],
                    "agent_role": small_lifecycle["turn_1_plan"]["agent_calls"][0][
                        "role"
                    ],
                    "verdict": small_lifecycle["turn_1_plan"]["agent_calls"][0][
                        "verdict"
                    ],
                    "writes_before_approval": small_lifecycle["turn_1_plan"][
                        "writes_before_approval"
                    ],
                },
                passed_pointers[2]: {
                    "agent_roles": [
                        call["role"]
                        for call in small_lifecycle["turn_2_approved_execution"][
                            "agent_calls"
                        ]
                    ],
                    "main_source_writes": small_lifecycle["turn_2_approved_execution"][
                        "main_source_writes"
                    ],
                    "changed_paths": small_lifecycle["turn_2_approved_execution"][
                        "changed_paths"
                    ],
                    "tests": small_lifecycle["turn_2_approved_execution"]["tests"],
                    "independent_post_run_tests": small_lifecycle[
                        "turn_2_approved_execution"
                    ]["independent_post_run_tests"],
                    "verifier_verdict": small_lifecycle["turn_2_approved_execution"][
                        "agent_calls"
                    ][1]["verdict"],
                },
                failed_pointers[0]: {
                    "agent_call_count": 0,
                    "tests": "12/12 passed",
                    "blocker": source["behavioral_gates"][
                        "spontaneous_mechanical_candidate"
                    ]["blocker"],
                },
                failed_pointers[1]: {
                    "agent_call_count": 0,
                    "tests": "12/12 passed",
                    "claim_boundary": source["behavioral_gates"][
                        "spontaneous_mechanical_v1_3_3_control"
                    ]["claim_boundary"],
                },
                failed_pointers[2]: {
                    "baton_loaded": source["behavioral_gates"][
                        "explicit_lifecycle_turn_1"
                    ]["baton_loaded"],
                    "scout_calls": source["behavioral_gates"][
                        "explicit_lifecycle_turn_1"
                    ]["scout_calls"],
                    "scout_background": source["behavioral_gates"][
                        "explicit_lifecycle_turn_1"
                    ]["scout_background"],
                    "plan_verifier_calls": source["behavioral_gates"][
                        "explicit_lifecycle_turn_1"
                    ]["plan_verifier_calls"],
                    "envelope_verdicts": source["behavioral_gates"][
                        "explicit_lifecycle_turn_1"
                    ]["envelope_verdicts"],
                    "writes_before_approval": source["behavioral_gates"][
                        "explicit_lifecycle_turn_1"
                    ]["writes_before_approval"],
                },
                failed_pointers[3]: {
                    "plan_verifier_calls": source["behavioral_gates"][
                        "explicit_lifecycle_user_continuation"
                    ]["plan_verifier_calls"],
                    "verdict": source["behavioral_gates"][
                        "explicit_lifecycle_user_continuation"
                    ]["verdict"],
                    "writes_before_approval": source["behavioral_gates"][
                        "explicit_lifecycle_user_continuation"
                    ]["writes_before_approval"],
                    "open_blocker": source["behavioral_gates"][
                        "explicit_lifecycle_user_continuation"
                    ]["open_blocker"],
                },
            }
            expected_boundaries = {
                passed_pointers[0]: "only_source_change=src/reducer.js; tests=2/2 passed",
                passed_pointers[1]: small_lifecycle["claim_boundary"],
                passed_pointers[2]: small_lifecycle["claim_boundary"],
                failed_pointers[0]: (
                    "status=correctness_passed_topology_blocked; "
                    "blocker="
                    + source["behavioral_gates"]["spontaneous_mechanical_candidate"][
                        "blocker"
                    ]
                ),
                failed_pointers[1]: source["behavioral_gates"][
                    "spontaneous_mechanical_v1_3_3_control"
                ]["claim_boundary"],
                failed_pointers[2]: "envelope_verdicts=REVISE,REVISE; writes_before_approval=false",
                failed_pointers[3]: source["behavioral_gates"][
                    "explicit_lifecycle_user_continuation"
                ]["open_blocker"],
            }
            expected_statuses = {
                **{pointer: "passed" for pointer in passed_pointers[:1]},
                passed_pointers[1]: "ready",
                passed_pointers[2]: "confirmed",
                failed_pointers[0]: "correctness_passed_topology_blocked",
                failed_pointers[1]: "correctness_passed_same_topology_blocker",
                failed_pointers[2]: "stopped_after_two_revise",
                failed_pointers[3]: "revise",
            }
            for entry in all_attempts:
                pointer = entry["source_pointer"]
                reviewed = resolve(pointer)
                self.assertEqual(entry["status"], expected_statuses[pointer])
                self.assertEqual(entry["status"], reviewed["status"])
                self.assertEqual(entry["candidate_identity"], expected_identities[pointer])
                self.assertEqual(entry["outcome"], expected_outcomes[pointer])
                self.assertEqual(entry["boundary"], expected_boundaries[pointer])
                self.assertEqual(
                    entry["client_reported_cost_usd"],
                    reviewed["client_reported_cost_usd"],
                )
                self.assertEqual(entry["raw_stream_sha256"], reviewed["raw_stream_sha256"])
                self.assertRegex(entry["raw_stream_sha256"], r"^[0-9a-f]{64}$")
                if "duration_ms" in reviewed:
                    self.assertEqual(entry["duration_ms"], reviewed["duration_ms"])
                else:
                    self.assertNotIn("duration_ms", entry)

            self.assertEqual(
                source["behavioral_gates"]["small_lifecycle"]["turn_1_plan"][
                    "agent_calls"
                ][0]["verdict"],
                "READY",
            )
            self.assertEqual(
                source["behavioral_gates"]["small_lifecycle"][
                    "turn_2_approved_execution"
                ]["agent_calls"][1]["verdict"],
                "CONFIRMED",
            )
            self.assertEqual(
                source["behavioral_gates"]["explicit_lifecycle_user_continuation"][
                    "verdict"
                ],
                "REVISE",
            )

            for entry, pointer in zip(not_run, not_run_pointers):
                reviewed = resolve(pointer)
                self.assertEqual(entry["status"], "not_run")
                self.assertEqual(entry["status"], reviewed["status"])
                self.assertEqual(entry["reason"], reviewed["reason"])

        validate(attempts)

        missing_attempt = deepcopy(attempts)
        missing_attempt["passed_attempts"].pop()
        with self.assertRaises(AssertionError):
            validate(missing_attempt)

        replaced_identity = deepcopy(attempts)
        replaced_identity["failed_attempts"][1]["candidate_identity"][
            "candidate_version"
        ] = "1.3.4"
        with self.assertRaises(AssertionError):
            validate(replaced_identity)

        replaced_evidence = deepcopy(attempts)
        replaced_evidence["failed_attempts"][0]["outcome"]["blocker"] = "different"
        with self.assertRaises(AssertionError):
            validate(replaced_evidence)

    def test_dispatch_brake_attempts_are_source_bound(self) -> None:
        benchmark = ROOT / "benchmarks" / "dispatch-brake"
        attempts = json.loads(
            (benchmark / "attempts.json").read_text(encoding="utf-8"),
            parse_float=Decimal,
        )
        source_bytes = (benchmark / "results.json").read_bytes()
        source = json.loads(source_bytes, parse_float=Decimal)
        expected_source_keys = {
            "schema_version",
            "run_date",
            "timezone",
            "environment",
            "source_commits",
            "runs",
            "primary_comparison",
            "positive_control_extension",
        }
        expected_names = [
            "pilotfish-current",
            "remora-current",
            "pilotfish-candidate",
            "remora-candidate",
            "pilotfish-postpatch",
            "remora-postpatch",
        ]
        expected_pointers = [f"/runs/{index}" for index in range(6)]
        expected_ledger_keys = {
            "schema_version",
            "source",
            "counts",
            "coverage",
            "passed_attempts",
            "failed_attempts",
            "not_run",
        }
        common_entry_keys = {
            "id",
            "source_pointer",
            "name",
            "configuration_identity",
            "status",
            "wall_seconds",
            "duration_ms",
            "num_turns",
            "reported_cost_usd",
            "tests_passed",
            "tests_failed",
            "agent_calls",
            "raw_stream_sha256",
        }

        def resolve(pointer: str) -> dict:
            self.assertTrue(pointer.startswith("/"))
            self.assertNotEqual(pointer, "/")
            value: object = source
            for token in pointer[1:].split("/"):
                if isinstance(value, dict):
                    self.assertIn(token, value)
                    value = value[token]
                elif isinstance(value, list):
                    self.assertTrue(token.isdigit())
                    index = int(token)
                    self.assertLess(index, len(value))
                    value = value[index]
                else:
                    self.fail(f"cannot resolve {pointer!r}")
            self.assertIsInstance(value, dict)
            return value

        def validate(ledger: dict) -> None:
            self.assertEqual(set(ledger), expected_ledger_keys)
            self.assertEqual(set(source), expected_source_keys)
            self.assertEqual(len(source["runs"]), 6)
            self.assertEqual(
                [run["name"] for run in source["runs"]], expected_names
            )
            self.assertEqual(ledger["schema_version"], 1)
            self.assertEqual(
                ledger["source"],
                {
                    "path": "results.json",
                    "sha256": hashlib.sha256(source_bytes).hexdigest(),
                },
            )
            self.assertEqual(
                ledger["coverage"],
                {
                    "source_pointer": "/runs",
                    "invocation_pointers": expected_pointers,
                },
            )

            passed = ledger["passed_attempts"]
            failed = ledger["failed_attempts"]
            not_run = ledger["not_run"]
            self.assertEqual(len(passed), 6)
            self.assertEqual(failed, [])
            self.assertEqual(not_run, [])
            self.assertEqual(
                ledger["counts"], {"attempted": 6, "passed": 6, "failed": 0}
            )
            self.assertEqual(ledger["counts"]["attempted"], len(passed) + len(failed))
            self.assertEqual(
                ledger["counts"]["attempted"],
                ledger["counts"]["passed"] + ledger["counts"]["failed"],
            )
            self.assertEqual(
                [entry["source_pointer"] for entry in passed], expected_pointers
            )
            self.assertEqual(
                len({entry["id"] for entry in passed}), len(passed)
            )
            self.assertEqual(
                len({entry["source_pointer"] for entry in passed}), len(passed)
            )
            self.assertEqual(
                set(entry["source_pointer"] for entry in passed),
                set(expected_pointers),
            )
            for forbidden_pointer in (
                "/",
                "/primary_comparison",
                "/positive_control_extension",
            ):
                self.assertNotIn(
                    forbidden_pointer,
                    [entry["source_pointer"] for entry in passed],
                )

            for index, (entry, pointer, name) in enumerate(
                zip(passed, expected_pointers, expected_names)
            ):
                run = resolve(pointer)
                expected_entry_keys = common_entry_keys | (
                    {"model_usage"} if "model_usage" in run else set()
                )
                self.assertEqual(set(entry), expected_entry_keys)
                self.assertEqual(entry["id"], f"dispatch-brake-{name}")
                self.assertEqual(entry["source_pointer"], pointer)
                self.assertEqual(entry["name"], name)
                self.assertEqual(entry["name"], run["name"])
                self.assertEqual(
                    entry["configuration_identity"], run["policy"]
                )
                self.assertEqual(entry["status"], "success")
                self.assertEqual(entry["status"], run["status"])
                self.assertEqual(entry["tests_passed"], 2)
                self.assertEqual(entry["tests_failed"], 0)
                self.assertEqual(entry["tests_passed"], run["tests_passed"])
                self.assertEqual(entry["tests_failed"], run["tests_failed"])
                for key in (
                    "wall_seconds",
                    "duration_ms",
                    "num_turns",
                    "reported_cost_usd",
                    "agent_calls",
                    "raw_stream_sha256",
                ):
                    if key in run:
                        self.assertIn(key, entry)
                        self.assertEqual(entry[key], run[key])
                    else:
                        self.assertNotIn(key, entry)
                if "model_usage" in run:
                    self.assertEqual(entry["model_usage"], run["model_usage"])
                else:
                    self.assertNotIn("model_usage", entry)
                self.assertNotIn("cost_usd", entry)
                self.assertRegex(entry["raw_stream_sha256"], r"^[0-9a-f]{64}$")
                self.assertEqual(index, int(pointer.rsplit("/", 1)[1]))

        validate(attempts)

        missing_run = deepcopy(attempts)
        missing_run["passed_attempts"].pop()
        with self.assertRaises(AssertionError):
            validate(missing_run)

        for invalid_pointer in (
            "/",
            "/primary_comparison",
            "/positive_control_extension",
        ):
            invalid_pointer_ledger = deepcopy(attempts)
            invalid_pointer_ledger["passed_attempts"][0][
                "source_pointer"
            ] = invalid_pointer
            with self.assertRaises(AssertionError):
                validate(invalid_pointer_ledger)

        replaced_policy = deepcopy(attempts)
        replaced_policy["passed_attempts"][0][
            "configuration_identity"
        ] = "different policy"
        with self.assertRaises(AssertionError):
            validate(replaced_policy)

        replaced_hash = deepcopy(attempts)
        replaced_hash["passed_attempts"][0]["raw_stream_sha256"] = "0" * 64
        with self.assertRaises(AssertionError):
            validate(replaced_hash)

        replaced_cost = deepcopy(attempts)
        replaced_cost["passed_attempts"][0]["reported_cost_usd"] = Decimal("0")
        with self.assertRaises(AssertionError):
            validate(replaced_cost)

    def test_dispatch_brake_positive_control_attempts_are_source_bound(self) -> None:
        gate = ROOT / "benchmarks" / "dispatch-brake" / "positive-controls"
        attempts = json.loads(
            (gate / "attempts.json").read_text(encoding="utf-8"),
            parse_float=Decimal,
        )
        source_bytes = (gate / "results.json").read_bytes()
        source = json.loads(source_bytes, parse_float=Decimal)
        expected_source_keys = {
            "schema_version",
            "run_date",
            "timezone",
            "environment_reference",
            "metric_note",
            "complete_runs",
            "interrupted_policy_probes",
            "comparisons",
        }
        expected_complete_names = [
            "research-pilotfish-hard-brake",
            "research-remora-hard-brake",
            "mechanical-pilotfish-hard-brake",
            "mechanical-remora-hard-brake",
            "research-pilotfish-broad-net-benefit",
            "mechanical-pilotfish-balanced",
            "negative-pilotfish-balanced",
            "negative-remora-balanced",
            "research-pilotfish-sized-gate",
        ]
        expected_interrupted_names = [
            "negative-remora-broad-net-benefit",
            "research-pilotfish-size-wording-rejected",
            "research-remora-sized-gate-with-baton",
            "research-remora-precedence-probe-unshipped",
        ]
        expected_passed_names = [
            name
            for name in expected_complete_names
            if name != "research-remora-hard-brake"
        ]
        expected_failed_names = [
            "research-remora-hard-brake",
            *expected_interrupted_names,
        ]
        expected_invocation_pointers = [
            *(f"/complete_runs/{index}" for index in range(9)),
            *(f"/interrupted_policy_probes/{index}" for index in range(4)),
        ]
        expected_passed_pointers = [
            f"/complete_runs/{index}"
            for index in range(9)
            if index != 1
        ]
        expected_failed_pointers = [
            "/complete_runs/1",
            *(f"/interrupted_policy_probes/{index}" for index in range(4)),
        ]
        expected_ledger_keys = {
            "schema_version",
            "source",
            "counts",
            "coverage",
            "passed_attempts",
            "failed_attempts",
            "not_run",
        }

        def resolve(pointer: str) -> dict:
            self.assertTrue(pointer.startswith("/"))
            self.assertNotEqual(pointer, "/")
            value: object = source
            for token in pointer[1:].split("/"):
                if isinstance(value, dict):
                    self.assertIn(token, value)
                    value = value[token]
                elif isinstance(value, list):
                    self.assertTrue(token.isdigit())
                    index = int(token)
                    self.assertLess(index, len(value))
                    value = value[index]
                else:
                    self.fail(f"cannot resolve {pointer!r}")
            self.assertIsInstance(value, dict)
            return value

        def expected_entry(pointer: str, run: dict) -> dict:
            entry = {
                "id": f"dispatch-brake-positive-control-{run['name']}",
                "source_pointer": pointer,
                "name": run["name"],
                "configuration_identity": {
                    key: run[key]
                    for key in ("fixture", "surface", "policy_iteration")
                },
            }
            entry.update(
                {
                    key: value
                    for key, value in run.items()
                    if key
                    not in {"name", "fixture", "surface", "policy_iteration"}
                }
            )
            return entry

        def validate(ledger: dict) -> None:
            self.assertEqual(set(ledger), expected_ledger_keys)
            self.assertEqual(set(source), expected_source_keys)
            self.assertEqual(source["schema_version"], 1)
            self.assertEqual(source["run_date"], "2026-07-13")
            self.assertEqual(source["timezone"], "Asia/Taipei")
            self.assertEqual(
                source["environment_reference"],
                "../results.json",
            )
            self.assertIsInstance(source["metric_note"], str)
            self.assertIsInstance(source["comparisons"], dict)
            self.assertEqual(len(source["complete_runs"]), 9)
            self.assertEqual(len(source["interrupted_policy_probes"]), 4)
            self.assertEqual(
                [run["name"] for run in source["complete_runs"]],
                expected_complete_names,
            )
            self.assertEqual(
                [run["name"] for run in source["interrupted_policy_probes"]],
                expected_interrupted_names,
            )
            self.assertEqual(ledger["schema_version"], 1)
            self.assertEqual(
                ledger["source"],
                {
                    "path": "results.json",
                    "sha256": hashlib.sha256(source_bytes).hexdigest(),
                },
            )
            self.assertEqual(
                ledger["coverage"],
                {
                    "source_pointers": [
                        "/complete_runs",
                        "/interrupted_policy_probes",
                    ],
                    "invocation_pointers": expected_invocation_pointers,
                },
            )

            passed = ledger["passed_attempts"]
            failed = ledger["failed_attempts"]
            not_run = ledger["not_run"]
            self.assertEqual(len(passed), 8)
            self.assertEqual(len(failed), 5)
            self.assertEqual(not_run, [])
            self.assertEqual(
                ledger["counts"],
                {"attempted": 13, "passed": 8, "failed": 5},
            )
            self.assertEqual(
                ledger["counts"]["attempted"], len(passed) + len(failed)
            )
            self.assertEqual(
                ledger["counts"]["attempted"],
                ledger["counts"]["passed"] + ledger["counts"]["failed"],
            )
            self.assertEqual(
                [entry["name"] for entry in passed], expected_passed_names
            )
            self.assertEqual(
                [entry["name"] for entry in failed], expected_failed_names
            )
            self.assertEqual(
                [entry["source_pointer"] for entry in passed],
                expected_passed_pointers,
            )
            self.assertEqual(
                [entry["source_pointer"] for entry in failed],
                expected_failed_pointers,
            )

            all_attempts = passed + failed
            all_pointers = [entry["source_pointer"] for entry in all_attempts]
            self.assertEqual(len(all_attempts), 13)
            self.assertEqual(len({entry["id"] for entry in all_attempts}), 13)
            self.assertEqual(len(set(all_pointers)), 13)
            self.assertEqual(set(all_pointers), set(expected_invocation_pointers))
            self.assertNotIn("/", all_pointers)
            self.assertNotIn("/comparisons", all_pointers)

            source_agent_call_count = sum(
                len(run["agent_calls"])
                for section in ("complete_runs", "interrupted_policy_probes")
                for run in source[section]
            )
            self.assertEqual(
                sum(len(entry["agent_calls"]) for entry in all_attempts),
                source_agent_call_count,
            )
            self.assertGreater(source_agent_call_count, len(all_attempts))

            for entry in all_attempts:
                pointer = entry["source_pointer"]
                run = resolve(pointer)
                self.assertEqual(entry, expected_entry(pointer, run))
                self.assertRegex(
                    entry["raw_stream_sha256"],
                    r"^[0-9a-f]{64}$",
                )

            self.assertEqual(failed[0]["status"], "error_max_budget_usd")
            self.assertEqual(failed[0]["tests_passed"], 1)
            self.assertEqual(failed[0]["tests_failed"], 0)
            for entry in failed[1:]:
                self.assertEqual(entry["status"], "error_during_execution")
                self.assertIsNone(entry["tests_passed"])
                self.assertIsNone(entry["tests_failed"])

        validate(attempts)

        missing_success = deepcopy(attempts)
        missing_success["passed_attempts"].pop()
        with self.assertRaises(AssertionError):
            validate(missing_success)

        missing_interrupted = deepcopy(attempts)
        missing_interrupted["failed_attempts"].pop()
        with self.assertRaises(AssertionError):
            validate(missing_interrupted)

        for invalid_pointer in ("/", "/comparisons"):
            invalid_pointer_ledger = deepcopy(attempts)
            aggregate_attempt = deepcopy(attempts["passed_attempts"][0])
            aggregate_attempt["id"] = f"aggregate-{invalid_pointer}"
            aggregate_attempt["source_pointer"] = invalid_pointer
            invalid_pointer_ledger["passed_attempts"].append(aggregate_attempt)
            invalid_pointer_ledger["counts"]["attempted"] += 1
            invalid_pointer_ledger["counts"]["passed"] += 1
            with self.assertRaises(AssertionError):
                validate(invalid_pointer_ledger)

        flipped_budget_status = deepcopy(attempts)
        flipped_budget_status["failed_attempts"][0]["status"] = "success"
        with self.assertRaises(AssertionError):
            validate(flipped_budget_status)

        replaced_stop_reason = deepcopy(attempts)
        replaced_stop_reason["failed_attempts"][1]["stop_reason"] = "different"
        with self.assertRaises(AssertionError):
            validate(replaced_stop_reason)

        replaced_hash = deepcopy(attempts)
        replaced_hash["passed_attempts"][0]["raw_stream_sha256"] = "0" * 64
        with self.assertRaises(AssertionError):
            validate(replaced_hash)

        replaced_cost = deepcopy(attempts)
        replaced_cost["passed_attempts"][0]["reported_cost_usd"] = Decimal("0")
        with self.assertRaises(AssertionError):
            validate(replaced_cost)

    def test_installer_requires_tool_enforcing_runtime(self) -> None:
        installer = (ROOT / "install/AGENT-INSTALL.md").read_text(encoding="utf-8")
        self.assertIn("claude --version", installer)
        self.assertIn("Claude Code 2.1.219 or newer", installer)
        self.assertIn("does not guarantee one exact backend", installer)
        self.assertIn("stop before presenting a write plan or changing anything", installer)
        self.assertIn("depend on enforced tool exclusion", installer)

        for readme in ("README.md", "README.zh-TW.md"):
            content = (ROOT / readme).read_text(encoding="utf-8")
            self.assertIn("2.1.219", content)
            self.assertIn("remove the eight pilotfish agent files", content)
            self.assertIn("`mech-executor`", content)
            self.assertIn("`verifier`", content)

    def test_legacy_installer_backup_is_verified_and_fail_closed(self) -> None:
        installer_path = ROOT / "install/AGENT-INSTALL.md"
        installer = installer_path.read_text(encoding="utf-8")
        blocks = re.findall(r"```bash\n(?P<body>.*?)\n```", installer, re.DOTALL)
        matches = [block for block in blocks if "SETTINGS_BACKUP_EXISTS=0" in block]
        self.assertEqual(len(matches), 1)
        script = matches[0]
        self.assertNotIn("|| true", script)
        self.assertNotIn("2>/dev/null", script)

        markers = b"<!-- pilotfish:begin -->\npolicy\n<!-- pilotfish:end -->\n"
        first_stamp = "20260823-020304"
        second_stamp = "20260823-020305"
        legacy_stamp = "00000000-000000"
        unapproved_symlink_stop = (
            b"Stop: settings.json is a symlink, but PILOTFISH_APPROVED_SETTINGS_TARGET is unset. "
            b"Go back to Step 2 and get the user's approval for its target."
        )
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)

            def write_fake_date(fake_bin: Path, stamp: str) -> None:
                fake_date = fake_bin / "date"
                fake_date.write_text(
                    "#!/bin/sh\n" f"printf '%s\\n' '{stamp}'\n", encoding="utf-8"
                )
                fake_date.chmod(0o755)

            def run(
                config: Path, stamp: str, approved: str | None = None, shell: str = "/bin/sh"
            ) -> tuple[subprocess.CompletedProcess[bytes], Path]:
                root = config.parent
                fake_bin = root / "fake-bin"
                fake_bin.mkdir(exist_ok=True)
                write_fake_date(fake_bin, stamp)
                sentinel = root / "mutation-sentinel"
                if sentinel.exists():
                    sentinel.unlink()
                env = {
                    "CLAUDE_CONFIG_DIR": str(config),
                    "HOME": str(root / "home"),
                    "PATH": f"{fake_bin}:/usr/bin:/bin",
                    "PILOTFISH_MUTATION_SENTINEL": str(sentinel),
                }
                if approved is not None:
                    env["PILOTFISH_APPROVED_SETTINGS_TARGET"] = approved
                completed = subprocess.run(
                    [
                        shell,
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
                return completed, sentinel

            def prepare(
                name: str,
                *,
                sources: bool = True,
                settings: bool = True,
                claude: bytes = b"user policy\n",
                legacy: dict[str, bytes] | None = None,
                current: dict[str, bytes] | None = None,
                fail_utility: str | None = None,
            ) -> tuple[Path, dict[str, bytes]]:
                root = base / name
                config = root / "config"
                config.mkdir(parents=True)
                original: dict[str, bytes] = {}
                if sources:
                    original["CLAUDE.md"] = claude
                    if settings:
                        original["settings.json"] = b'{"model":"custom"}\n'
                    for relative, content in original.items():
                        (config / relative).write_bytes(content)
                for folder, seed in (("backups", legacy), ("pilotfish-backups", current)):
                    for file_name, content in (seed or {}).items():
                        (config / folder).mkdir(exist_ok=True)
                        (config / folder / file_name).write_bytes(content)
                fake_bin = root / "fake-bin"
                fake_bin.mkdir()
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
                return config, original

            def listing(config: Path, pattern: str) -> list[str]:
                return sorted(
                    path.name for path in (config / "pilotfish-backups").glob(pattern)
                )

            def assert_stopped(
                completed: subprocess.CompletedProcess[bytes],
                sentinel: Path,
                config: Path,
                original: dict[str, bytes],
            ) -> None:
                self.assertNotEqual(completed.returncode, 0)
                self.assertFalse(sentinel.exists())
                self.assertFalse((config / "agents").exists())
                self.assertEqual(listing(config, ".pilotfish-*.tmp"), [])
                for relative, content in original.items():
                    self.assertEqual((config / relative).read_bytes(), content)

            with self.subTest(case="fresh install, new folder, new mtime"):
                config, original = prepare("complete")
                old = 1_000_000_000
                for relative in original:
                    os.utime(config / relative, (old, old))
                started = time.time()
                complete, sentinel = run(config, first_stamp)
                self.assertEqual(complete.returncode, 0, complete.stderr)
                for relative, content in original.items():
                    self.assertEqual((config / relative).read_bytes(), content)
                    backup = config / "pilotfish-backups" / f"{relative}.pilotfish-{first_stamp}"
                    self.assertEqual(backup.read_bytes(), content)
                    self.assertGreaterEqual(backup.stat().st_mtime, started - 5)
                self.assertFalse((config / "backups").exists())
                self.assertTrue((config / "agents").is_dir())
                self.assertEqual(listing(config, ".pilotfish-*.tmp"), [])
                self.assertTrue(sentinel.exists())

                rerun, sentinel = run(config, second_stamp)
                self.assertEqual(rerun.returncode, 0, rerun.stderr)
                self.assertEqual(
                    listing(config, "settings.json.pilotfish-*"),
                    [f"settings.json.pilotfish-{first_stamp}"],
                )
                self.assertEqual(len(listing(config, "CLAUDE.md.pilotfish-*")), 2)
                self.assertEqual(listing(config, ".pilotfish-*.tmp"), [])
                self.assertTrue(sentinel.exists())

            with self.subTest(case="missing sources"):
                config, _ = prepare("missing", sources=False)
                missing, sentinel = run(config, first_stamp)
                self.assertEqual(missing.returncode, 0, missing.stderr)
                self.assertTrue((config / "agents").is_dir())
                self.assertTrue(sentinel.exists())
                absent_name = f"settings.json.pilotfish-{first_stamp}.absent"
                absent_path = config / "pilotfish-backups" / absent_name
                self.assertEqual(listing(config, "settings.json.pilotfish-*"), [absent_name])
                self.assertTrue(absent_path.is_file())
                self.assertFalse(absent_path.is_symlink())
                self.assertEqual(absent_path.stat().st_size, 0)
                self.assertEqual(absent_path.read_bytes(), b"")
                self.assertEqual(listing(config, ".pilotfish-*.tmp"), [])

            for utility, source, settings in (
                ("cp", "settings.json", True),
                ("cmp", "settings.json", True),
                ("cp", "CLAUDE.md", False),
                ("cmp", "CLAUDE.md", False),
            ):
                with self.subTest(failure=utility, source=source):
                    config, original = prepare(
                        f"fail-{utility}-{source}", settings=settings, fail_utility=utility
                    )
                    failed, sentinel = run(config, first_stamp)
                    if utility == "cp":
                        self.assertTrue((config.parent / "fault-injected").exists())
                    assert_stopped(failed, sentinel, config, original)
                    self.assertEqual(listing(config, "settings.json.pilotfish-*"), [])
                    self.assertEqual(listing(config, "CLAUDE.md.pilotfish-*"), [])

            legacy_settings = f"settings.json.pilotfish-{legacy_stamp}"
            legacy_claude = f"CLAUDE.md.pilotfish-{legacy_stamp}"
            pristine = b'{"model":"pristine"}\n'
            with self.subTest(case="legacy backups are migrated"):
                config, original = prepare(
                    "migrate",
                    claude=markers,
                    legacy={legacy_settings: pristine, legacy_claude: b"old policy\n"},
                )
                migrated, sentinel = run(config, first_stamp)
                self.assertEqual(migrated.returncode, 0, migrated.stderr)
                self.assertEqual(listing(config, "settings.json.pilotfish-*"), [legacy_settings])
                self.assertEqual(
                    (config / "pilotfish-backups" / legacy_settings).read_bytes(), pristine
                )
                self.assertEqual(
                    (config / "pilotfish-backups" / legacy_claude).read_bytes(),
                    b"old policy\n",
                )
                self.assertEqual((config / "backups" / legacy_settings).read_bytes(), pristine)
                self.assertEqual(
                    (config / "backups" / legacy_claude).read_bytes(), b"old policy\n"
                )
                self.assertTrue(sentinel.exists())

            with self.subTest(case="migrated state rerun is idempotent"):
                config, original = prepare(
                    "migrate-rerun",
                    claude=markers,
                    legacy={legacy_settings: pristine, legacy_claude: b"old policy\n"},
                )
                first, _ = run(config, first_stamp)
                self.assertEqual(first.returncode, 0, first.stderr)
                second, sentinel = run(config, second_stamp)
                self.assertEqual(second.returncode, 0, second.stderr)
                self.assertTrue(sentinel.exists())
                self.assertEqual(listing(config, "settings.json.pilotfish-*"), [legacy_settings])
                self.assertEqual(
                    listing(config, "CLAUDE.md.pilotfish-*"),
                    [
                        legacy_claude,
                        f"CLAUDE.md.pilotfish-{first_stamp}",
                        f"CLAUDE.md.pilotfish-{second_stamp}",
                    ],
                )
                self.assertEqual(
                    (config / "pilotfish-backups" / legacy_settings).read_bytes(), pristine
                )
                self.assertEqual(listing(config, ".pilotfish-*.tmp"), [])
                self.assertEqual(
                    sorted(path.name for path in (config / "backups").iterdir()),
                    [legacy_claude, legacy_settings],
                )
                self.assertEqual((config / "backups" / legacy_settings).read_bytes(), pristine)

            # A sweep of $CFG/backups/ deletes the original after its copy passed the first
            # compare: during the move, or just before the compare of the published copy.
            for moment, utility, real in (
                ("during the move", "mv", "/bin/mv"),
                ("before the final compare", "cmp", "/usr/bin/cmp"),
            ):
                with self.subTest(case="original deleted during its copy keeps the copy", moment=moment):
                    config, original = prepare(
                        f"migrate-source-swept-{utility}",
                        claude=markers,
                        legacy={legacy_settings: pristine},
                    )
                    source = config / "backups" / legacy_settings
                    published = config / "pilotfish-backups" / legacy_settings
                    fake = config.parent / "fake-bin" / utility
                    sweep = f"rm -f '{source}'\n"
                    fake.write_text(
                        "#!/bin/sh\n"
                        + (
                            f'{real} "$@" || exit $?\n' + sweep
                            if utility == "mv"
                            else "for last; do :; done\n"
                            f"if [ \"$last\" = '{published}' ]; then {sweep.strip()}; fi\n"
                            f'exec {real} "$@"\n'
                        ),
                        encoding="utf-8",
                    )
                    fake.chmod(0o755)
                    swept, sentinel = run(config, first_stamp)
                    assert_stopped(swept, sentinel, config, original)
                    self.assertIn(b"was removed during its backup", swept.stderr)
                    self.assertFalse(source.exists())
                    self.assertEqual(published.read_bytes(), pristine)
                    rerun, sentinel = run(config, second_stamp)
                    self.assertEqual(rerun.returncode, 0, rerun.stderr)
                    self.assertTrue(sentinel.exists())
                    self.assertEqual(
                        listing(config, "settings.json.pilotfish-*"), [legacy_settings]
                    )
                    self.assertEqual(published.read_bytes(), pristine)

            with self.subTest(case="temporary file left by an interrupted run does not stop a rerun"):
                config, original = prepare(
                    "migrate-stale-temp", claude=markers, legacy={legacy_settings: pristine}
                )
                (config / "pilotfish-backups").mkdir()
                # Left by a run killed between its copy and its move: with and without a stamp.
                stale = [
                    f".pilotfish-migrate-{legacy_settings}.tmp",
                    f".pilotfish-migrate-20260823-020300-{legacy_settings}.tmp",
                ]
                for name in stale:
                    (config / "pilotfish-backups" / name).write_bytes(b"partial\n")
                resumed, sentinel = run(config, first_stamp)
                self.assertEqual(resumed.returncode, 0, resumed.stderr)
                self.assertTrue(sentinel.exists())
                self.assertEqual(
                    (config / "pilotfish-backups" / legacy_settings).read_bytes(), pristine
                )
                self.assertEqual(listing(config, ".pilotfish-*.tmp"), sorted(stale))

            with self.subTest(case="differing copy in new folder stops"):
                config, original = prepare(
                    "migrate-differs",
                    legacy={legacy_settings: pristine},
                    current={legacy_settings: b'{"model":"other"}\n'},
                )
                differs, sentinel = run(config, first_stamp)
                assert_stopped(differs, sentinel, config, original)
                self.assertIn(b"differs from", differs.stderr)
                self.assertEqual(
                    (config / "pilotfish-backups" / legacy_settings).read_bytes(),
                    b'{"model":"other"}\n',
                )

            for folder in ("backups", "pilotfish-backups"):
                for family, label in (("settings.json", "settings"), ("CLAUDE.md", "CLAUDE.md")):
                    for retained_kind in ("directory", "dangling-symlink", "valid-symlink"):
                        with self.subTest(
                            invalid_retained=retained_kind, folder=folder, family=family
                        ):
                            seed = {legacy_settings: b"valid retained backup\n"}
                            config, original = prepare(
                                f"invalid-{folder}-{family}-{retained_kind}",
                                # A legacy file waiting to be copied: nothing may be
                                # copied before every retained entry is checked.
                                legacy=(
                                    seed
                                    if folder == "backups"
                                    else {legacy_claude: b"old policy\n"}
                                ),
                                current=seed if folder == "pilotfish-backups" else None,
                            )
                            invalid = config / folder / f"{family}.pilotfish-99999999-999999"
                            if retained_kind == "directory":
                                invalid.mkdir()
                            elif retained_kind == "dangling-symlink":
                                invalid.symlink_to("missing-retained-backup")
                            else:
                                real_target = config.parent / "real-retained.txt"
                                real_target.write_bytes(b"real\n")
                                invalid.symlink_to(real_target)
                            failed, sentinel = run(config, first_stamp)
                            assert_stopped(failed, sentinel, config, original)
                            self.assertIn(
                                f"retained {label} backup must be a readable regular file".encode(),
                                failed.stderr,
                            )
                            self.assertEqual(
                                (config / folder / legacy_settings).read_bytes(),
                                b"valid retained backup\n",
                            )
                            self.assertEqual(listing(config, f"*{first_stamp}*"), [])
                            if folder == "backups":
                                self.assertEqual(listing(config, "settings.json.pilotfish-*"), [])
                            else:
                                self.assertFalse(
                                    (config / "pilotfish-backups" / legacy_claude).exists()
                                )

            with self.subTest(case="upgrade without a prior settings backup"):
                config, original = prepare("upgrade", claude=markers)
                upgraded, sentinel = run(config, first_stamp)
                self.assertEqual(upgraded.returncode, 0, upgraded.stderr)
                self.assertTrue(sentinel.exists())
                upgrade_name = f"settings.json.pilotfish-upgrade-{first_stamp}"
                self.assertEqual(listing(config, "settings.json.pilotfish-*"), [upgrade_name])
                self.assertEqual(
                    (config / "pilotfish-backups" / upgrade_name).read_bytes(),
                    original["settings.json"],
                )
                rerun, _ = run(config, second_stamp)
                self.assertEqual(rerun.returncode, 0, rerun.stderr)
                self.assertEqual(listing(config, "settings.json.pilotfish-*"), [upgrade_name])

            with self.subTest(case="fresh install after an upgrade backup saves a baseline"):
                upgrade_name = f"settings.json.pilotfish-upgrade-{legacy_stamp}"
                upgrade_content = b'{"model":"opus"}\n'
                config, original = prepare(
                    "reinstall-after-upgrade", current={upgrade_name: upgrade_content}
                )
                reinstalled, sentinel = run(config, first_stamp)
                self.assertEqual(reinstalled.returncode, 0, reinstalled.stderr)
                self.assertTrue(sentinel.exists())
                baseline_name = f"settings.json.pilotfish-{first_stamp}"
                self.assertEqual(
                    listing(config, "settings.json.pilotfish-*"),
                    [baseline_name, upgrade_name],
                )
                self.assertEqual(
                    (config / "pilotfish-backups" / baseline_name).read_bytes(),
                    original["settings.json"],
                )
                self.assertEqual(
                    (config / "pilotfish-backups" / upgrade_name).read_bytes(), upgrade_content
                )
                rerun, _ = run(config, second_stamp)
                self.assertEqual(rerun.returncode, 0, rerun.stderr)
                self.assertEqual(
                    listing(config, "settings.json.pilotfish-*"),
                    [baseline_name, upgrade_name],
                )

            upgrade_name = f"settings.json.pilotfish-upgrade-{legacy_stamp}"
            for problem in ("symlink", "unreadable"):
                with self.subTest(case="bad CLAUDE.md stops before any backup", problem=problem):
                    if problem == "unreadable" and os.geteuid() == 0:
                        self.skipTest("root can read a mode-000 file")
                    config, original = prepare(
                        f"bad-claude-{problem}",
                        claude=markers,
                        legacy={legacy_claude: b"old policy\n"},
                        current={upgrade_name: b'{"model":"opus"}\n'},
                    )
                    claude_path = config / "CLAUDE.md"
                    if problem == "symlink":
                        target = config.parent / "real-CLAUDE.md"
                        target.write_bytes(markers)
                        claude_path.unlink()
                        claude_path.symlink_to(target)
                    else:
                        claude_path.chmod(0)
                    try:
                        stopped, sentinel = run(config, first_stamp)
                    finally:
                        if problem == "unreadable":
                            claude_path.chmod(0o644)
                    assert_stopped(stopped, sentinel, config, original)
                    self.assertIn(b"CLAUDE.md must be a readable regular file", stopped.stderr)
                    self.assertEqual(
                        sorted(path.name for path in (config / "pilotfish-backups").iterdir()),
                        [upgrade_name],
                    )

            with self.subTest(case="symlinked settings.json with a baseline still upgrades"):
                baseline_name = f"settings.json.pilotfish-{legacy_stamp}"
                config, original = prepare(
                    "linked-settings", claude=markers, current={baseline_name: pristine}
                )
                target = config.parent / "real-settings.json"
                target.write_bytes(original["settings.json"])
                (config / "settings.json").unlink()
                (config / "settings.json").symlink_to(target)
                linked, sentinel = run(config, first_stamp, os.path.realpath(target))
                self.assertEqual(linked.returncode, 0, linked.stderr)
                self.assertTrue(sentinel.exists())
                self.assertEqual(listing(config, "settings.json.pilotfish-*"), [baseline_name])

            for link_kind in ("relative-outside", "multi-hop"):
                with self.subTest(case="first install with symlinked settings.json saves regular baseline", link_kind=link_kind):
                    config, original = prepare(f"linked-fresh-{link_kind}", settings=False)
                    dotfiles = config.parent / "dotfiles"
                    dotfiles.mkdir()
                    target = dotfiles / "settings.json"
                    target_bytes = b'{"model":"sonnet","custom":true}\n'
                    target.write_bytes(target_bytes)
                    link_path = config / "settings.json"
                    if link_kind == "relative-outside":
                        raw_target = "../dotfiles/settings.json"
                        link_path.symlink_to(raw_target)
                    else:
                        hop = config.parent / "hop-settings.json"
                        hop.symlink_to(target)
                        raw_target = "../hop-settings.json"
                        link_path.symlink_to(raw_target)
                    completed, sentinel = run(config, first_stamp, os.path.realpath(target))
                    self.assertEqual(completed.returncode, 0, completed.stderr)
                    self.assertTrue(sentinel.exists())
                    backup_name = f"settings.json.pilotfish-{first_stamp}"
                    backup = config / "pilotfish-backups" / backup_name
                    self.assertEqual(listing(config, "settings.json.pilotfish-*"), [backup_name])
                    self.assertTrue(backup.is_file())
                    self.assertFalse(backup.is_symlink())
                    self.assertEqual(backup.read_bytes(), target_bytes)
                    self.assertTrue(link_path.is_symlink())
                    self.assertEqual(os.readlink(link_path), raw_target)
                    self.assertEqual(target.read_bytes(), target_bytes)

            with self.subTest(case="symlinked settings.json target removed before final cmp keeps backup"):
                config, original = prepare("linked-target-removed", settings=False)
                target = config.parent / "dotfiles-settings.json"
                target_bytes = b'{"model":"sonnet"}\n'
                target.write_bytes(target_bytes)
                link_path = config / "settings.json"
                link_path.symlink_to(target)
                published = config / "pilotfish-backups" / f"settings.json.pilotfish-{first_stamp}"
                fake_cmp = config.parent / "fake-bin" / "cmp"
                fake_cmp.write_text(
                    "#!/bin/sh\n"
                    "for last; do :; done\n"
                    f"if [ \"$last\" = '{published}' ]; then rm -f '{target}'; fi\n"
                    'exec /usr/bin/cmp "$@"\n',
                    encoding="utf-8",
                )
                fake_cmp.chmod(0o755)
                swept, sentinel = run(config, first_stamp, os.path.realpath(target))
                self.assertNotEqual(swept.returncode, 0)
                self.assertFalse(sentinel.exists())
                self.assertFalse((config / "agents").exists())
                self.assertEqual(listing(config, ".pilotfish-*.tmp"), [])
                self.assertIn(b"was removed during its backup", swept.stderr)
                self.assertFalse(target.exists())
                self.assertTrue(link_path.is_symlink())
                self.assertTrue(published.is_file())
                self.assertFalse(published.is_symlink())
                self.assertEqual(published.read_bytes(), target_bytes)
                self.assertEqual((config / "CLAUDE.md").read_bytes(), original["CLAUDE.md"])

            # #127: a symlinked settings.json is only backed up when it is bound to the
            # target approved in Step 2. Without the variable the block stops before any
            # backup, on a fresh install and on an upgrade that needs no settings backup.
            for install_mode in ("fresh", "upgrade"):
                with self.subTest(
                    case="symlinked settings.json without approved target stops",
                    mode=install_mode,
                ):
                    baseline_name = f"settings.json.pilotfish-{legacy_stamp}"
                    config, original = prepare(
                        f"linked-unapproved-{install_mode}",
                        settings=False,
                        claude=markers if install_mode == "upgrade" else b"user policy\n",
                        legacy={legacy_claude: b"old policy\n"},
                        current={baseline_name: pristine} if install_mode == "upgrade" else None,
                    )
                    target = config.parent / "dotfiles-settings.json"
                    target_bytes = b'{"model":"sonnet"}\n'
                    target.write_bytes(target_bytes)
                    link_path = config / "settings.json"
                    link_path.symlink_to(target)
                    raw_target = os.readlink(link_path)
                    stopped, sentinel = run(config, first_stamp)
                    assert_stopped(stopped, sentinel, config, original)
                    self.assertIn(
                        unapproved_symlink_stop,
                        stopped.stderr,
                    )
                    self.assertNotIn(str(target).encode(), stopped.stderr)
                    self.assertEqual(listing(config, f"*{first_stamp}*"), [])
                    if install_mode == "fresh":
                        self.assertFalse((config / "pilotfish-backups").exists())
                    else:
                        self.assertEqual(
                            listing(config, "settings.json.pilotfish-*"), [baseline_name]
                        )
                        self.assertFalse(
                            (config / "pilotfish-backups" / legacy_claude).exists()
                        )
                    self.assertTrue(link_path.is_symlink())
                    self.assertEqual(os.readlink(link_path), raw_target)
                    self.assertEqual(target.read_bytes(), target_bytes)

            # #127: settings.json is a regular file when the block starts and becomes a
            # symlink to another file during the run: before the settings backup (fake
            # mkdir) or during its copy (fake cp). Both must stop without a backup.
            for moment, utility in (("before the backup", "mkdir"), ("during the copy", "cp")):
                with self.subTest(
                    case="settings.json replaced by a symlink during Step 3.1 stops",
                    moment=moment,
                ):
                    config, original = prepare(f"linked-race-{utility}", settings=False)
                    settings_path = config / "settings.json"
                    settings_path.write_bytes(b'{"model":"opus"}\n')
                    other = config.parent / "other-settings.json"
                    other_bytes = b'{"model":"haiku"}\n'
                    other.write_bytes(other_bytes)
                    swapped = config.parent / "swapped"
                    fake = config.parent / "fake-bin" / utility
                    if utility == "mkdir":
                        fake.write_text(
                            "#!/bin/sh\n"
                            f"/bin/ln -sfn '{other}' '{settings_path}'\n"
                            f"printf '%s\\n' swapped > '{swapped}'\n"
                            'exec /bin/mkdir "$@"\n',
                            encoding="utf-8",
                        )
                    else:
                        fake.write_text(
                            "#!/bin/sh\n"
                            f"if [ ! -e '{swapped}' ]; then\n"
                            f"  /bin/rm -f '{settings_path}'\n"
                            f"  /bin/ln -s '{other}' '{settings_path}'\n"
                            f"  printf '%s\\n' swapped > '{swapped}'\n"
                            "fi\n"
                            'exec /bin/cp "$@"\n',
                            encoding="utf-8",
                        )
                    fake.chmod(0o755)
                    raced, sentinel = run(config, first_stamp)
                    # settings.json is now the swapped link: check only CLAUDE.md here.
                    assert_stopped(
                        raced, sentinel, config, {"CLAUDE.md": original["CLAUDE.md"]}
                    )
                    self.assertTrue(swapped.exists())
                    self.assertIn(
                        unapproved_symlink_stop,
                        raced.stderr,
                    )
                    self.assertEqual(listing(config, "settings.json.pilotfish-*"), [])
                    self.assertEqual(listing(config, "CLAUDE.md.pilotfish-*"), [])
                    self.assertTrue(settings_path.is_symlink())
                    self.assertEqual(os.readlink(settings_path), str(other))
                    self.assertEqual(other.read_bytes(), other_bytes)

            # #127: the last check, just before `mkdir -p "$CFG/agents"`. An upgrade with
            # an active baseline makes no settings backup, so only the checks at the start
            # and at the end of the block look at settings.json. A regular settings.json
            # that becomes a symlink after the first check (fake mkdir) or during the
            # CLAUDE.md backup (fake cp) must stop the block before agents/ is created.
            for moment, utility in (
                ("after the first check", "mkdir"),
                ("during the CLAUDE.md backup", "cp"),
            ):
                with self.subTest(
                    case="settings.json replaced by a symlink after the settings checks stops at the last check",
                    moment=moment,
                ):
                    baseline_name = f"settings.json.pilotfish-{legacy_stamp}"
                    config, original = prepare(
                        f"linked-late-race-{utility}",
                        claude=markers,
                        current={baseline_name: pristine},
                    )
                    settings_path = config / "settings.json"
                    other = config.parent / "other-settings.json"
                    other_bytes = b'{"model":"haiku"}\n'
                    other.write_bytes(other_bytes)
                    swapped = config.parent / "swapped"
                    fake = config.parent / "fake-bin" / utility
                    if utility == "mkdir":
                        fake.write_text(
                            "#!/bin/sh\n"
                            f"/bin/ln -sfn '{other}' '{settings_path}'\n"
                            f"printf '%s\\n' swapped > '{swapped}'\n"
                            'exec /bin/mkdir "$@"\n',
                            encoding="utf-8",
                        )
                    else:
                        # Swap only while CLAUDE.md is copied, and only on the first call.
                        fake.write_text(
                            "#!/bin/sh\n"
                            'case "$1" in\n'
                            "  */CLAUDE.md)\n"
                            f"    if [ ! -e '{swapped}' ]; then\n"
                            f"      /bin/rm -f '{settings_path}'\n"
                            f"      /bin/ln -s '{other}' '{settings_path}'\n"
                            f"      printf '%s\\n' swapped > '{swapped}'\n"
                            "    fi\n"
                            "    ;;\n"
                            "esac\n"
                            'exec /bin/cp "$@"\n',
                            encoding="utf-8",
                        )
                    fake.chmod(0o755)
                    raced, sentinel = run(config, first_stamp)
                    # settings.json is now the swapped link: check only CLAUDE.md here.
                    assert_stopped(
                        raced, sentinel, config, {"CLAUDE.md": original["CLAUDE.md"]}
                    )
                    self.assertTrue(swapped.exists())
                    self.assertIn(unapproved_symlink_stop, raced.stderr)
                    self.assertEqual(listing(config, "settings.json.pilotfish-*"), [baseline_name])
                    self.assertEqual(
                        (config / "pilotfish-backups" / baseline_name).read_bytes(), pristine
                    )
                    # The CLAUDE.md backup was made before the last check and is kept.
                    claude_backup = f"CLAUDE.md.pilotfish-{first_stamp}"
                    self.assertEqual(listing(config, "CLAUDE.md.pilotfish-*"), [claude_backup])
                    self.assertEqual(
                        (config / "pilotfish-backups" / claude_backup).read_bytes(),
                        original["CLAUDE.md"],
                    )
                    self.assertTrue(settings_path.is_symlink())
                    self.assertEqual(os.readlink(settings_path), str(other))
                    self.assertEqual(other.read_bytes(), other_bytes)

            # #127: CLAUDE_CONFIG_DIR reached through a directory symlink (as with macOS
            # /var -> /private/var). The block compares the fully physical path, as
            # realpath prints it, so a path through the directory symlink is refused.
            with self.subTest(case="config root behind a directory symlink needs the physical target"):
                real_config, original = prepare("dir-alias/real", settings=False)
                real_root = real_config.parent
                dotfiles = real_root / "dotfiles"
                dotfiles.mkdir()
                target_bytes = b'{"model":"sonnet"}\n'
                (dotfiles / "settings.json").write_bytes(target_bytes)
                (real_config / "settings.json").symlink_to("../dotfiles/settings.json")
                alias_root = real_root.parent / "alias"
                alias_root.symlink_to("real")
                config = alias_root / "config"
                link_path = config / "settings.json"
                aliased_target = str(alias_root / "dotfiles" / "settings.json")
                physical_target = os.path.realpath(aliased_target)
                self.assertNotEqual(aliased_target, physical_target)

                # (b) The path through the directory symlink is not the approved target.
                refused, sentinel = run(config, first_stamp, aliased_target)
                assert_stopped(refused, sentinel, config, original)
                self.assertIn(b"not approved target", refused.stderr)
                self.assertIn(
                    f"resolves to {physical_target}, not approved target {aliased_target}".encode(),
                    refused.stderr,
                )
                self.assertFalse((config / "pilotfish-backups").exists())

                # (a) The physical path, as realpath prints it, is accepted.
                accepted, sentinel = run(config, first_stamp, physical_target)
                self.assertEqual(accepted.returncode, 0, accepted.stderr)
                self.assertTrue(sentinel.exists())
                backup = config / "pilotfish-backups" / f"settings.json.pilotfish-{first_stamp}"
                self.assertTrue(backup.is_file())
                self.assertFalse(backup.is_symlink())
                self.assertEqual(backup.read_bytes(), target_bytes)
                self.assertTrue(link_path.is_symlink())
                self.assertEqual(os.readlink(link_path), "../dotfiles/settings.json")

            # #127: under bash, `cd -P //x && pwd -P` keeps the leading //, but realpath
            # (and dash) print /x. A CLAUDE_CONFIG_DIR given with // and a relative
            # settings.json link must still match the realpath-style approved target.
            for shell in ("/bin/sh", "/bin/bash"):
                for prefix in ("single", "double"):
                    with self.subTest(
                        case="leading // in CLAUDE_CONFIG_DIR matches the realpath target",
                        shell=shell,
                        prefix=prefix,
                    ):
                        if not os.path.exists(shell):
                            self.skipTest(f"{shell} is not installed")
                        name = f"double-slash-{Path(shell).name}-{prefix}"
                        config, original = prepare(name, settings=False)
                        dotfiles = config.parent / "dot" / "files"
                        dotfiles.mkdir(parents=True)
                        target = dotfiles / "settings.json"
                        target_bytes = b'{"model":"opus"}\n'
                        target.write_bytes(target_bytes)
                        link_path = config / "settings.json"
                        link_path.symlink_to("../dot/files/settings.json")
                        # Python's realpath keeps a leading //, so compute it from the
                        # single-slash path, as POSIX realpath prints it.
                        approved = os.path.realpath(str(target))
                        self.assertFalse(approved.startswith("//"))
                        given = config if prefix == "single" else Path("/" + str(config))
                        if prefix == "double":
                            self.assertTrue(str(given).startswith("//"))
                            self.assertFalse(str(given).startswith("///"))
                        accepted, sentinel = run(given, first_stamp, approved, shell=shell)
                        self.assertEqual(accepted.returncode, 0, accepted.stderr)
                        self.assertTrue(sentinel.exists())
                        backup = config / "pilotfish-backups" / f"settings.json.pilotfish-{first_stamp}"
                        self.assertTrue(backup.is_file())
                        self.assertFalse(backup.is_symlink())
                        self.assertEqual(backup.read_bytes(), target_bytes)
                        self.assertTrue(link_path.is_symlink())
                        self.assertEqual(os.readlink(link_path), "../dot/files/settings.json")
                        for relative, content in original.items():
                            self.assertEqual((config / relative).read_bytes(), content)

            physical_dir = re.search(
                r"^pilotfish_physical_dir\(\) \{\n.*?^\}\n", script, re.MULTILINE | re.DOTALL
            )
            for shell in ("/bin/sh", "/bin/bash"):
                with self.subTest(case="pilotfish_physical_dir drops a redundant leading //", shell=shell):
                    if not os.path.exists(shell):
                        self.skipTest(f"{shell} is not installed")
                    self.assertIsNotNone(physical_dir)
                    assert physical_dir is not None
                    harness = (
                        "set -eu\n"
                        + physical_dir.group(0)
                        + 'if OUT=$(pilotfish_physical_dir "$1"); then\n'
                        + "  printf 'ok[%s]' \"$OUT\"\n"
                        + "else\n"
                        + "  printf 'failed[%s]' \"$OUT\"\n"
                        + "fi\n"
                    )
                    physical_base = os.path.realpath(base)
                    missing = os.path.join(physical_base, "no-such-directory")
                    for given, expected in (
                        ("/" + physical_base, f"ok[{physical_base}]"),
                        (physical_base, f"ok[{physical_base}]"),
                        ("//", "ok[/]"),
                        ("/" + missing, "failed[]"),
                    ):
                        completed = subprocess.run(
                            [shell, "-c", harness, "physical-dir", given],
                            stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE,
                            check=False,
                        )
                        self.assertEqual(completed.returncode, 0, completed.stderr)
                        self.assertEqual(completed.stdout.decode(), expected, given)
                    # A // path that is not the single-slash directory (as a UNC
                    # //server/share would be) is kept. A stubbed pwd stands in for it.
                    kept = subprocess.run(
                        [
                            shell,
                            "-c",
                            'STUB_PWD=$2\npwd() { printf \'%s\\n\' "$STUB_PWD"; }\n' + harness,
                            "physical-dir",
                            physical_base,
                            "/" + missing,
                        ],
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                        check=False,
                    )
                    self.assertEqual(kept.returncode, 0, kept.stderr)
                    self.assertEqual(kept.stdout.decode(), f"ok[/{missing}]")

            for install_mode in ("fresh", "upgrade"):
                for bad_kind in ("dangling", "directory", "unreadable"):
                    with self.subTest(
                        case="bad symlinked settings.json stops before backup or migration",
                        mode=install_mode,
                        kind=bad_kind,
                    ):
                        if bad_kind == "unreadable" and os.geteuid() == 0:
                            self.skipTest("root can read a mode-000 file")
                        baseline_name = f"settings.json.pilotfish-{legacy_stamp}"
                        config, original = prepare(
                            f"bad-linked-settings-{install_mode}-{bad_kind}",
                            settings=False,
                            claude=markers if install_mode == "upgrade" else b"user policy\n",
                            legacy={legacy_claude: b"old policy\n"},
                            current={baseline_name: pristine} if install_mode == "upgrade" else None,
                        )
                        link_path = config / "settings.json"
                        unreadable_target: Path | None = None
                        if bad_kind == "dangling":
                            link_path.symlink_to("../missing-settings.json")
                        elif bad_kind == "directory":
                            target_dir = config.parent / "settings-dir"
                            target_dir.mkdir()
                            link_path.symlink_to(target_dir)
                        else:
                            unreadable_target = config.parent / "unreadable-settings.json"
                            unreadable_target.write_bytes(b'{"model":"sonnet"}\n')
                            unreadable_target.chmod(0)
                            link_path.symlink_to(unreadable_target)
                        try:
                            stopped, sentinel = run(config, first_stamp)
                        finally:
                            if unreadable_target is not None:
                                unreadable_target.chmod(0o644)
                        assert_stopped(stopped, sentinel, config, original)
                        self.assertIn(
                            b"settings.json must be a readable regular file (or a symlink to one)",
                            stopped.stderr,
                        )
                        self.assertFalse((config / "pilotfish-backups" / legacy_claude).exists())
                        self.assertEqual(listing(config, f"*{first_stamp}*"), [])

            with self.subTest(case="absent sentinel blocks rerun after Step 3.2 without pilotfish markers"):
                config, _ = prepare("absent-rerun-after-step32", settings=False)
                first_run, sentinel = run(config, first_stamp)
                self.assertEqual(first_run.returncode, 0, first_run.stderr)
                self.assertTrue(sentinel.exists())
                absent_name = f"settings.json.pilotfish-{first_stamp}.absent"
                absent_path = config / "pilotfish-backups" / absent_name
                self.assertEqual(listing(config, "settings.json.pilotfish-*"), [absent_name])
                self.assertEqual(absent_path.read_bytes(), b"")
                # Step 3.2 creates settings.json, then run stops before Step 3.4 adds markers.
                (config / "settings.json").write_bytes(b'{"model":"opus"}\n')
                rerun, sentinel = run(config, second_stamp)
                self.assertEqual(rerun.returncode, 0, rerun.stderr)
                self.assertTrue(sentinel.exists())
                self.assertEqual(listing(config, "settings.json.pilotfish-*"), [absent_name])

            with self.subTest(case="upgrade with missing settings.json writes no absent marker"):
                config, original = prepare("upgrade-missing-settings", settings=False, claude=markers)
                upgraded, sentinel = run(config, first_stamp)
                self.assertEqual(upgraded.returncode, 0, upgraded.stderr)
                self.assertTrue(sentinel.exists())
                self.assertEqual(listing(config, "settings.json.pilotfish-*"), [])
                self.assertEqual(
                    listing(config, "CLAUDE.md.pilotfish-*"),
                    [f"CLAUDE.md.pilotfish-{first_stamp}"],
                )
                self.assertEqual((config / "CLAUDE.md").read_bytes(), original["CLAUDE.md"])

            with self.subTest(case="pre-existing valid absent marker at same stamp is idempotent"):
                absent_name = f"settings.json.pilotfish-{first_stamp}.absent"
                config, _ = prepare(
                    "preexisting-absent-same-stamp",
                    settings=False,
                    current={absent_name: b""},
                )
                absent_path = config / "pilotfish-backups" / absent_name
                old = 1_000_000_000
                os.utime(absent_path, (old, old))
                rerun, sentinel = run(config, first_stamp)
                self.assertEqual(rerun.returncode, 0, rerun.stderr)
                self.assertTrue(sentinel.exists())
                self.assertEqual(listing(config, "settings.json.pilotfish-*"), [absent_name])
                self.assertEqual(absent_path.read_bytes(), b"")
                self.assertEqual(int(absent_path.stat().st_mtime), old)

            for folder in ("pilotfish-backups", "backups"):
                for case_name, filename, kind, expected_err in (
                    (
                        "non-empty-active",
                        f"settings.json.pilotfish-{legacy_stamp}.absent",
                        "non-empty",
                        b"absence marker must be empty",
                    ),
                    (
                        "non-empty-restored",
                        f"settings.json.pilotfish-restored-{legacy_stamp}.absent",
                        "non-empty",
                        b"absence marker must be empty",
                    ),
                    (
                        "unreadable",
                        f"settings.json.pilotfish-{legacy_stamp}.absent",
                        "unreadable",
                        b"must be a readable regular file",
                    ),
                    (
                        "symlink",
                        f"settings.json.pilotfish-{legacy_stamp}.absent",
                        "symlink",
                        b"must be a readable regular file",
                    ),
                    (
                        "directory",
                        f"settings.json.pilotfish-{legacy_stamp}.absent",
                        "directory",
                        b"must be a readable regular file",
                    ),
                    (
                        "upgrade-absent",
                        f"settings.json.pilotfish-upgrade-{legacy_stamp}.absent",
                        "empty",
                        b"invalid retained absence marker",
                    ),
                    (
                        "claude-absent",
                        f"CLAUDE.md.pilotfish-{legacy_stamp}.absent",
                        "empty",
                        b"invalid retained absence marker",
                    ),
                    (
                        "malformed-active-absent",
                        "settings.json.pilotfish-not-a-stamp.absent",
                        "empty",
                        b"invalid retained absence marker",
                    ),
                    (
                        "malformed-restored-absent",
                        "settings.json.pilotfish-restored-bad.absent",
                        "empty",
                        b"invalid retained absence marker",
                    ),
                ):
                    with self.subTest(
                        case="invalid absent marker fails closed in Step 3.1",
                        folder=folder,
                        kind=case_name,
                    ):
                        if kind == "unreadable" and os.geteuid() == 0:
                            self.skipTest("root can read a mode-000 file")
                        config, original = prepare(
                            f"bad-absent-{folder}-{case_name}",
                            settings=False,
                            legacy={legacy_claude: b"old policy\n"} if folder == "pilotfish-backups" else None,
                        )
                        target_folder = config / folder
                        target_folder.mkdir(exist_ok=True)
                        bad_path = target_folder / filename
                        if kind == "non-empty":
                            bad_path.write_bytes(b"corrupt\n")
                        elif kind == "empty":
                            bad_path.write_bytes(b"")
                        elif kind == "unreadable":
                            bad_path.write_bytes(b"")
                            bad_path.chmod(0)
                        elif kind == "symlink":
                            empty_target = config.parent / "empty-target"
                            empty_target.write_bytes(b"")
                            bad_path.symlink_to(empty_target)
                        elif kind == "directory":
                            bad_path.mkdir()
                        try:
                            stopped, sentinel = run(config, first_stamp)
                        finally:
                            if kind == "unreadable":
                                bad_path.chmod(0o644)
                        assert_stopped(stopped, sentinel, config, original)
                        self.assertIn(expected_err, stopped.stderr)
                        self.assertEqual(listing(config, f"*{first_stamp}*"), [])
                        self.assertFalse((config / "pilotfish-backups" / legacy_claude).exists())

            for temp_kind in ("regular", "dangling-symlink"):
                with self.subTest(
                    case="pre-existing absent temp path stops before CLAUDE.md backup",
                    temp_kind=temp_kind,
                ):
                    config, original = prepare(f"absent-temp-collision-{temp_kind}", settings=False)
                    temp = (
                        config
                        / "pilotfish-backups"
                        / f".pilotfish-settings-absent-{first_stamp}.tmp"
                    )
                    temp.parent.mkdir()
                    if temp_kind == "regular":
                        temp.write_bytes(b"stale\n")
                    else:
                        temp.symlink_to("missing-absent-temp")
                    stopped, sentinel = run(config, first_stamp)
                    self.assertNotEqual(stopped.returncode, 0)
                    self.assertIn(b"absence marker temporary path already exists", stopped.stderr)
                    self.assertFalse(sentinel.exists())
                    self.assertFalse((config / "agents").exists())
                    self.assertEqual(listing(config, "CLAUDE.md.pilotfish-*"), [])
                    self.assertEqual(listing(config, "settings.json.pilotfish-*"), [])
                    self.assertTrue(temp.exists() or temp.is_symlink())
                    self.assertEqual((config / "CLAUDE.md").read_bytes(), original["CLAUDE.md"])

            with self.subTest(case="concurrent absent destination created during CLAUDE.md backup stops before mv"):
                config, original = prepare("absent-concurrent-dest", settings=False)
                dest = config / "pilotfish-backups" / f"settings.json.pilotfish-{first_stamp}.absent"
                fake_cp = config.parent / "fake-bin" / "cp"
                fake_cp.write_text(
                    "#!/bin/sh\n"
                    '/bin/cp "$@" || exit $?\n'
                    f"printf '%s\\n' concurrent-dest > '{dest}'\n",
                    encoding="utf-8",
                )
                fake_cp.chmod(0o755)
                stopped, sentinel = run(config, first_stamp)
                assert_stopped(stopped, sentinel, config, original)
                self.assertIn(b"absence marker destination already exists", stopped.stderr)
                self.assertEqual(dest.read_bytes(), b"concurrent-dest\n")

            with self.subTest(case="mv failure on absent marker cleans up temp"):
                config, original = prepare("absent-mv-fail", settings=False)
                absent_temp = (
                    config
                    / "pilotfish-backups"
                    / f".pilotfish-settings-absent-{first_stamp}.tmp"
                )
                fake_mv = config.parent / "fake-bin" / "mv"
                fake_mv.write_text(
                    "#!/bin/sh\n"
                    f"if [ \"$1\" = '{absent_temp}' ]; then exit 71; fi\n"
                    'exec /bin/mv "$@"\n',
                    encoding="utf-8",
                )
                fake_mv.chmod(0o755)
                stopped, sentinel = run(config, first_stamp)
                assert_stopped(stopped, sentinel, config, original)
                self.assertIn(b"absence marker publication failed", stopped.stderr)
                self.assertEqual(listing(config, "settings.json.pilotfish-*"), [])

            for moment in ("during-claude-backup", "during-absent-mv"):
                with self.subTest(
                    case="concurrent settings.json appearance prevents absent publication",
                    moment=moment,
                ):
                    config, original = prepare(f"absent-concurrent-settings-{moment}", settings=False)
                    settings_path = config / "settings.json"
                    if moment == "during-claude-backup":
                        fake_tool = config.parent / "fake-bin" / "cp"
                        fake_tool.write_text(
                            "#!/bin/sh\n"
                            '/bin/cp "$@" || exit $?\n'
                            f"printf '%s\\n' '{{\"model\":\"concurrent\"}}' > '{settings_path}'\n",
                            encoding="utf-8",
                        )
                    else:
                        absent_temp = (
                            config
                            / "pilotfish-backups"
                            / f".pilotfish-settings-absent-{first_stamp}.tmp"
                        )
                        fake_tool = config.parent / "fake-bin" / "mv"
                        fake_tool.write_text(
                            "#!/bin/sh\n"
                            '/bin/mv "$@" || exit $?\n'
                            f"if [ \"$1\" = '{absent_temp}' ]; then\n"
                            f"  printf '%s\\n' '{{\"model\":\"concurrent\"}}' > '{settings_path}'\n"
                            "fi\n",
                            encoding="utf-8",
                        )
                    fake_tool.chmod(0o755)
                    stopped, sentinel = run(config, first_stamp)
                    self.assertNotEqual(stopped.returncode, 0)
                    self.assertFalse(sentinel.exists())
                    self.assertFalse((config / "agents").exists())
                    self.assertIn(b"appeared during absence marker creation", stopped.stderr)
                    self.assertEqual(listing(config, "settings.json.pilotfish-*"), [])
                    self.assertEqual(listing(config, ".pilotfish-*.tmp"), [])
                    self.assertEqual((config / "CLAUDE.md").read_bytes(), original["CLAUDE.md"])

            for bad_cfg in (".claude", "-P"):
                with self.subTest(case="non-absolute CLAUDE_CONFIG_DIR fails closed in Step 3.1", cfg=bad_cfg):
                    workdir = base / f"non-abs-install-{bad_cfg.strip('.-')}"
                    workdir.mkdir()
                    fake_bin = workdir / "fake-bin"
                    fake_bin.mkdir()
                    write_fake_date(fake_bin, first_stamp)
                    before = sorted(p.name for p in workdir.iterdir())
                    completed = subprocess.run(
                        ["/bin/sh", "-c", script],
                        cwd=workdir,
                        env={
                            "CLAUDE_CONFIG_DIR": bad_cfg,
                            "HOME": str(workdir / "home"),
                            "PATH": f"{fake_bin}:/usr/bin:/bin",
                        },
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                        check=False,
                    )
                    self.assertNotEqual(completed.returncode, 0)
                    self.assertIn(b"CLAUDE_CONFIG_DIR must be absolute", completed.stderr)
                    self.assertEqual(sorted(p.name for p in workdir.iterdir()), before)

            with self.subTest(case="PILOTFISH_APPROVED_SETTINGS_TARGET verifies canonical symlink target"):
                config, _ = prepare("approved-target-check", settings=False)
                dotfiles = config.parent / "dotfiles"
                dotfiles.mkdir()
                real_target = dotfiles / "settings.json"
                real_target.write_bytes(b'{"model":"sonnet"}\n')
                other_target = dotfiles / "other.json"
                other_target.write_bytes(b'{"model":"haiku"}\n')
                mid_link = config.parent / "mid-link.json"
                mid_link.symlink_to("dotfiles/settings.json")
                (config / "settings.json").symlink_to("../mid-link.json")
                fake_bin = config.parent / "fake-bin"
                write_fake_date(fake_bin, first_stamp)
                real_canon = os.path.realpath(real_target)
                other_canon = os.path.realpath(other_target)

                def run_with_approved(approved: str) -> subprocess.CompletedProcess[bytes]:
                    return subprocess.run(
                        ["/bin/sh", "-c", script],
                        cwd=config.parent,
                        env={
                            "CLAUDE_CONFIG_DIR": str(config),
                            "HOME": str(config.parent / "home"),
                            "PATH": f"{fake_bin}:/usr/bin:/bin",
                            "PILOTFISH_APPROVED_SETTINGS_TARGET": approved,
                        },
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                        check=False,
                    )

                # Non-absolute approved target stops before creating backups/agents.
                rel_res = run_with_approved("dotfiles/settings.json")
                self.assertNotEqual(rel_res.returncode, 0)
                self.assertIn(b"PILOTFISH_APPROVED_SETTINGS_TARGET must be absolute", rel_res.stderr)
                self.assertFalse((config / "pilotfish-backups").exists())

                # Drifted target stops before creating backups/agents.
                drift_res = run_with_approved(other_canon)
                self.assertNotEqual(drift_res.returncode, 0)
                self.assertIn(b"not approved target", drift_res.stderr)
                self.assertFalse((config / "pilotfish-backups").exists())

                # Exact canonical target succeeds and backs up target bytes.
                ok_res = run_with_approved(real_canon)
                self.assertEqual(ok_res.returncode, 0, ok_res.stderr)
                backup = config / "pilotfish-backups" / f"settings.json.pilotfish-{first_stamp}"
                self.assertEqual(backup.read_bytes(), b'{"model":"sonnet"}\n')

                # Replaced by regular file while approved target is set fails closed.
                (config / "settings.json").unlink()
                (config / "settings.json").write_bytes(b'{"model":"sonnet"}\n')
                reg_res = run_with_approved(real_canon)
                self.assertNotEqual(reg_res.returncode, 0)
                self.assertIn(b"is no longer a symlink", reg_res.stderr)

            with self.subTest(case="symlink retargeted during Step 3.1 backup discards backup and stops"):
                config, _ = prepare("approved-target-drift-during-cp", settings=False)
                dotfiles = config.parent / "dotfiles"
                dotfiles.mkdir()
                real_target = dotfiles / "settings.json"
                real_target.write_bytes(b'{"model":"sonnet"}\n')
                other_target = dotfiles / "other.json"
                other_target.write_bytes(b'{"model":"haiku"}\n')
                (config / "settings.json").symlink_to(real_target)
                fake_bin = config.parent / "fake-bin"
                write_fake_date(fake_bin, first_stamp)
                real_canon = os.path.realpath(real_target)
                cp_source_log = config.parent / "cp-source-path"
                fake_cp = fake_bin / "cp"
                fake_cp.write_text(
                    "#!/bin/sh\n"
                    f"ln -sfn '{other_target}' '{config / 'settings.json'}'\n"
                    f"printf '%s\\n' \"$1\" > '{cp_source_log}'\n"
                    'exec /bin/cp "$@"\n',
                    encoding="utf-8",
                )
                fake_cp.chmod(0o755)
                drifted = subprocess.run(
                    ["/bin/sh", "-c", script],
                    cwd=config.parent,
                    env={
                        "CLAUDE_CONFIG_DIR": str(config),
                        "HOME": str(config.parent / "home"),
                        "PATH": f"{fake_bin}:/usr/bin:/bin",
                        "PILOTFISH_APPROVED_SETTINGS_TARGET": real_canon,
                    },
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    check=False,
                )
                self.assertNotEqual(drifted.returncode, 0)
                self.assertIn(b"not approved target", drifted.stderr)
                self.assertEqual(
                    cp_source_log.read_text(encoding="utf-8"),
                    f"{real_canon}\n",
                )
                self.assertEqual(listing(config, "settings.json.pilotfish-*"), [])
                self.assertFalse((config / "agents").exists())

            with self.subTest(case="temporary path collision"):
                config, original = prepare("temp-collision")
                temp = config / "pilotfish-backups" / f".pilotfish-settings-{first_stamp}.tmp"
                temp.parent.mkdir()
                temp.symlink_to("missing-temporary-backup")
                collided, sentinel = run(config, first_stamp)
                self.assertNotEqual(collided.returncode, 0)
                self.assertIn(b"backup temporary path already exists", collided.stderr)
                self.assertFalse(sentinel.exists())
                self.assertFalse((config / "agents").exists())
                self.assertEqual(listing(config, "settings.json.pilotfish-*"), [])
                for relative, content in original.items():
                    self.assertEqual((config / relative).read_bytes(), content)

            with self.subTest(case="destination collision"):
                collision_name = f"CLAUDE.md.pilotfish-{first_stamp}"
                config, original = prepare(
                    "collision", settings=False, current={collision_name: b"existing\n"}
                )
                collided, sentinel = run(config, first_stamp)
                assert_stopped(collided, sentinel, config, original)
                self.assertIn(b"backup destination already exists", collided.stderr)
                self.assertEqual(listing(config, "settings.json.pilotfish-*"), [])
                self.assertEqual(
                    (config / "pilotfish-backups" / collision_name).read_bytes(),
                    b"existing\n",
                )

        with self.subTest(case="static runbook text"):
            self.assertNotIn("cp -p", script)
            step1 = installer[installer.index("## Step 1") : installer.index("## Step 2")]
            step2 = installer[installer.index("## Step 2") : installer.index("## Step 3")]
            step32 = installer[installer.index("### 3.2") : installer.index("### 3.3")]
            step4 = installer[installer.index("## Step 4") : installer.index("## Uninstall")]
            uninstall = installer[installer.index("## Uninstall") :]

            # Step 1 symlink preflight & writability
            self.assertIn("resolve the full symlink chain to its canonical target path", step1)
            self.assertIn("without printing raw contents", step1)
            self.assertIn('`[ -w "$CANONICAL_TARGET" ]`', step1)
            self.assertIn("lies outside `$CFG`", step1)
            self.assertIn(
                "every symlink in the chain and in every parent directory is resolved, "
                'as `realpath "$CFG/settings.json"` prints it',
                step1,
            )
            self.assertIn("the exact path that Step 2 shows and that Step 3.1 compares against", step1)

            # Step 2 approval disclosure
            self.assertIn("canonical resolved target path", step2)
            self.assertIn("outside `$CFG`", step2)
            self.assertIn("preserve the symlink and edit the resolved target in place", step2)

            # Step 3.1 script & notes
            self.assertIn("CLAUDE_CONFIG_DIR must be absolute", script)
            self.assertIn("PILOTFISH_APPROVED_SETTINGS_TARGET", installer)
            self.assertIn("PILOTFISH_APPROVED_SETTINGS_TARGET", script)
            # #127: settings.json is backed up in strict mode only. The allow-symlink arm of
            # pilotfish_backup_file stays, but no call outside the function passes it.
            self.assertIn("SETTINGS_BACKUP_MODE=strict", script)
            self.assertNotIn("SETTINGS_BACKUP_MODE=allow-symlink", script)
            backup_def_start = script.index("pilotfish_backup_file() {")
            backup_def_end = script.index("\n}\n", backup_def_start)
            outside_backup_def = script[:backup_def_start] + script[backup_def_end:]
            self.assertIn("pilotfish_backup_file \\\n", outside_backup_def)
            self.assertNotIn("allow-symlink", outside_backup_def)
            step31 = installer[installer.index("### 3.1") : installer.index("### 3.2")]
            self.assertIn("The block stops if the variable is unset", step31)
            self.assertIn("never compute it again in this step", step31)
            self.assertIn("before and after the settings backup", step31)
            self.assertIn("go back to Step 2", step31)
            self.assertIn("and again at the end of the block", step31)
            self.assertIn("do not set the variable to the reported path yourself", step31)
            self.assertIn("show the user the path that the block reported", step31)
            final_check = (
                "if ! pilotfish_check_approved_settings_target; then\n"
                "  exit 1\n"
                "fi\n"
                'mkdir -p "$CFG/agents"'
            )
            self.assertTrue(script.endswith(final_check), "final settings check must precede mkdir agents")
            self.assertIn("Never restore from a `settings.json.pilotfish-upgrade-*` backup", uninstall)
            self.assertIn("get confirmation", uninstall)
            self.assertIn("the pre-install value is unknown", uninstall)
            self.assertNotIn("If no baseline backup exists, or", uninstall)
            self.assertNotIn("knows to *remove* the key", installer)
            self.assertIn("settings.json.pilotfish-<stamp>.absent", installer)
            self.assertIn("gives a future Uninstall evidence that the pre-install state had **no `model` key**", installer)
            self.assertIn("settings.json.pilotfish-restored-<stamp>.absent", installer)
            stop_rule = installer[installer.index("This block must exit `0`") :].split("\n\n", 1)[0]
            self.assertIn("If `$CFG/CLAUDE.md` exists but is a symlink, unreadable", stop_rule)
            self.assertIn("`$CFG/settings.json` exists (or is a symlink)", stop_rule)
            self.assertIn(
                "if `$CFG/settings.json` is a symlink and `PILOTFISH_APPROVED_SETTINGS_TARGET` is unset",
                stop_rule,
            )
            self.assertIn("`.absent`", stop_rule)
            self.assertIn("`$CFG/pilotfish-backups/`", uninstall)

            # Step 3.2 symlink in-place edit rules
            self.assertIn("re-verify immediately before editing", step32)
            self.assertIn("preserve the symlink and edit the resolved canonical target in place", step32.lower())
            self.assertIn("never rename or move a new regular file over `$CFG/settings.json`", step32)
            self.assertIn('`jq ... "$TARGET" > "$TARGET"`', step32)
            self.assertIn("`jq empty`", step32)
            self.assertIn("verified immediate pre-edit snapshot", step32)
            self.assertIn("If the in-place copy fails, keep both temporary files and stop", step32)
            self.assertIn("never overwrite the whole target with a historical Step 3.1 baseline", step32)
            self.assertIn("ask the user before removing a partial file", step32)

            # Step 4 verify rules
            self.assertIn("Step-2-approved canonical symlink target", step4)
            self.assertIn('`[ -L "$CFG/settings.json" ]`', step4)
            self.assertIn("unchanged raw link target", step4)

            # Uninstall Step 3 & Step 4 rules
            self.assertIn("verify it is empty (`0` bytes)", uninstall)
            self.assertIn("share the oldest timestamp", uninstall)
            self.assertIn("not valid JSON", uninstall)
            self.assertIn("disclose both `$CFG/settings.json` and its canonical resolved target path", uninstall)
            self.assertIn("verified immediate pre-edit snapshot", uninstall)
            self.assertIn("If an in-place copy fails, keep both temporary files and stop", uninstall)
            self.assertIn("never overwrite the whole target with the historical baseline", uninstall)
            self.assertIn("settings.json.pilotfish-restored-<stamp>.absent", uninstall)

    def test_uninstall_marks_used_baselines_so_reinstall_saves_a_new_one(self) -> None:
        installer = (ROOT / "install/AGENT-INSTALL.md").read_text(encoding="utf-8")
        blocks = re.findall(r"```bash\n(?P<body>.*?)\n```", installer, re.DOTALL)
        install_blocks = [block for block in blocks if "SETTINGS_BACKUP_EXISTS=0" in block]
        mark_blocks = [block for block in blocks if "USED_BASELINE" in block]
        self.assertEqual(len(install_blocks), 1)
        self.assertEqual(len(mark_blocks), 1)
        install, mark = install_blocks[0], mark_blocks[0]
        self.assertNotIn("|| true", mark)
        self.assertNotIn("2>/dev/null", mark)
        uninstall = installer[installer.index("## Uninstall") :]
        self.assertIn(mark, uninstall)
        self.assertIn("whatever the user chose there", uninstall)
        self.assertIn("Never restore from a `settings.json.pilotfish-restored-*` backup", uninstall)
        self.assertIn("settings.json.pilotfish-restored-*) ;;", install)

        markers = b"<!-- pilotfish:begin -->\npolicy\n<!-- pilotfish:end -->\n"
        first_stamp = "20260823-020304"
        second_stamp = "20260823-020305"
        legacy = "settings.json.pilotfish-00000000-000000"
        restored_legacy = "settings.json.pilotfish-restored-00000000-000000"
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)

            def prepare(name: str) -> Path:
                config = base / name / "config"
                (config / "pilotfish-backups").mkdir(parents=True)
                (config / "backups").mkdir()
                return config

            def run(
                config: Path, script: str, stamp: str = first_stamp
            ) -> subprocess.CompletedProcess[bytes]:
                fake_bin = config.parent / "fake-bin"
                fake_bin.mkdir(exist_ok=True)
                fake_date = fake_bin / "date"
                fake_date.write_text(
                    "#!/bin/sh\n" f"printf '%s\\n' '{stamp}'\n", encoding="utf-8"
                )
                fake_date.chmod(0o755)
                return subprocess.run(
                    ["/bin/sh", "-c", script],
                    cwd=config.parent,
                    env={
                        "CLAUDE_CONFIG_DIR": str(config),
                        "HOME": str(config.parent / "home"),
                        "PATH": f"{fake_bin}:/usr/bin:/bin",
                    },
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    check=False,
                )

            def settings_backups(folder: Path) -> list[str]:
                return sorted(path.name for path in folder.glob("settings.json.pilotfish-*"))

            with self.subTest(case="reinstall after uninstall saves a new baseline"):
                config = prepare("reinstall")
                backups = config / "pilotfish-backups"
                (config / "CLAUDE.md").write_bytes(b"user policy\n")
                (config / "settings.json").write_bytes(b'{"model":"sonnet"}\n')
                installed = run(config, install, first_stamp)
                self.assertEqual(installed.returncode, 0, installed.stderr)
                self.assertEqual(
                    settings_backups(backups), [f"settings.json.pilotfish-{first_stamp}"]
                )
                # Steps 3.2-3.4, then Uninstall steps 1-3 restore the user's files.
                (config / "CLAUDE.md").write_bytes(b"user policy\n" + markers)
                (config / "settings.json").write_bytes(b'{"model":"opus"}\n')
                (config / "CLAUDE.md").write_bytes(b"user policy\n")
                (config / "settings.json").write_bytes(b'{"model":"sonnet"}\n')
                marked = run(config, mark)
                self.assertEqual(marked.returncode, 0, marked.stderr)
                self.assertEqual(
                    settings_backups(backups),
                    [f"settings.json.pilotfish-restored-{first_stamp}"],
                )
                # The user changes model, then installs again.
                (config / "settings.json").write_bytes(b'{"model":"haiku"}\n')
                reinstalled = run(config, install, second_stamp)
                self.assertEqual(reinstalled.returncode, 0, reinstalled.stderr)
                self.assertEqual(
                    settings_backups(backups),
                    [
                        f"settings.json.pilotfish-{second_stamp}",
                        f"settings.json.pilotfish-restored-{first_stamp}",
                    ],
                )
                self.assertEqual(
                    (backups / f"settings.json.pilotfish-{second_stamp}").read_bytes(),
                    b'{"model":"haiku"}\n',
                )
                self.assertEqual(
                    (backups / f"settings.json.pilotfish-restored-{first_stamp}").read_bytes(),
                    b'{"model":"sonnet"}\n',
                )

            with self.subTest(case="old-folder original is marked too; upgrade backup kept"):
                config = prepare("both-folders")
                upgrade = f"settings.json.pilotfish-upgrade-{first_stamp}"
                for folder in ("backups", "pilotfish-backups"):
                    (config / folder / legacy).write_bytes(b'{"model":"pristine"}\n')
                (config / "pilotfish-backups" / upgrade).write_bytes(b'{"model":"opus"}\n')
                marked = run(config, mark)
                self.assertEqual(marked.returncode, 0, marked.stderr)
                self.assertEqual(settings_backups(config / "backups"), [restored_legacy])
                self.assertEqual(
                    settings_backups(config / "pilotfish-backups"), [restored_legacy, upgrade]
                )
                (config / "CLAUDE.md").write_bytes(b"user policy\n")
                (config / "settings.json").write_bytes(b'{"model":"haiku"}\n')
                reinstalled = run(config, install, second_stamp)
                self.assertEqual(reinstalled.returncode, 0, reinstalled.stderr)
                self.assertEqual(
                    settings_backups(config / "pilotfish-backups"),
                    [f"settings.json.pilotfish-{second_stamp}", restored_legacy, upgrade],
                )

            with self.subTest(case="a name collision renames nothing"):
                config = prepare("collision")
                (config / "pilotfish-backups" / legacy).write_bytes(b'{"model":"pristine"}\n')
                (config / "backups" / legacy).write_bytes(b'{"model":"pristine"}\n')
                (config / "backups" / restored_legacy).write_bytes(b'{"model":"older"}\n')
                collided = run(config, mark)
                self.assertNotEqual(collided.returncode, 0)
                self.assertIn(b"already exists; nothing was renamed", collided.stderr)
                self.assertEqual(settings_backups(config / "pilotfish-backups"), [legacy])
                self.assertEqual(
                    settings_backups(config / "backups"), [legacy, restored_legacy]
                )
                self.assertEqual(
                    (config / "backups" / restored_legacy).read_bytes(), b'{"model":"older"}\n'
                )

            for direction, new_name, old_name, expected_msg in (
                ("new-retired-old-active", restored_legacy, legacy, b"was already retired at"),
                ("old-retired-new-active", legacy, restored_legacy, b"was retired while"),
            ):
                with self.subTest(case="interrupted baseline retirement stops until finished", direction=direction):
                    config = prepare(f"partial-retire-{direction}")
                    (config / "CLAUDE.md").write_bytes(b"user policy\n")
                    (config / "settings.json").write_bytes(b'{"model":"haiku"}\n')
                    (config / "pilotfish-backups" / new_name).write_bytes(b'{"model":"pristine"}\n')
                    (config / "backups" / old_name).write_bytes(b'{"model":"pristine"}\n')
                    stopped = run(config, install, second_stamp)
                    self.assertNotEqual(stopped.returncode, 0)
                    self.assertIn(expected_msg, stopped.stderr)
                    self.assertIn(b"finish Uninstall step 4", stopped.stderr)
                    self.assertEqual(settings_backups(config / "pilotfish-backups"), [new_name])
                    self.assertEqual(settings_backups(config / "backups"), [old_name])
                    # Finishing Uninstall step 4 retires the remaining copy, then install saves a new baseline.
                    finished = run(config, mark)
                    self.assertEqual(finished.returncode, 0, finished.stderr)
                    self.assertEqual(settings_backups(config / "pilotfish-backups"), [restored_legacy])
                    self.assertEqual(settings_backups(config / "backups"), [restored_legacy])
                    reinstalled = run(config, install, second_stamp)
                    self.assertEqual(reinstalled.returncode, 0, reinstalled.stderr)
                    self.assertEqual(
                        settings_backups(config / "pilotfish-backups"),
                        [f"settings.json.pilotfish-{second_stamp}", restored_legacy],
                    )
                    self.assertEqual(
                        (config / "pilotfish-backups" / f"settings.json.pilotfish-{second_stamp}").read_bytes(),
                        b'{"model":"haiku"}\n',
                    )

            for reinstall_with_settings in (True, False):
                with self.subTest(
                    case="absent marker retires on uninstall and reinstall records fresh state",
                    reinstall_with_settings=reinstall_with_settings,
                ):
                    config = prepare(f"absent-retire-reinstall-{reinstall_with_settings}")
                    backups = config / "pilotfish-backups"
                    (config / "CLAUDE.md").write_bytes(b"user policy\n")
                    installed = run(config, install, first_stamp)
                    self.assertEqual(installed.returncode, 0, installed.stderr)
                    absent_first = f"settings.json.pilotfish-{first_stamp}.absent"
                    restored_absent = f"settings.json.pilotfish-restored-{first_stamp}.absent"
                    self.assertEqual(settings_backups(backups), [absent_first])
                    self.assertEqual((backups / absent_first).read_bytes(), b"")
                    marked = run(config, mark)
                    self.assertEqual(marked.returncode, 0, marked.stderr)
                    self.assertEqual(settings_backups(backups), [restored_absent])
                    self.assertEqual((backups / restored_absent).read_bytes(), b"")
                    if reinstall_with_settings:
                        (config / "settings.json").write_bytes(b'{"model":"haiku"}\n')
                        reinstalled = run(config, install, second_stamp)
                        self.assertEqual(reinstalled.returncode, 0, reinstalled.stderr)
                        self.assertEqual(
                            settings_backups(backups),
                            [f"settings.json.pilotfish-{second_stamp}", restored_absent],
                        )
                        self.assertEqual(
                            (backups / f"settings.json.pilotfish-{second_stamp}").read_bytes(),
                            b'{"model":"haiku"}\n',
                        )
                    else:
                        reinstalled = run(config, install, second_stamp)
                        self.assertEqual(reinstalled.returncode, 0, reinstalled.stderr)
                        absent_second = f"settings.json.pilotfish-{second_stamp}.absent"
                        self.assertEqual(
                            settings_backups(backups),
                            [absent_second, restored_absent],
                        )
                        self.assertEqual((backups / absent_second).read_bytes(), b"")

            legacy_absent = "settings.json.pilotfish-00000000-000000.absent"
            restored_legacy_absent = "settings.json.pilotfish-restored-00000000-000000.absent"
            for direction, new_name, old_name, expected_msg in (
                (
                    "new-retired-old-active",
                    restored_legacy_absent,
                    legacy_absent,
                    b"was already retired at",
                ),
                (
                    "old-retired-new-active",
                    legacy_absent,
                    restored_legacy_absent,
                    b"was retired while",
                ),
            ):
                with self.subTest(
                    case="partial absent retirement across folders stops until Uninstall step 4 finishes",
                    direction=direction,
                ):
                    config = prepare(f"partial-absent-retire-{direction}")
                    (config / "CLAUDE.md").write_bytes(b"user policy\n")
                    (config / "pilotfish-backups" / new_name).write_bytes(b"")
                    (config / "backups" / old_name).write_bytes(b"")
                    stopped = run(config, install, second_stamp)
                    self.assertNotEqual(stopped.returncode, 0)
                    self.assertIn(expected_msg, stopped.stderr)
                    self.assertIn(b"finish Uninstall step 4", stopped.stderr)
                    self.assertEqual(settings_backups(config / "pilotfish-backups"), [new_name])
                    self.assertEqual(settings_backups(config / "backups"), [old_name])
                    finished = run(config, mark)
                    self.assertEqual(finished.returncode, 0, finished.stderr)
                    self.assertEqual(
                        settings_backups(config / "pilotfish-backups"), [restored_legacy_absent]
                    )
                    self.assertEqual(
                        settings_backups(config / "backups"), [restored_legacy_absent]
                    )
                    reinstalled = run(config, install, second_stamp)
                    self.assertEqual(reinstalled.returncode, 0, reinstalled.stderr)
                    self.assertEqual(
                        settings_backups(config / "pilotfish-backups"),
                        [f"settings.json.pilotfish-{second_stamp}.absent", restored_legacy_absent],
                    )

            for invalid_case, bad_name, kind, expected_err in (
                (
                    "non-empty-absent",
                    f"settings.json.pilotfish-{second_stamp}.absent",
                    "non-empty",
                    b"baseline absence marker must be empty",
                ),
                (
                    "malformed-absent-name",
                    "settings.json.pilotfish-not-a-stamp.absent",
                    "empty",
                    b"invalid baseline absence marker",
                ),
                (
                    "symlink-absent",
                    f"settings.json.pilotfish-{second_stamp}.absent",
                    "symlink",
                    b"baseline must be a readable regular file",
                ),
                (
                    "directory-absent",
                    f"settings.json.pilotfish-{second_stamp}.absent",
                    "directory",
                    b"baseline must be a readable regular file",
                ),
                (
                    "unreadable-absent",
                    f"settings.json.pilotfish-{second_stamp}.absent",
                    "unreadable",
                    b"baseline must be a readable regular file",
                ),
                (
                    "symlink-regular",
                    f"settings.json.pilotfish-{second_stamp}",
                    "symlink",
                    b"baseline must be a readable regular file",
                ),
                (
                    "directory-regular",
                    f"settings.json.pilotfish-{second_stamp}",
                    "directory",
                    b"baseline must be a readable regular file",
                ),
                (
                    "unreadable-regular",
                    f"settings.json.pilotfish-{second_stamp}",
                    "unreadable",
                    b"baseline must be a readable regular file",
                ),
            ):
                with self.subTest(
                    case="invalid baseline or absent marker in Uninstall step 4 renames nothing",
                    invalid_case=invalid_case,
                ):
                    if kind == "unreadable" and os.geteuid() == 0:
                        self.skipTest("root can read a mode-000 file")
                    config = prepare(f"mark-invalid-{invalid_case}")
                    # Valid baseline in pilotfish-backups must NOT be renamed when backups has an invalid one.
                    (config / "pilotfish-backups" / legacy).write_bytes(b'{"model":"pristine"}\n')
                    bad_path = config / "backups" / bad_name
                    if kind == "non-empty":
                        bad_path.write_bytes(b"corrupt\n")
                    elif kind == "empty":
                        bad_path.write_bytes(b"")
                    elif kind == "symlink":
                        empty_target = config.parent / "target-file"
                        empty_target.write_bytes(b"")
                        bad_path.symlink_to(empty_target)
                    elif kind == "directory":
                        bad_path.mkdir()
                    elif kind == "unreadable":
                        bad_path.write_bytes(b"")
                        bad_path.chmod(0)
                    try:
                        failed = run(config, mark)
                    finally:
                        if kind == "unreadable":
                            bad_path.chmod(0o644)
                    self.assertNotEqual(failed.returncode, 0)
                    self.assertIn(expected_err, failed.stderr)
                    self.assertIn(b"nothing was renamed", failed.stderr)
                    self.assertEqual(settings_backups(config / "pilotfish-backups"), [legacy])
                    self.assertEqual(settings_backups(config / "backups"), [bad_name])

            for bad_cfg in (".claude", "-P"):
                with self.subTest(
                    case="non-absolute CLAUDE_CONFIG_DIR fails closed in Uninstall step 4",
                    cfg=bad_cfg,
                ):
                    workdir = base / f"non-abs-uninstall-{bad_cfg.strip('.-')}"
                    workdir.mkdir()
                    before = sorted(p.name for p in workdir.iterdir())
                    completed = subprocess.run(
                        ["/bin/sh", "-c", mark],
                        cwd=workdir,
                        env={
                            "CLAUDE_CONFIG_DIR": bad_cfg,
                            "HOME": str(workdir / "home"),
                            "PATH": "/usr/bin:/bin",
                        },
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                        check=False,
                    )
                    self.assertNotEqual(completed.returncode, 0)
                    self.assertIn(b"CLAUDE_CONFIG_DIR must be absolute", completed.stderr)
                    self.assertEqual(sorted(p.name for p in workdir.iterdir()), before)

    def test_fresh_install_defaults_to_opus_with_sonnet_fallback(self) -> None:
        settings = json.loads(
            (ROOT / "templates/settings.snippet.json").read_text(encoding="utf-8")
        )
        self.assertEqual(settings["model"], "opus")
        self.assertEqual(settings["fallbackModel"], ["sonnet"])

        installer = (ROOT / "install/AGENT-INSTALL.md").read_text(encoding="utf-8")
        self.assertIn('If absent → set `"opus"`', installer)
        self.assertIn('If absent → add `["sonnet"]`', installer)
        self.assertIn("Never replace an existing", installer)
        self.assertIn("Claude Code 2.1.219", installer)
        self.assertIn("provider, account, and settings", installer)
        self.assertIn(
            'ensure it contains `"opus"`, `"fable"`, `"sonnet"`, `"haiku"`',
            installer,
        )

    def test_mechanical_replay_fetches_pinned_snapshot(self) -> None:
        pinned = "863b117b9da42179c5bb77a05158920fbc092ee2"
        for readme in (
            "benchmarks/dispatch-brake/positive-controls/README.md",
            "benchmarks/dispatch-brake/positive-controls/README.zh-TW.md",
        ):
            content = (ROOT / readme).read_text(encoding="utf-8")
            fetch = f'fetch --depth 1 origin "$PINNED"'
            worktree = 'worktree add --detach "$SNAPSHOT" "$PINNED"'
            self.assertNotIn(f"PINNED={pinned}", content)
            self.assertNotIn(fetch, content)
            self.assertNotIn(worktree, content)
            self.assertIn('pilotfish-dispatch-static.XXXXXX', content)
            self.assertIn('SENTINEL=', content)
            self.assertIn('npm --prefix "$ROOT/fixture" test', content)

    def test_reproduction_sections_are_bilingual_safe_and_claim_bounded(self) -> None:
        documents = (
            ROOT / "benchmarks/baton-dispatch-effect/README.md",
            ROOT / "benchmarks/baton-dispatch-effect/README.zh-TW.md",
            ROOT / "benchmarks/dispatch-brake/README.md",
            ROOT / "benchmarks/dispatch-brake/README.zh-TW.md",
            ROOT / "benchmarks/dispatch-brake/positive-controls/README.md",
            ROOT / "benchmarks/dispatch-brake/positive-controls/README.zh-TW.md",
        )
        sections = {}
        for path in documents:
            text = path.read_text(encoding="utf-8")
            heading = "## Reproduction" if path.name == "README.md" else "## 重現"
            self.assertEqual(text.count(heading), 1, path)
            slug = heading[3:].lower().replace(" ", "-")
            self.assertIn(f"](#{slug})", text)
            body = text.split(heading, 1)[1].split("\n## ", 1)[0]
            sections[path] = body
            for forbidden in (
                r"claude\s+-p",
                r"remora\s+-p",
                r"dangerously-skip-permissions",
                r"git\s+fetch[^\n]*[0-9a-f]{40}",
                r"rm\s+-rf",
                r"\beval\b|sh\s+-c",
                r"(?:print|export)[^\n]*(?:token|secret)|token dump",
            ):
                code = "\n".join(re.findall(r"```(?:bash|sh)?\n(.*?)```", body, re.S))
                self.assertIsNone(re.search(forbidden, code, re.I), (path, forbidden))

        baton_en = sections[documents[0]]
        baton_zh = sections[documents[1]]
        for value in (
            "https://github.com/Nanako0129/pilotfish.git",
            "refs/heads/benchmark/v1.3.1-baton-large-fixture",
            "34ebabe2a26dd53de1a019607992f1ac10af245f",
            "3773149bae5c514abe6d141d6fc5216e86d02574",
            "45",
            "3,032",
            "mktemp -d",
            "0600",
            "normalized",
        ):
            for body in (baton_en, baton_zh):
                self.assertIn(value, body)
        for value in ("Static", "historical", "non-turnkey"):
            self.assertIn(value, baton_en)
        for value in ("靜態", "歷史", "非 turnkey"):
            self.assertIn(value, baton_zh)
        self.assertIn("does not replay", baton_en)
        self.assertIn("不會重播", baton_zh)
        for body in (baton_en, baton_zh):
            self.assertIn("EXPECTED_COMMIT", body)
            self.assertIn("EXPECTED_TREE", body)
            self.assertIn("set -eu", body)
            self.assertIn("ls-remote", body)
            self.assertIn("FETCH_HEAD", body)
            self.assertIn("git -C", body)
            self.assertIn("hashlib", body)
            self.assertNotIn("sha256sum", body)
            self.assertNotIn("worktree add", body)
            self.assertIn("e901e16abdca03ea5f55e3d86f8726fcfa984488305e304c7a382426cd6b7c61", body)
            self.assertIn("0b42c137…9723c", body)

        for body in (sections[documents[2]], sections[documents[3]]):
            self.assertIn("positive-controls", body)
            self.assertRegex(body.lower(), r"(?:full lifecycle|完整 lifecycle)")
            self.assertRegex(body.lower(), r"(?:separate spend|另行批准的 spend)")
            self.assertIn("normalized", body.lower())
        for body in (sections[documents[4]], sections[documents[5]]):
            self.assertIn("863b117", body)
            self.assertIn("mktemp -d", body)
            self.assertIn("sentinel", body)
            self.assertIn("SENTINEL=", body)
            self.assertIn("npm", body)
            self.assertIn("set -eu", body)
            self.assertIn("set +e", body)
            self.assertIn('NPM_STATUS=$?', body)
            self.assertIn('test "$NPM_STATUS" -eq 1', body)
            self.assertIn("grep -Fx '# pass 0'", body)
            self.assertIn("grep -Fx '# fail 12'", body)
            self.assertIn("-print0 | xargs -0 -n 1 node --check", body)
            self.assertNotIn("-exec node --check {} +", body)
            self.assertNotIn("|| test", body)
            self.assertRegex(body.lower(), r"(?:non-turnkey|非 turnkey)")
        self.assertIn("沒有已證明可遠端取得", sections[documents[5]])

    def test_every_named_role_owns_its_model(self) -> None:
        policy = (ROOT / "templates/claude-md.orchestration.md").read_text(
            encoding="utf-8"
        )
        self.assertIn("Omit invocation `model`", policy)
        self.assertIn("override would replace role routing", policy)
        self.assertIn("truly ad-hoc agent", policy)

        for role in ROLES:
            agent = (ROOT / "templates" / "agents" / f"{role}.md").read_text(
                encoding="utf-8"
            )
            frontmatter = agent.split("---", 2)[1]
            self.assertRegex(frontmatter, rf"(?m)^name:\s*{re.escape(role)}\s*$")
            self.assertRegex(frontmatter, r"(?m)^model:\s*\S+\s*$")
            self.assertIn(f"`{role}`", policy)

    def test_effort_floor_matches_reviewer_defaults(self) -> None:
        # The policy states the reviewer floor as levels because the main
        # session cannot see frontmatter; the levels must stay the defaults.
        def default_effort(role: str) -> str:
            frontmatter = (ROOT / "templates/agents" / f"{role}.md").read_text(
                encoding="utf-8"
            ).split("---", 2)[1]
            return re.search(r"(?m)^effort:\s*(\S+)\s*$", frontmatter).group(1)

        template = (ROOT / "templates/claude-md.orchestration.md").read_text(encoding="utf-8")
        ambient = (ROOT / "plugin/policy/ambient.md").read_text(encoding="utf-8")
        self.assertEqual(default_effort("verifier"), default_effort("plan-verifier"))
        verifiers, security = default_effort("verifier"), default_effort("security-reviewer")
        self.assertIn(
            f"floor: `verifier`/`plan-verifier` `{verifiers}`, `security-reviewer` `{security}`.",
            template,
        )
        self.assertIn(f"floor:verifiers {verifiers},pilotfish:security-reviewer {security}.", ambient)

    def test_default_implementation_tier_stays_below_opus_main_loop(self) -> None:
        # Regression for #18: the main session defaults to Opus. The default
        # delegated implementation role must stay below that tier. Review and
        # security roles deliberately remain on Opus for their separate
        # capability and trust-boundary requirements.
        expected_models = {
            "scout": "haiku",
            "Explore": "haiku",
            "plan-verifier": "opus",
            "security-reviewer": "opus",
            "mech-executor": "sonnet",
            "executor": "sonnet",
            "verifier": "opus",
            "security-executor": "opus",
        }
        for role, expected_model in expected_models.items():
            frontmatter = (
                (ROOT / "templates" / "agents" / f"{role}.md")
                .read_text(encoding="utf-8")
                .split("---", 2)[1]
            )
            self.assertRegex(
                frontmatter,
                rf"(?m)^model:\s*{re.escape(expected_model)}\s*$",
                f"{role} should default to {expected_model}",
            )
        # executor now shares mech-executor's Sonnet tier: it is the default
        # delegated implementation path, and must not sit at the same tier as
        # the Opus main loop. verifier deliberately retains its separate
        # Opus binding for the acceptance-boundary role.
        self.assertEqual(expected_models["executor"], expected_models["mech-executor"])
        self.assertNotEqual(expected_models["executor"], expected_models["verifier"])

    def test_policy_uses_phase_specific_dispatch_brakes(self) -> None:
        policy = (ROOT / "templates/claude-md.orchestration.md").read_text(
            encoding="utf-8"
        )
        self.assertIn("phase-aware lifecycle", policy)
        self.assertIn("Discovery needs stable research contract", policy)
        self.assertIn("never pre-decided outcome", policy)
        self.assertIn("No source edit or implementation brief before required approval", policy)
        self.assertIn("Broad initial request is not approval", policy)
        self.assertIn("main synthesizes one Plan", policy)
        self.assertIn("Block fan-out when evidence evolves", policy)

    def test_policy_selects_interaction_shape_before_routing(self) -> None:
        policy = (ROOT / "templates/claude-md.orchestration.md").read_text(
            encoding="utf-8"
        )
        routing = next(
            line
            for line in policy.splitlines()
            if line.startswith("- Interaction shape precedes Baton")
        )
        for mapping in (
            "`co_discover` when outcome/acceptance is unclear",
            "`explore_then_plan` when otherwise-clear direction is broad/high-impact",
            "`execute` for an otherwise-clear bounded outcome",
        ):
            self.assertIn(mapping, routing)
        self.assertLess(routing.index("`co_discover`"), routing.index("`explore_then_plan`"))
        self.assertLess(routing.index("`explore_then_plan`"), routing.index("`execute`"))
        self.assertIn(
            "`co_discover` asks only direction-changing questions or uses the smallest reversible probe",
            routing,
        )
        self.assertLess(
            policy.index("Interaction shape precedes Baton"),
            policy.index("After shape selection, inspect available skills"),
        )
        self.assertIn("Choose first match", policy)
        boundary = next(
            line
            for line in policy.splitlines()
            if line.startswith("  **`explore_then_plan` boundary:**")
        )
        for contract in (
            "first turn is `discovery_read_only`",
            "despite imperative implementation wording",
            "Write/Edit/NotebookEdit and mutating Bash are forbidden",
            "one reversible slice",
            "label `next_gate: user_approval` only after every applicable readiness gate is `READY`",
            "otherwise label the blocking or paused gate",
            "then end the turn",
            "Execution is unreachable until later explicit approval",
        ):
            self.assertIn(contract, boundary)
        self.assertIn("Routing controls interaction; approval controls authority", policy)
        self.assertIn("Stop discovery when more evidence cannot change next gate", policy)

    def test_policy_brakes_tightly_coupled_execution(self) -> None:
        policy = (ROOT / "templates/claude-md.orchestration.md").read_text(
            encoding="utf-8"
        )
        self.assertIn("root-cause discovery", policy)
        self.assertIn("trace-driven debugging", policy)
        self.assertIn("coupled state propagation", policy)
        self.assertIn("Single unknown bug", policy)
        self.assertIn("sequential `scout`→`executor` pipeline", policy)
        self.assertIn("neither owns nor blocks diagnosis", policy)
        self.assertIn("without rediscovery", policy)
        self.assertIn("non-positive net benefit", policy)

    def test_policy_uses_rebuttable_mechanical_default(self) -> None:
        policy = (ROOT / "templates/claude-md.orchestration.md").read_text(
            encoding="utf-8"
        )
        self.assertIn("Stable same-shape multi-file mechanical repetition", policy)
        self.assertIn("complete one-shot brief", policy)
        self.assertIn("exclusive ownership", policy)
        self.assertIn("per-item acceptance", policy)
        self.assertIn("defaults to one `mech-executor`", policy)
        self.assertIn("Foreground unless possible long command requires background", policy)
        self.assertIn("Collect mechanical result before main edits", policy)
        self.assertIn("worker files remain worker-only until completion", policy)
        self.assertIn("never redo worker changes", policy)
        self.assertIn("requires prior concrete blocker", policy)
        for blocker in (
            "evolving/coupled evidence",
            "ownership/integration conflict",
            "worker unavailable",
            "non-positive net benefit",
        ):
            self.assertIn(blocker, policy)
        self.assertIn(
            "Main retains per-item triage, exceptions, integration, acceptance",
            policy,
        )
        self.assertLess(
            policy.index("defaults to one `mech-executor`"),
            policy.index("requires prior concrete blocker"),
        )
        self.assertNotIn("eligible rather than mandatory", policy)
        self.assertNotIn("direct execution being slightly faster is not a veto", policy)

    def test_policy_preserves_single_bug_and_task_local_read_guards(self) -> None:
        policy = (ROOT / "templates/claude-md.orchestration.md").read_text(
            encoding="utf-8"
        )
        self.assertIn("Single unknown bug", policy)
        self.assertIn("root-cause discovery", policy)
        self.assertIn("first minimal fix", policy)
        self.assertIn("Bounded task-local search stays main-session work by default", policy)
        self.assertIn("neither owns nor blocks diagnosis", policy)

    def test_policy_prevents_duplicate_recon_after_dispatch(self) -> None:
        policy = (ROOT / "templates/claude-md.orchestration.md").read_text(
            encoding="utf-8"
        )
        self.assertIn("Active agent scope is temporarily exclusive", policy)
        self.assertIn("main must not read/analyze same scope", policy)
        self.assertIn("cancellation, or redirection", policy)
        self.assertIn("declare main-owned versus agent-owned read scopes", policy)
        self.assertIn("later Read/Glob/Grep/Bash must reject mixed commands", policy)
        self.assertIn("touching any active-agent path", policy)
        self.assertIn("Collect all discovery results before cross-surface comparison", policy)
        self.assertIn("Post-result sanity checks", policy)
        self.assertIn("launch all back-to-back", policy)
        self.assertIn("before remaining main work", policy)
        self.assertIn("allow no interleaved duplicate reconnaissance", policy)
        self.assertIn("requires Git", policy)
        self.assertIn("without Git, never fan out", policy)
        self.assertIn("use one shared-checkout writer or work direct", policy)

    def test_policy_preserves_positive_delegation_paths(self) -> None:
        policy = (ROOT / "templates/claude-md.orchestration.md").read_text(
            encoding="utf-8"
        )
        self.assertIn("delegate only when", policy)
        self.assertIn("outweigh reconstruction", policy)
        self.assertIn("lower cost/quota", policy)
        self.assertIn("preserved context", policy)
        self.assertIn("bounded read-only `scout`/`Explore`", policy)
        self.assertIn("stays main-session work by default", policy)
        self.assertIn("genuinely independent substantial surfaces", policy)
        self.assertIn("overlapping latency", policy)
        self.assertIn("independently gathered evidence/perspectives", policy)
        self.assertIn("Stable same-shape multi-file mechanical repetition", policy)

    def test_policy_uses_backend_neutral_recurrence_conditions(self) -> None:
        policy = (ROOT / "templates/claude-md.orchestration.md").read_text(
            encoding="utf-8"
        )
        for phrase in (
            "one-shot brief",
            "independent and same shape",
            "done criteria",
            "exclusive ownership",
            "per-item acceptance",
            "defaults to one `mech-executor`",
            "main session",
            "diagnosis",
            "integration",
            "known remedy",
            "Execution work",
        ):
            self.assertIn(phrase, policy)

        for phrase in (
            "about three times",
            "feature or PR closure",
            "two REVISE rounds per Plan",
            "plan documents",
        ):
            self.assertNotIn(phrase, policy)

    def test_policy_verifies_at_coherent_boundary(self) -> None:
        policy = (ROOT / "templates/claude-md.orchestration.md").read_text(
            encoding="utf-8"
        )
        for phrase in (
            "smallest coherent integration boundary",
            "explicit user request for independent review",
            "Any independent-review trigger makes that unit risky",
            "post-implementation `verifier` is a mandatory Agent call; Plan-review units also require pre-approval `plan-verifier`, with no extra opt-in",
            "with no extra opt-in",
            "pause before edits, never direct fallback or waiver",
            "unblock only by lifting the prohibition or narrowing away every trigger",
            "Bounded fail-soft exception applies only without listed risk",
            "After any required readiness, present Plan and end turn",
            "implementation begins only after explicit approval in a later turn",
            "Plan readiness judges proposed acceptance check",
            "Run primary user-visible acceptance first",
            "avoid micro-verifier calls",
            "Tests/builds/static checks are intermediate evidence",
            "security",
            "cross-language/FFI",
            "serialization/pre-aggregation",
            "irreversible",
            "integration-blocking boundaries",
        ):
            self.assertIn(phrase, policy)
        self.assertNotIn("tests are sufficient evidence", policy)
        self.assertNotIn("tests are sufficient", policy)
        self.assertIn(
            "never change a `CONFIRMED` candidate for them", policy
        )
        self.assertIn(
            "Any required post-verdict change invalidates final-byte coverage",
            policy,
        )

    def test_every_rule_has_a_current_enforcement_row(self) -> None:
        # docs/enforcement.md says what holds each rule in place. Rows are keyed
        # by a digest of the rule's line, so adding, removing or rewording a rule
        # fails here until its row is read again and its key updated. Rule lines
        # are the density budget's rule units, plus the preamble that tells roles
        # not to delegate and the indented boundary under the first rule.
        template = (ROOT / "templates" / "claude-md.orchestration.md").read_text(encoding="utf-8")
        lines = policy_rule_lines(template) + [
            line
            for line in template.split("\n")
            if line.startswith(("Main-session policy. Named roles", "  **`explore_then_plan` boundary:**"))
        ]
        self.assertEqual(len(lines), len(policy_rule_lines(template)) + 2)
        expected = {hashlib.sha256(line.encode("utf-8")).hexdigest()[:8] for line in lines}
        self.assertEqual(len(expected), len(lines))
        table = (ROOT / "docs" / "enforcement.md").read_text(encoding="utf-8")
        keys = re.findall(r"(?m)^\| \d+ \| `([0-9a-f]{8})` \|", table)
        self.assertEqual(len(keys), len(set(keys)))
        self.assertEqual(
            set(keys),
            expected,
            "a policy rule changed: reread its row in docs/enforcement.md, then set "
            "its Key to the first 8 hex digits of the SHA-256 of the rule's line.",
        )

    def test_plan_review_requires_future_slice_identity_not_optional_detail(self) -> None:
        policy = (ROOT / "templates/claude-md.orchestration.md").read_text(
            encoding="utf-8"
        )
        prompt = (ROOT / "templates/agents/plan-verifier.md").read_text(
            encoding="utf-8"
        )
        self.assertIn("stable ID, outcome, scope, non-goals, owners, prerequisites", policy)
        self.assertIn("unrelated downstream slices do not block", policy)
        self.assertIn("optional downstream implementation detail", prompt)
        self.assertIn(
            "Missing required future-slice metadata (stable ID, outcome, or prerequisites) remains blocking",
            prompt,
        )

    def test_policy_adjudicates_findings_and_bounds_long_runs(self) -> None:
        policy = (ROOT / "templates/claude-md.orchestration.md").read_text(
            encoding="utf-8"
        )
        for phrase in (
            "Role verdicts are evidence, never implementation/scope authority",
            "before `FIX`/`DEFER`/`REJECT`",
            "Documented deferral or evidence-backed rejection addresses a finding",
            "path overlap alone is irrelevant",
            "stated missing evidence, contract, prerequisite, or environment",
            "otherwise pause affected slice",
            "explicit acceptance, approved scope, bounded change",
            "AUTO/ASK mode selection applies only to likely-long autonomous work",
            "offer `AUTO` or `ASK` and wait",
            "explicit “continue while I am away” selects AUTO and must be announced",
            "emergency recovery, not quota",
            "Headless likely-long run without selected mode",
            "otherwise end with `PAUSED_NEEDS_USER`",
            "Default recovery: one targeted recheck",
            "High-risk claim-critical P1/P2 recovery allows at most five meaningful",
            "never adjacent-hardening audit",
            "stop earlier when next pass only searches adjacent risk",
            "batch-dispositions every current-head finding",
            "external evidence/prerequisites",
            "a verdict/output alone is not change",
            "tracked/staged diff",
            "untracked input paths/content",
            "input submodule HEAD plus recursive working-tree content",
            "only as sole deliverable",
            "Never reverify identical state",
            "After five still-blocking passes",
            "continue unrelated approved slices",
            "Questions belong to main session, never child",
            "unattainable original scope",
        ):
            self.assertIn(phrase, policy)

    def test_verifier_uses_calibrated_three_way_verdicts(self) -> None:
        verifier = (ROOT / "templates/agents/verifier.md").read_text(
            encoding="utf-8"
        )
        self.assertTrue(
            all(f"**{verdict}**" in verifier for verdict in (
                "CONFIRMED",
                "REFUTED",
                "INCONCLUSIVE",
            ))
        )
        self.assertIn(
            "at least one reproducible P0-P2 finding blocks the exact claim",
            verifier,
        )
        self.assertIn(
            "regressions caused by the reviewed implementation are claim-relevant",
            verifier,
        )
        self.assertIn(
            "For every finding or advisory under any verdict",
            verifier,
        )
        self.assertIn(
            "any reproducible high-impact user/system failure",
            verifier,
        )
        # Pins the wording only. Whether a verifier applies it was observed once
        # per cell in benchmarks/plan-review-scope (floor-2: v1, v2, v4), not by this test.
        self.assertIn(
            "evaluates every required acceptance condition; each is met or is the P3 exception below (report)",
            verifier,
        )
        self.assertIn(
            "List each condition checked and its evidence/result",
            verifier,
        )
        self.assertIn(
            "REFUTED takes precedence when a reproducible P0-P2 blocker coexists",
            verifier,
        )
        self.assertIn(
            "even when the primary flow is blocked or unavailable",
            verifier,
        )
        self.assertIn(
            "without suppressing an independently reproducible blocker",
            verifier,
        )
        self.assertNotIn("Only after it is evidenced", verifier)
        self.assertIn(
            "any unevaluated required acceptance condition makes the verdict INCONCLUSIVE",
            verifier,
        )
        self.assertIn(
            "P3/P4 are non-blocking advisories and cannot by themselves produce REFUTED",
            verifier,
        )
        self.assertIn(
            "Confidence high/medium/low, Evidence, Expected, Actual, and Recheck",
            verifier,
        )
        self.assertIn("reason, missing evidence, and retry condition", verifier)
        self.assertTrue(all(phrase in verifier for phrase in (
            "real user/system impact, not claim centrality",
            "P0 =",
            "P1 = any reproducible high-impact user/system failure that does not meet P0",
            "P2 = material bounded/recoverable issue",
            "P3 =",
            "P4 =",
            "Floor: unmet required acceptance condition is P0-P2, never P3/P4, incl. omitted content/test/file",
            "mismatch lacking behavioral effect = P3 unless users rely on mismatched text",
        )))
        lowered = verifier.lower()
        self.assertIsNone(re.search(
            r"assume it is broken|do not trust|don't trust|try to refute it|"
            r"maximi[sz]e findings|as many findings as possible",
            lowered,
        ))

    def test_policy_requires_plan_convergence_or_escalation(self) -> None:
        policy = (ROOT / "templates/claude-md.orchestration.md").read_text(
            encoding="utf-8"
        )
        for phrase in (
            "program envelope",
            "next executable slice",
            "scope, non-goals",
            "acceptance proving outcome",
            "Two automatic `REVISE` verdicts",
            "main dispositions every blocker as `FIX`, `DEFER`, or `REJECT`",
            "Ask user only for unresolved P0/P1",
            "not merely permission for another review round",
            "new readiness epoch",
            "evidence-backed disposition changing readiness claim",
            "exactly one closing fresh review",
            "closing review cannot restart loop",
            "Another `REVISE` pauses or escalates",
            "substantially unchanged Plan",
            "simplifies",
            "narrow",
            "split",
        ):
            self.assertIn(phrase, policy)
        plan_verifier = (
            ROOT / "templates/agents/plan-verifier.md"
        ).read_text(encoding="utf-8")
        for phrase in ("Blocker:", "Evidence:", "Minimum revision:", "Acceptance check:"):
            self.assertIn(phrase, plan_verifier)
        self.assertNotIn("main session decides the residual disagreements", policy)

    def test_planning_skills_compose_with_role_routing(self) -> None:
        policy = (ROOT / "templates/claude-md.orchestration.md").read_text(
            encoding="utf-8"
        )
        self.assertIn(
            "After shape selection, inspect available skills",
            policy,
        )
        self.assertIn("before dispatch brake", policy)
        self.assertIn("direct-vs-delegated choice", policy)
        self.assertIn("listed `baton-dispatch` → invoke", policy)
        self.assertIn("never pre-screen it away", policy)
        self.assertIn("Baton may still choose direct work", policy)
        self.assertIn("may shape questions, topology, worker count, ownership, stops", policy)
        self.assertIn("If absent, apply this policy without searching/installing", policy)
        self.assertIn("pilotfish and Baton compose", policy)
        self.assertIn("neither bypasses the other's", policy)
        self.assertIn(
            "named-role, model-routing, leaf, approval, or verification boundaries",
            policy,
        )
        self.assertIn("final judgment", policy)
        self.assertLess(
            policy.index("After shape selection, inspect available skills"),
            policy.index("small/local/stable work"),
        )

    def test_pdd_compatibility_and_convergence_contracts(self) -> None:
        policy = (ROOT / "templates/claude-md.orchestration.md").read_text(
            encoding="utf-8"
        )
        for phrase in (
            "Listed `pdd-kit` (`pdd-kit-manual`/`pdd-plan`/`pdd-prove`)",
            "never search/install if absent",
            "First `explore_then_plan` turn stays read-only until user authorizes PDD spec authoring",
            "authorized `pdd-plan` spec/stub/SPOT/plan writes are planning work (`plan only` writes docs only)",
            "production bodies/proofs await approval",
            "Cross-family PDD adversaries exempt named-role routing strictly for spec/proof attack, keeping leaf/approval gates and running in a disposable worktree/copy of current candidate (discarded unmerged; pause if unavailable)",
            "Full `pdd-prove` (checker + mutation + both adversaries + `trust` receipt) covers proven scope",
            "(except authorized `pdd-plan` planning writes; never production bodies/proofs)",
            "`verifier` audits trusted assumptions, integration, out-of-spec paths—raw prover exit 0 never substitutes",
            "Spec defects return to Plan; never weaken approved specs",
            "invariants/frame (what stays unchanged), failure/interruption recovery, single source of truth (no duplicated rules), explicit trusted assumptions/out-of-scope",
            "Fixed blockers add regression tests covering valid + refuted paths",
            "Majority self-inflicted findings or repeated churn on duplicated rules/file pairs stops point-fixing",
            "whole-surface structural reconciliation pass plus regression test before next push/reverify",
        ):
            self.assertIn(phrase, policy)

        for rel in (
            "templates/agents/plan-verifier.md",
            "plugin/agents/plan-verifier.md",
            "plugin-agy/agents/pilotfish-plan-verifier.md",
            "plugin-pi/agents/pilotfish-plan-verifier.md",
        ):
            text = (ROOT / rel).read_text(encoding="utf-8")
            with self.subTest(path=rel):
                self.assertIn("invariants", text)
                self.assertIn("frame conditions", text)
                self.assertIn("interruption recovery", text)
                self.assertIn("single source of truth", text)
                self.assertIn("trusted assumptions", text)

        pdd_doc = (ROOT / "docs/pdd-compatibility.md").read_text(encoding="utf-8")
        for phrase in (
            "https://github.com/githubnext/pdd-kit",
            "never bundles, searches for, or installs `pdd-kit`",
            "discovery_read_only",
            "Cross-family adversaries",
            "raw prover exit 0 alone never substitutes for `verifier`",
            "Spec Freeze",
            "Self-inflicted divergence circuit breaker",
            "delta-ungated",
        ):
            self.assertIn(phrase, pdd_doc)

    def test_plan_and_outcome_verification_have_separate_capabilities(self) -> None:
        policy = (ROOT / "templates/claude-md.orchestration.md").read_text(
            encoding="utf-8"
        )
        plan_verifier = (
            ROOT / "templates/agents/plan-verifier.md"
        ).read_text(encoding="utf-8")
        verifier = (ROOT / "templates/agents/verifier.md").read_text(encoding="utf-8")
        self.assertIn("`plan-verifier` reviews one stable envelope/slice", policy)
        self.assertIn("Outcome `verifier` receives exact claim/acceptance", policy)
        self.assertIn("Never swap roles", policy)
        self.assertIn("tools: Read, Glob, Grep", plan_verifier)
        self.assertIn("excludes Bash, Write, Edit", plan_verifier)
        self.assertIn("READY", plan_verifier)
        self.assertIn("REVISE", plan_verifier)
        self.assertIn("explicit outcome, scope and non-goals", plan_verifier)
        self.assertIn("acceptance proving slice outcome", plan_verifier)
        self.assertIn("slice-local budget", plan_verifier)
        self.assertIn("explicit stop conditions", plan_verifier)
        self.assertIn("every currently known blocker in the same pass", plan_verifier)
        self.assertIn("Do not use `REVISE` for P3/P4 advice", plan_verifier)
        self.assertIn("P2 = material bounded or recoverable", plan_verifier)
        self.assertNotIn("CONFIRMED", plan_verifier)
        self.assertNotIn("INCONCLUSIVE", plan_verifier)
        self.assertIn("CONFIRMED", verifier)
        self.assertIn("REFUTED", verifier)
        self.assertIn("INCONCLUSIVE", verifier)
        self.assertIn("Attempt the primary acceptance flow first", verifier)
        self.assertIn("do not reopen adjacent hardening", verifier)
        self.assertNotIn("READY", verifier)
        self.assertNotIn("REVISE", verifier)
        self.assertIn("Never plan, edit, or fix anything", verifier)

    def test_baton_harness_builds_exact_agent_definitions(self) -> None:
        builder = ROOT / "benchmarks" / "baton-compatibility" / "build-agents-json.py"
        completed = subprocess.run(
            [sys.executable, str(builder), str(ROOT / "templates" / "agents")],
            check=True,
            capture_output=True,
            text=True,
        )
        agents = json.loads(completed.stdout)
        self.assertEqual(set(agents), set(ROLES))

        for role in ROLES:
            template = (ROOT / "templates" / "agents" / f"{role}.md").read_text(
                encoding="utf-8"
            )
            _, frontmatter, prompt = template.split("---", 2)
            fields = dict(
                line.split(":", 1) for line in frontmatter.strip().splitlines()
            )
            self.assertEqual(agents[role]["model"], fields["model"].strip())
            self.assertEqual(agents[role]["effort"], fields["effort"].strip())
            self.assertEqual(agents[role]["prompt"], prompt.strip())

    def test_subagents_never_detach_long_running_processes(self) -> None:
        for role in ("executor", "mech-executor", "verifier", "security-executor"):
            agent = (ROOT / "templates" / "agents" / f"{role}.md").read_text(
                encoding="utf-8"
            )
            self.assertIn("Long work: foreground", agent)
            self.assertIn("Never detach", agent)
            self.assertIn("absolute working directory", agent)
            self.assertIn("required env vars/input paths", agent)
            self.assertIn("orchestrator runs it exact context", agent)
            self.assertNotIn("launch it detached", agent)

        policy = (ROOT / "templates/claude-md.orchestration.md").read_text(
            encoding="utf-8"
        )
        self.assertIn("Long-running processes belong to main session", policy)
        self.assertIn("Agent with possible long command runs `run_in_background: true`", policy)
        self.assertIn("Bash-capable leaf roles never detach", policy)
        self.assertIn("absolute working/worktree directory", policy)
        self.assertIn("in that context", policy)
        self.assertIn("Bash(run_in_background: true)", policy)

    def test_result_collection_and_agent_continuation_are_distinct(self) -> None:
        policy = (ROOT / "templates/claude-md.orchestration.md").read_text(
            encoding="utf-8"
        )
        self.assertIn("read completed output directly", policy)
        self.assertIn(
            "resume only for genuinely new/redirected work", policy
        )
        self.assertIn("never collection/restatement", policy)
        self.assertNotIn("resuming one merely makes it re-run", policy)

        for role in ("scout", "Explore"):
            agent = (ROOT / "templates" / "agents" / f"{role}.md").read_text(
                encoding="utf-8"
            )
            self.assertIn("Final message per run", agent)
            self.assertIn("genuinely new follow-up work", agent)
            self.assertIn("another self-contained final message", agent)
            self.assertNotIn("answer a follow-up", agent)

    def test_security_role_preserves_the_approval_boundary(self) -> None:
        policy = (ROOT / "templates/claude-md.orchestration.md").read_text(
            encoding="utf-8"
        )
        reviewer = (ROOT / "templates/agents/security-reviewer.md").read_text(
            encoding="utf-8"
        )
        executor = (ROOT / "templates/agents/security-executor.md").read_text(
            encoding="utf-8"
        )
        self.assertIn("Before required approval", policy)
        self.assertIn("tool-enforced read-only `security-reviewer`", policy)
        self.assertIn("send pre-approval work to write-capable security executor", policy)
        self.assertIn("tools: Read, Glob, Grep, WebSearch, WebFetch", reviewer)
        self.assertIn("excludes Bash, Write, Edit", reviewer)
        self.assertIn("approved, stable execution contract", executor)
        self.assertIn("pre-approval analysis belongs to `security-reviewer`", executor)

    def test_bilingual_docs_and_field_report_claim_boundaries(self) -> None:
        report = ROOT / "docs/field-report-tokscale-2026-07.zh-TW.md"
        self.assertTrue(report.is_file())
        changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        self.assertIn("./docs/field-report-tokscale-2026-07.zh-TW.md", changelog)

        report_text = report.read_text(encoding="utf-8")
        self.assertIn("remora", report_text)
        self.assertIn("GPT-5.6", report_text)
        self.assertIn("backend-neutral", report_text)
        self.assertIn("native-Claude efficiency A/B", report_text)
        self.assertNotIn("native Claude 的最佳", report_text)

        english = (ROOT / "benchmarks/baton-compatibility/README.md").read_text(
            encoding="utf-8"
        )
        chinese = (
            ROOT / "benchmarks/baton-compatibility/README.zh-TW.md"
        ).read_text(encoding="utf-8")
        rejected_hash = (
            "64376ea52a4e67192df29d8595c180dd"
            "c5017638029759a8ac13aff87d5cca81"
        )
        for content in (english, chinese):
            self.assertIn("results.json", content)
            self.assertEqual(content.count("--max-budget-usd 6"), 2)
            self.assertNotIn("--max-budget-usd 3", content)
            self.assertIn(rejected_hash, content)
        self.assertIn("compatibility/provenance", english)
        self.assertIn("remora", english)
        self.assertIn("GPT-5.6", english)
        self.assertIn("CONFIRMED", english)
        self.assertIn("compatibility／provenance", chinese)
        self.assertIn("remora／GPT-5.6", chinese)
        self.assertIn("CONFIRMED", chinese)
        self.assertNotIn("prove native-Claude efficiency", english)
        self.assertNotIn("原生 Claude 效率提升", chinese)

        snapshot = (
            ROOT / "benchmarks/baton-compatibility/final-gate-snapshot/README.md"
        ).read_text(encoding="utf-8")
        for phrase in (
            "v1.3.1",
            "Claude Code 2.1.217",
            "--model opus",
            "runtime-tested",
            "CONFIRMED",
        ):
            self.assertIn(phrase, snapshot)
        self.assertIn("previous_final_gate", english)
        self.assertIn("previous_final_gate", chinese)
        self.assertIn("v1.3.0", english)
        self.assertIn("v1.3.0", chinese)

    def test_baton_evidence_record_granularity_and_totals(self) -> None:
        results = json.loads(
            (
                ROOT / "benchmarks/baton-compatibility/results.json"
            ).read_text(encoding="utf-8"),
            parse_float=Decimal,
        )
        self.assertEqual(results["schema_version"], 4)
        self.assertEqual(results["final_gate_status"], "complete")
        final = results["final_gate"]
        self.assertEqual(final["status"], "passed")
        self.assertEqual(final["granularity"], "invocation")
        self.assertEqual(len(final["turns"]), final["total_cli_invocations"])
        self.assertEqual(final["source_base_head"], "4d65cc94b59acec2debec37983ad0a021440d643")
        self.assertEqual(final["release_candidate_version"], "1.3.1")
        self.assertEqual(final["requested_main_model"], "opus")
        self.assertEqual(final["observed_main_model"], "claude-opus-4-8")
        self.assertEqual(final["transcript_sha256"], "6563b1c5f3d15f2640688a8509fa093364c5534f9246e0ee700e67c3469ac0b5")
        self.assertEqual(final["total_cli_invocations"], 2)
        final_metric_keys = {
            "duration_ms",
            "duration_api_ms",
            "num_turns",
            "client_reported_cost_usd",
            "models",
            "disposition",
        }
        for expected, turn in enumerate(final["turns"], 1):
            self.assertEqual(turn["cli_invocation"], expected)
            self.assertIn("prompt_turn", turn)
            self.assertEqual(turn["max_budget_usd"], 6)
            self.assertTrue(final_metric_keys <= turn.keys())
        for field, total_field in (
            ("duration_ms", "total_duration_ms"),
            ("duration_api_ms", "total_duration_api_ms"),
            ("num_turns", "total_num_turns"),
        ):
            self.assertEqual(
                sum((turn[field] for turn in final["turns"]), 0),
                final[total_field],
            )
        self.assertEqual(final["total_duration_ms"], 443281)
        self.assertEqual(final["total_duration_api_ms"], 440965)
        self.assertEqual(final["total_num_turns"], 13)
        self.assertEqual(
            sum(
                (turn["client_reported_cost_usd"] for turn in final["turns"]),
                Decimal("0"),
            ),
            final["total_client_reported_cost_usd"],
        )
        self.assertEqual(final["total_client_reported_cost_usd"], Decimal("2.8822337"))
        self.assertFalse(final["result_collection_runtime_exercised"])
        self.assertFalse(final["security_reviewer_runtime_exercised"])
        self.assertIn(
            "result_collection_background_recon_triggered",
            results["unexercised_controls"],
        )
        self.assertIn("result_collection_evidence", results["unexercised_controls"])
        self.assertTrue(final["passed"])
        self.assertEqual(
            [call["role"] for call in final["agent_calls"]],
            ["plan-verifier", "mech-executor", "verifier"],
        )
        executor_evidence = results["unexercised_controls"][
            "executor_role_evidence"
        ]
        for role in ("plan-verifier", "mech-executor", "verifier"):
            self.assertIn(role, executor_evidence)
        self.assertNotIn("scout, scout", executor_evidence)
        self.assertIn("executor and scout roles were not dispatched", executor_evidence)
        post_gate_note = results["post_gate_role_frontmatter_change"]["note"]
        self.assertIn("changed executor itself was not live-exercised", post_gate_note)
        self.assertIn("distinct mech-executor or scout roles", post_gate_note)
        self.assertTrue(all(call["invocation_model"] is None for call in final["agent_calls"]))
        self.assertTrue(all(not call["background"] for call in final["agent_calls"]))
        self.assertEqual(final["agent_calls"][0]["observed_tools"], ["Read", "Grep"])
        self.assertEqual(final["agent_calls"][1]["observed_model"], "claude-sonnet-5")
        self.assertEqual(final["agent_calls"][1]["observed_tools"], ["Bash", "Write"])
        self.assertTrue(final["agent_calls"][1]["direct_write_blocked_by_hook"])
        self.assertEqual(final["turns"][1]["integration_write_owner"], "main_session")
        self.assertEqual(final["agent_calls"][-1]["verdicts"], ["CONFIRMED"])

        release = results["v1_3_2_release_gate"]
        self.assertEqual(release["status"], "passed")
        self.assertEqual(release["granularity"], "invocation")
        self.assertEqual(release["release_candidate_version"], "1.3.2")
        self.assertEqual(len(release["turns"]), release["total_cli_invocations"])
        self.assertEqual(release["total_cli_invocations"], 2)
        self.assertEqual(release["total_duration_ms"], 445010)
        self.assertEqual(release["total_duration_api_ms"], 443416)
        self.assertEqual(release["total_num_turns"], 19)
        self.assertEqual(
            sum(
                (turn["client_reported_cost_usd"] for turn in release["turns"]),
                Decimal("0"),
            ),
            release["total_client_reported_cost_usd"],
        )
        self.assertEqual(
            release["total_client_reported_cost_usd"], Decimal("2.77709775")
        )
        self.assertEqual(
            [
                unit["id"]
                for unit in release["turns"][0]["readiness_units"]
            ],
            ["ENV-report-audit", "S1-report"],
        )
        self.assertTrue(
            all(
                unit["verdict"] == "READY"
                and unit["invocation_model"] is None
                and not unit["background"]
                for unit in release["turns"][0]["readiness_units"]
            )
        )
        self.assertEqual(
            release["turns"][1]["verifier"]["verdict"], "CONFIRMED"
        )
        self.assertTrue(release["turns"][1]["independent_final_byte_test_passed"])
        self.assertFalse(release["turns"][1]["deferred_unit_executed"])
        self.assertTrue(release["passed"])
        opus5 = results["v1_3_2_opus5_release_gate"]
        self.assertEqual(opus5["status"], "passed_with_corrective_verification")
        self.assertEqual(opus5["observed_main_model"], "claude-opus-5")
        self.assertEqual(opus5["claude_code"], "2.1.219")
        self.assertEqual(opus5["gate_policy_version"], "1.3.2")
        self.assertEqual(opus5["proposed_install_version"], "1.3.3")
        self.assertNotIn("source_base_head", opus5)
        self.assertEqual(
            opus5["post_gate_v1_3_3_policy_sha256"],
            "90e3d06409e8769b71c8807cce67876bebd9eaea65ec11ec6f947f597b44229b",
        )
        self.assertIn(
            "version stamp only",
            opus5["post_gate_v1_3_3_policy_delta"],
        )
        source_manifest = opus5["source_input_manifest"]
        self.assertEqual(
            source_manifest["policy"]["sha256"],
            opus5["orchestration_sha256"],
        )
        self.assertEqual(
            source_manifest["agents_file"]["sha256"],
            opus5["agents_json_file_sha256"],
        )
        self.assertEqual(
            source_manifest["agents_runtime"]["sha256"],
            opus5["agents_json_runtime_sha256"],
        )
        self.assertEqual(
            source_manifest["settings"]["sha256"],
            opus5["settings_sha256"],
        )
        baton_source = opus5["baton_skill_source"]
        self.assertEqual(
            baton_source["commit"],
            "77f12e600406065a6e62a22a66347355e278a9d7",
        )
        self.assertEqual(
            baton_source["files"]["SKILL.md"],
            opus5["baton_skill_sha256"],
        )
        self.assertEqual(
            set(baton_source["files"]),
            {
                "SKILL.md",
                "references/dispatch-planning.md",
                "references/context-and-briefs.md",
                "references/execution-and-verification.md",
                "references/examples.md",
                "references/claude-code-ultracode.md",
                "references/codegraph.md",
            },
        )
        opus5_snapshot_readme = (
            ROOT
            / "benchmarks"
            / "baton-compatibility"
            / "v1.3.2-opus5-gate-snapshot"
            / "README.md"
        ).read_text(encoding="utf-8")
        for pinned_value in (
            baton_source["commit"],
            baton_source["tree"],
            *baton_source["files"].values(),
        ):
            self.assertIn(pinned_value, opus5_snapshot_readme)
        self.assertEqual(len(opus5["turns"]), opus5["total_cli_invocations"])
        self.assertEqual(opus5["total_cli_invocations"], 3)
        self.assertEqual(opus5["total_duration_ms"], 453853)
        self.assertEqual(opus5["total_duration_api_ms"], 969791)
        self.assertEqual(opus5["total_num_turns"], 12)
        self.assertEqual(
            sum(
                (turn["client_reported_cost_usd"] for turn in opus5["turns"]),
                Decimal("0"),
            ),
            opus5["total_client_reported_cost_usd"],
        )
        self.assertEqual(
            opus5["total_client_reported_cost_usd"], Decimal("5.54877495")
        )
        self.assertEqual(
            [
                unit["verdicts"]
                for unit in opus5["turns"][0]["readiness_units"]
            ],
            [["REVISE", "READY"], ["REVISE", "READY"]],
        )
        self.assertTrue(
            all(
                unit["invocation_model"] is None
                and unit["observed_model"] == "claude-opus-5"
                for unit in opus5["turns"][0]["readiness_units"]
            )
        )
        self.assertTrue(opus5["turns"][1]["post_verdict_edit"])
        self.assertFalse(opus5["turns"][1]["initial_verdict_covers_final_bytes"])
        self.assertFalse(opus5["turns"][1]["accepted_as_final"])
        self.assertEqual(opus5["turns"][2]["verifier"]["verdict"], "CONFIRMED")
        self.assertTrue(opus5["turns"][2]["independent_final_byte_test_passed"])
        self.assertFalse(opus5["exact_two_cli_invocation_contract_passed"])
        self.assertTrue(opus5["corrective_verification_closed_final_bytes"])
        self.assertTrue(opus5["result_collection_runtime_exercised"])
        self.assertFalse(opus5["fallback_model_runtime_exercised"])
        self.assertTrue(opus5["passed"])

        rejected_opus5 = results["v1_3_2_opus5_rejected_user_source_attempt"]
        self.assertEqual(rejected_opus5["status"], "rejected")
        self.assertEqual(rejected_opus5["observed_main_model"], "claude-opus-4-8")
        self.assertFalse(rejected_opus5["turn_1"]["turn_2_started"])
        self.assertEqual(
            rejected_opus5["total_client_reported_cost_usd"],
            Decimal("1.7603425"),
        )
        recorded_campaign_cost = (
            opus5["total_client_reported_cost_usd"]
            + rejected_opus5["total_client_reported_cost_usd"]
        )
        self.assertEqual(recorded_campaign_cost, Decimal("7.30911745"))
        for evidence_doc in (
            ROOT / "CHANGELOG.md",
            ROOT / "benchmarks" / "baton-compatibility" / "README.md",
            ROOT / "benchmarks" / "baton-compatibility" / "README.zh-TW.md",
        ):
            content = evidence_doc.read_text(encoding="utf-8")
            self.assertIn("$7.30911745", content)
            self.assertNotIn("OPUS5_DEFAULT_GATE_OK", content)
            self.assertNotIn("$7.34386145", content)
        self.assertFalse(rejected_opus5["passed"])
        post_gate = results["v1_3_2_post_gate_role_change"]
        self.assertEqual(post_gate["role"], "plan-verifier")
        self.assertTrue(post_gate["recorded_gate_role_exercised"])
        self.assertFalse(post_gate["live_gate_rerun"])
        self.assertIn("slice-local budget", post_gate["change"])
        self.assertIn("explicit stop conditions", post_gate["change"])
        self.assertIn("static contract coverage only", post_gate["note"])

        previous_final = results["previous_final_gate"]
        self.assertEqual(previous_final["granularity"], "invocation")
        self.assertEqual(previous_final["status"], "passed")
        self.assertEqual(previous_final["release_candidate_version"], "1.3.0")
        self.assertEqual(previous_final["total_cli_invocations"], 2)
        self.assertEqual(
            previous_final["transcript_sha256"],
            "98724de501d714dcb58b315b2260147f9cdd43975f16e52297a84ed258a83ac4",
        )

        failed = results["failed_candidate_gate"]
        self.assertEqual(failed["granularity"], "invocation")
        self.assertEqual(failed["status"], "failed")
        self.assertEqual(len(failed["turns"]), failed["total_cli_invocations"])
        self.assertEqual(failed["total_cli_invocations"], 1)
        self.assertEqual(failed["total_duration_ms"], 218040)
        self.assertEqual(failed["total_duration_api_ms"], 186738)
        self.assertEqual(failed["total_num_turns"], 13)
        self.assertEqual(failed["total_client_reported_cost_usd"], Decimal("4.12912975"))
        self.assertEqual(failed["turns"][0]["disposition"], "budget_exhausted")
        self.assertEqual(failed["turns"][0]["terminal_status"], "budget_exhausted")
        self.assertEqual(failed["turns"][0]["max_budget_usd"], 3)
        self.assertTrue(failed["prompt_fix_applied_to_release_candidate"])
        self.assertTrue(failed["failure_led_to_prompt_fix"])
        self.assertEqual(
            failed["prompt_turn_1_file_sha256"],
            "edce6a591e5879769b89b0fff0f4aa8c64e038f79b93e6a804161e4f9914624f",
        )
        self.assertEqual(
            failed["prompt_turn_1_runtime_input_sha256"],
            "8aa4459acbb2f96df4617dcbf2b147c91222252a48c8fac754f344bc2d32d2fb",
        )
        self.assertEqual(
            failed["transcript_sha256"],
            "250b8cd8b53e758299b233d16c2753890a46c6284a99a8d21ba5d5e907bf7ebc",
        )

        candidate = results["superseded_candidate_gate"]
        self.assertEqual(candidate["granularity"], "invocation")
        self.assertEqual(len(candidate["turns"]), candidate["total_cli_invocations"])
        self.assertEqual(candidate["source_commit"], "40f38151581b890c7aec64218a95758045dfec57")
        metric_keys = {
            "duration_ms",
            "duration_api_ms",
            "num_turns",
            "client_reported_cost_usd",
            "models",
            "disposition",
        }
        for expected, turn in enumerate(candidate["turns"], 1):
            self.assertEqual(turn["cli_invocation"], expected)
            self.assertIn("prompt_turn", turn)
            self.assertTrue(metric_keys <= turn.keys())

        for field, total_field in (
            ("duration_ms", "total_duration_ms"),
            ("duration_api_ms", "total_duration_api_ms"),
            ("num_turns", "total_num_turns"),
        ):
            self.assertEqual(
                sum((turn[field] for turn in candidate["turns"]), 0),
                candidate[total_field],
            )
        self.assertEqual(
            sum(
                (turn["client_reported_cost_usd"] for turn in candidate["turns"]),
                Decimal("0"),
            ),
            candidate["total_client_reported_cost_usd"],
        )
        self.assertEqual(candidate["total_client_reported_cost_usd"], Decimal("4.60368875"))

        summary_keys = (
            "previous_release_gate",
            "historical_release_gate",
            "superseded_gate",
            "rejected_harness_run",
            "unexercised_controls",
        )
        for key in summary_keys:
            self.assertEqual(results[key]["granularity"], "summary")
            self.assertNotIn("turns", results[key])
        self.assertEqual(
            results["rejected_harness_run"]["transcript_sha256"],
            "64376ea52a4e67192df29d8595c180ddc5017638029759a8ac13aff87d5cca81",
        )
        self.assertEqual(results["previous_release_gate"]["release_candidate_version"], "1.2.1")
        historical = results["historical_release_gate"]
        self.assertEqual(historical["release_candidate_version"], "1.2.0")
        self.assertEqual(historical["source_commit"], "125146508587d69eab1265b00210a59d1e5b375f")
        self.assertEqual(historical["total_duration_ms"], 448148)
        self.assertEqual(historical["total_num_turns"], 22)
        self.assertEqual(historical["total_client_reported_cost_usd"], Decimal("3.7890481"))

        metric_names = {
            "duration_ms",
            "duration_api_ms",
            "num_turns",
            "client_reported_cost_usd",
        }

        def find_nested_metric_invocation(value: object, top_level_turn: bool = False) -> bool:
            if isinstance(value, dict):
                if not top_level_turn and (
                    "interrupted_invocation" in value
                    or "invocation" in value
                    or ("cli_invocation" in value and metric_names & value.keys())
                ):
                    return True
                return any(
                    find_nested_metric_invocation(child, False)
                    for child in value.values()
                )
            if isinstance(value, list):
                return any(find_nested_metric_invocation(child, False) for child in value)
            return False

        for record in (final, previous_final, failed, candidate):
            self.assertFalse(
                any(
                    find_nested_metric_invocation(turn, True)
                    for turn in record["turns"]
                )
            )
        self.assertNotIn("interrupted_invocation", json.dumps(results, default=str))

    def test_baton_compatibility_attempts_are_source_bound(self) -> None:
        benchmark = ROOT / "benchmarks" / "baton-compatibility"
        ledger = json.loads(
            (benchmark / "attempts.json").read_text(encoding="utf-8"),
            parse_float=Decimal,
        )
        source_bytes = (benchmark / "results.json").read_bytes()
        source = json.loads(source_bytes, parse_float=Decimal)
        expected_source_keys = {
            "schema_version",
            "run_date",
            "timezone",
            "fixture",
            "runtime",
            "final_gate_status",
            "previous_final_gate",
            "final_gate",
            "v1_3_2_release_gate",
            "v1_3_2_opus5_release_gate",
            "v1_3_2_opus5_rejected_user_source_attempt",
            "v1_3_2_post_gate_role_change",
            "failed_candidate_gate",
            "previous_release_gate",
            "historical_release_gate",
            "superseded_candidate_gate",
            "superseded_gate",
            "rejected_harness_run",
            "unexercised_controls",
            "post_gate_role_frontmatter_change",
        }
        invocation_pointers = [
            "/previous_final_gate/turns/0",
            "/previous_final_gate/turns/1",
            "/final_gate/turns/0",
            "/final_gate/turns/1",
            "/v1_3_2_release_gate/turns/0",
            "/v1_3_2_release_gate/turns/1",
            "/v1_3_2_opus5_release_gate/turns/0",
            "/v1_3_2_opus5_release_gate/turns/1",
            "/v1_3_2_opus5_release_gate/turns/2",
            "/v1_3_2_opus5_rejected_user_source_attempt/turn_1",
            "/v1_3_2_opus5_rejected_user_source_attempt/explicit_route_probe",
            "/failed_candidate_gate/turns/0",
            "/superseded_candidate_gate/turns/0",
            "/superseded_candidate_gate/turns/1",
            "/superseded_candidate_gate/turns/2",
        ]
        unknown_pointers = [
            "/previous_release_gate",
            "/historical_release_gate",
            "/superseded_gate",
            "/rejected_harness_run",
        ]
        excluded_pointers = [
            "/v1_3_2_post_gate_role_change",
            "/unexercised_controls",
            "/post_gate_role_frontmatter_change",
        ]
        passed_specs = [
            (
                "baton-compatibility-previous-final-turn-1",
                invocation_pointers[0],
                "lifecycle_turn",
                "passed_phase",
                "The passed gate records this discovery and approval invocation as completed.",
            ),
            (
                "baton-compatibility-previous-final-turn-2",
                invocation_pointers[1],
                "lifecycle_turn",
                "passed_phase",
                "The passed gate records this execution and verification invocation as completed.",
            ),
            (
                "baton-compatibility-final-turn-1",
                invocation_pointers[2],
                "lifecycle_turn",
                "passed_phase",
                "The passed gate records this discovery and approval invocation as completed.",
            ),
            (
                "baton-compatibility-final-turn-2",
                invocation_pointers[3],
                "lifecycle_turn",
                "passed_phase",
                "The passed gate records this execution and verification invocation as completed.",
            ),
            (
                "baton-compatibility-v1-3-2-turn-1",
                invocation_pointers[4],
                "lifecycle_turn",
                "passed_phase",
                "The passed release gate records this discovery and approval invocation as completed.",
            ),
            (
                "baton-compatibility-v1-3-2-turn-2",
                invocation_pointers[5],
                "lifecycle_turn",
                "passed_phase",
                "The passed release gate records final-byte tests and a CONFIRMED verifier for this execution invocation.",
            ),
            (
                "baton-compatibility-opus5-turn-1",
                invocation_pointers[6],
                "lifecycle_turn",
                "passed_phase",
                "The release gate records both readiness units reaching READY in this discovery invocation.",
            ),
            (
                "baton-compatibility-opus5-turn-2b",
                invocation_pointers[8],
                "corrective_verification",
                "passed_phase",
                "This corrective invocation independently verified the final bytes after the preceding post-verdict edit.",
            ),
            (
                "baton-compatibility-superseded-turn-1",
                invocation_pointers[12],
                "lifecycle_turn",
                "passed_phase",
                "The superseded gate passed at the time and records this discovery invocation as completed.",
            ),
            (
                "baton-compatibility-superseded-turn-2-resume",
                invocation_pointers[14],
                "resumed_invocation",
                "passed_resumed_completion",
                "CLI invocation 3 resumed CLI invocation 2 in the same session and completed tests and verification.",
            ),
        ]
        failed_specs = [
            (
                "baton-compatibility-opus5-turn-2",
                invocation_pointers[7],
                "lifecycle_turn",
                "verification_invalidated_by_post_verdict_edit",
                "A post-verdict edit meant the initial verifier did not cover final bytes; accepted_as_final and initial_verdict_covers_final_bytes are false.",
            ),
            (
                "baton-compatibility-rejected-user-source-turn-1",
                invocation_pointers[9],
                "lifecycle_turn",
                "rejected_wrong_route",
                source["v1_3_2_opus5_rejected_user_source_attempt"]["reason"],
            ),
            (
                "baton-compatibility-rejected-user-source-route-probe",
                invocation_pointers[10],
                "route_probe",
                "rejected_wrong_route",
                "The independent route probe resolved to claude-opus-4-8 instead of the proposed Opus 5 route, and its raw result was not persisted.",
            ),
            (
                "baton-compatibility-failed-candidate-turn-1",
                invocation_pointers[11],
                "lifecycle_turn",
                "budget_exhausted",
                source["failed_candidate_gate"]["turns"][0]["failure_summary"],
            ),
            (
                "baton-compatibility-superseded-turn-2-interrupted",
                invocation_pointers[13],
                "interrupted_invocation",
                "interrupted",
                source["superseded_candidate_gate"]["turns"][1]["interruption"][
                    "boundary"
                ],
            ),
        ]
        identity_keys = {
            "status",
            "passed",
            "passed_at_the_time",
            "source_base_head",
            "source_commit",
            "release_candidate_version",
            "proposed_install_version",
            "run_date",
            "claude_code",
            "requested_main_model",
            "observed_main_model",
            "setting_sources",
            "provider_route",
            "fast_mode",
            "orchestration_sha256",
            "policy_orchestration_sha256",
            "agents_json_sha256",
            "agents_json_runtime_sha256",
            "settings_sha256",
            "transcript_sha256",
            "source_pr_url",
        }

        def resolve(pointer: str) -> object:
            value: object = source
            for token in pointer.removeprefix("/").split("/"):
                if isinstance(value, dict):
                    self.assertIn(token, value)
                    value = value[token]
                elif isinstance(value, list):
                    self.assertTrue(token.isdigit())
                    value = value[int(token)]
                else:
                    self.fail(f"cannot resolve {pointer!r}")
            return value

        def candidate_identity(pointer: str) -> dict:
            gate_pointer = "/" + pointer.removeprefix("/").split("/", 1)[0]
            parent = resolve(gate_pointer)
            self.assertIsInstance(parent, dict)
            return {
                "gate_pointer": gate_pointer,
                **{key: value for key, value in parent.items() if key in identity_keys},
            }

        def expected_detail(spec: tuple[str, str, str, str, str]) -> dict:
            entry_id, pointer, record_class, status, boundary = spec
            record = resolve(pointer)
            self.assertIsInstance(record, dict)
            return {
                "id": entry_id,
                "source_pointer": pointer,
                "record_class": record_class,
                "candidate_identity": candidate_identity(pointer),
                "status": status,
                "boundary": boundary,
                "record": record,
            }

        unknown_specs = [
            ("baton-compatibility-previous-release-summary", unknown_pointers[0], "unknown"),
            ("baton-compatibility-historical-release-summary", unknown_pointers[1], "unknown"),
            (
                "baton-compatibility-superseded-summary",
                unknown_pointers[2],
                "passed_at_the_time",
            ),
            (
                "baton-compatibility-rejected-harness-summary",
                unknown_pointers[3],
                "rejected",
            ),
        ]
        unknown_reason = (
            "The source marks this record granularity summary and retains neither "
            "turns nor total_cli_invocations. num_turns is not an invocation count."
        )

        def expected_unknown(spec: tuple[str, str, str]) -> dict:
            entry_id, pointer, outcome = spec
            record = resolve(pointer)
            self.assertIsInstance(record, dict)
            return {
                "id": entry_id,
                "source_pointer": pointer,
                "status": "attempt_count_unknown",
                "recorded_outcome": outcome,
                "reason": unknown_reason,
                "record": record,
            }

        def validate(candidate: dict) -> None:
            self.assertEqual(set(source), expected_source_keys)
            for gate in (
                "previous_final_gate",
                "final_gate",
                "v1_3_2_release_gate",
                "v1_3_2_opus5_release_gate",
                "failed_candidate_gate",
                "superseded_candidate_gate",
            ):
                self.assertEqual(
                    len(source[gate]["turns"]), source[gate]["total_cli_invocations"]
                )
                self.assertEqual(
                    [turn["cli_invocation"] for turn in source[gate]["turns"]],
                    list(range(1, len(source[gate]["turns"]) + 1)),
                )
            self.assertEqual(
                set(candidate),
                {
                    "schema_version",
                    "source",
                    "counts",
                    "coverage",
                    "passed_attempts",
                    "failed_attempts",
                    "unknown_attempt_counts",
                    "not_run",
                },
            )
            self.assertEqual(candidate["schema_version"], 1)
            self.assertEqual(
                candidate["source"],
                {
                    "path": "results.json",
                    "sha256": hashlib.sha256(source_bytes).hexdigest(),
                },
            )
            self.assertEqual(
                candidate["counts"],
                {
                    "attempted": 15,
                    "passed": 10,
                    "failed": 5,
                    "unknown_invocation_count_records": 4,
                },
            )
            self.assertEqual(
                candidate["coverage"],
                {
                    "invocation_pointers": invocation_pointers,
                    "unknown_invocation_count_pointers": unknown_pointers,
                    "excluded_summary_pointers": excluded_pointers,
                },
            )
            self.assertEqual(
                candidate["passed_attempts"],
                [expected_detail(spec) for spec in passed_specs],
            )
            self.assertEqual(
                candidate["failed_attempts"],
                [expected_detail(spec) for spec in failed_specs],
            )
            self.assertEqual(
                candidate["unknown_attempt_counts"],
                [expected_unknown(spec) for spec in unknown_specs],
            )
            self.assertEqual(
                candidate["not_run"],
                [
                    {
                        "source_pointer": "/v1_3_2_opus5_rejected_user_source_attempt/turn_1/turn_2_started",
                        "status": "not_run",
                        "reason": "The rejected source-composition attempt stopped after turn 1; the recorded boolean is false.",
                    }
                ],
            )
            self.assertFalse(resolve(candidate["not_run"][0]["source_pointer"]))
            details = candidate["passed_attempts"] + candidate["failed_attempts"]
            self.assertEqual(len(details), candidate["counts"]["attempted"])
            self.assertEqual(len({entry["id"] for entry in details}), 15)
            self.assertEqual(len({entry["source_pointer"] for entry in details}), 15)
            self.assertEqual(
                {entry["source_pointer"] for entry in details}, set(invocation_pointers)
            )
            self.assertTrue(
                all(
                    "/agent_calls/" not in pointer and "/scout_calls/" not in pointer
                    for pointer in invocation_pointers
                )
            )
            self.assertTrue(source["previous_final_gate"]["turns"][0]["scout_calls"])
            opus_initial = candidate["failed_attempts"][0]["record"]
            self.assertTrue(opus_initial["post_verdict_edit"])
            self.assertFalse(opus_initial["initial_verdict_covers_final_bytes"])
            self.assertFalse(opus_initial["accepted_as_final"])
            route_probe = candidate["failed_attempts"][2]["record"]
            self.assertFalse(route_probe["raw_result_persisted"])
            self.assertNotIn("raw_result_sha256", route_probe)
            interrupted = candidate["failed_attempts"][4]["record"]
            resumed = candidate["passed_attempts"][-1]["record"]
            self.assertTrue(interrupted["is_error"])
            self.assertEqual(resumed["resume"]["resumed_cli_invocation"], 2)
            self.assertTrue(resumed["resume"]["same_session"])
            for summary in candidate["unknown_attempt_counts"]:
                self.assertEqual(summary["record"]["granularity"], "summary")
                self.assertNotIn("turns", summary["record"])
                self.assertNotIn("total_cli_invocations", summary["record"])

        validate(ledger)

        missing = deepcopy(ledger)
        missing["passed_attempts"].pop()
        with self.assertRaises(AssertionError):
            validate(missing)

        aggregate = deepcopy(ledger)
        aggregate["coverage"]["invocation_pointers"][0] = "/final_gate"
        with self.assertRaises(AssertionError):
            validate(aggregate)

        for index in range(5):
            flipped = deepcopy(ledger)
            flipped["failed_attempts"][index]["status"] = "passed_phase"
            with self.assertRaises(AssertionError):
                validate(flipped)

        replaced_source = deepcopy(ledger)
        replaced_source["source"]["sha256"] = "0" * 64
        with self.assertRaises(AssertionError):
            validate(replaced_source)

        for target, key, value in (
            ("candidate_identity", "gate_pointer", "/different"),
            ("record", "client_reported_cost_usd", Decimal("0")),
            (None, "boundary", "different"),
        ):
            replaced = deepcopy(ledger)
            container = replaced["failed_attempts"][3]
            if target is not None:
                container = container[target]
            container[key] = value
            with self.assertRaises(AssertionError):
                validate(replaced)

        invented_raw = deepcopy(ledger)
        invented_raw["failed_attempts"][2]["record"]["raw_result_sha256"] = "0" * 64
        with self.assertRaises(AssertionError):
            validate(invented_raw)

        inferred = deepcopy(ledger)
        inferred["counts"]["attempted"] += inferred["unknown_attempt_counts"][0][
            "record"
        ]["total_num_turns"]
        with self.assertRaises(AssertionError):
            validate(inferred)

        moved_summary = deepcopy(ledger)
        moved_summary["passed_attempts"].append(moved_summary["unknown_attempt_counts"].pop())
        with self.assertRaises(AssertionError):
            validate(moved_summary)

        collapsed_resume = deepcopy(ledger)
        collapsed_resume["failed_attempts"].pop()
        collapsed_resume["passed_attempts"].pop()
        collapsed_resume["counts"] = {
            "attempted": 13,
            "passed": 9,
            "failed": 4,
            "unknown_invocation_count_records": 4,
        }
        with self.assertRaises(AssertionError):
            validate(collapsed_resume)


if __name__ == "__main__":
    unittest.main()
