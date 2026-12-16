/**
 * pilotfish for pi: the `pilotfish_agent` tool and the orchestration policy.
 *
 * The child-process plumbing (JSON event stream, temp prompt file, abort
 * handling, getPiInvocation) is adapted from pi's `examples/extensions/subagent`
 * (MIT, Copyright (c) the pi authors, https://github.com/earendil-works/pi),
 * cut down to a single dispatch of one of seven fixed roles. What a child may
 * do is decided in ./child-args.ts, not here.
 */

import { spawn } from "node:child_process";
import * as fs from "node:fs";
import * as os from "node:os";
import * as path from "node:path";
import { fileURLToPath } from "node:url";
import { StringEnum } from "@earendil-works/pi-ai";
import { type ExtensionAPI, getAgentDir } from "@earendil-works/pi-coding-agent";
import { Type } from "typebox";
import { buildChildArgs, checkProviderReachable, childStdin, parseModel, ROLES, THINKING_LEVELS } from "./child-args.ts";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const OUTPUT_CAP = 50 * 1024;
const STDERR_CAP = 8 * 1024; // only the tail goes into an error message

const Params = Type.Object({
	role: StringEnum(ROLES, { description: "Which pilotfish role runs the task." }),
	task: Type.String({ description: "The complete brief. The role starts with no conversation history; the brief is everything it knows about the task." }),
	thinking: Type.Optional(StringEnum(THINKING_LEVELS, { description: "Thinking level for this run." })),
});

interface Overrides {
	models: Record<string, string>;
	childExtensions?: string[]; // undefined = never set; bash-capable roles then refuse (child-args.ts)
}

// Read on every call so an edit applies without /reload. Missing file = no overrides; a malformed one throws.
function readOverrides(): Overrides {
	const file = path.join(getAgentDir(), "pilotfish.json");
	let raw: string;
	try {
		raw = fs.readFileSync(file, "utf-8");
	} catch (e) {
		if ((e as NodeJS.ErrnoException).code === "ENOENT") return { models: {} };
		throw e;
	}
	let cfg: any;
	try {
		cfg = JSON.parse(raw);
	} catch (e) {
		throw new Error(`pilotfish: cannot parse ${file}: ${(e as Error).message}`);
	}
	const bad = (what: string) => new Error(`pilotfish: ${file}: ${what}`);
	const isObject = (v: unknown) => typeof v === "object" && v !== null && !Array.isArray(v);
	if (!isObject(cfg)) throw bad("must be a JSON object");
	const rawModels = cfg.models ?? {};
	if (!isObject(rawModels)) throw bad('"models" must be an object of "<role>": "provider/id[:level]" strings');
	// Keys starting with "_" or "$" are comments or schema references, not roles: drop them first.
	const models = Object.fromEntries(Object.entries(rawModels).filter(([k]) => !/^[_$]/.test(k)));
	if (!Object.values(models).every((v) => typeof v === "string")) {
		throw bad('"models" must be an object of "<role>": "provider/id[:level]" strings');
	}
	// A misspelled role would silently fall back to the parent's model.
	const unknown = Object.keys(models).filter((k) => !(ROLES as readonly string[]).includes(k));
	if (unknown.length) throw bad(`unknown role in "models": ${unknown.join(", ")} (roles: ${ROLES.join(", ")})`);
	const childExtensions = cfg.childExtensions ?? undefined; // JSON null = not set, like a missing key
	if (childExtensions !== undefined && !Array.isArray(childExtensions)) {
		throw bad('"childExtensions" must be an array of absolute paths');
	}
	return { models, childExtensions };
}

// Past OUTPUT_CAP the whole text goes to a 0600 file and the result ends with its path, so a
// review's findings or evidence past the cap stay readable. `complete` is false when that file could
// not be written: the caller must not pass the prefix off as the whole answer.
// ponytail: reports pile up in the OS temp dir until it is cleaned; prune here if that bites.
async function capReport(role: string, text: string): Promise<{ text: string; complete: boolean }> {
	if (Buffer.byteLength(text) <= OUTPUT_CAP) return { text, complete: true };
	const head = Buffer.from(text).subarray(0, OUTPUT_CAP).toString().replace(/\uFFFD$/, "");
	let dir: string | undefined;
	try {
		dir = await fs.promises.mkdtemp(path.join(os.tmpdir(), "pilotfish-pi-report-"));
		const full = path.join(dir, `${role}.md`);
		await fs.promises.writeFile(full, text, { encoding: "utf-8", mode: 0o600 });
		return { text: `${head}\n\n[Output truncated at ${OUTPUT_CAP} bytes. Full report: ${full}]`, complete: true };
	} catch (e) {
		if (dir) await fs.promises.rm(dir, { recursive: true, force: true }).catch(() => {});
		return {
			text: `${head}\n\n[Output truncated at ${OUTPUT_CAP} bytes; the rest is lost because the full report could not be saved: ${(e as Error).message}]`,
			complete: false,
		};
	}
}

// Role body = the markdown after the frontmatter. Only plugin-pi/agents/<role>.md is ever read.
function rolePrompt(role: string): string {
	const text = fs.readFileSync(path.join(HERE, "..", "agents", `pilotfish-${role}.md`), "utf-8");
	return text.replace(/^---\r?\n[\s\S]*?\r?\n---\r?\n/, "").trim(); // CRLF checkouts too
}

function piInvocation(args: string[]): { command: string; args: string[] } {
	const script = process.argv[1];
	if (script && !script.startsWith("/$bunfs/root/") && fs.existsSync(script)) {
		return { command: process.execPath, args: [script, ...args] };
	}
	if (!/^(node|bun)(\.exe)?$/.test(path.basename(process.execPath).toLowerCase())) {
		return { command: process.execPath, args };
	}
	return { command: "pi", args };
}

// The final assistant message only: falling back to an earlier one would pass off an
// intermediate "let me check X" as the role's answer.
function lastAssistantText(messages: any[]): string {
	const last = messages.filter((m) => m.role === "assistant").at(-1);
	if (!last || !Array.isArray(last.content)) return "";
	return last.content.filter((p: any) => p.type === "text").map((p: any) => p.text).join("\n");
}

export default function (pi: ExtensionAPI) {
	// Main session only: children run with --no-extensions, so this never loads there.
	const policy = fs.readFileSync(path.join(HERE, "..", "rules", "POLICY.md"), "utf-8");
	// A named section, not a returned systemPrompt: pi records sections in the transcript and
	// patches only changed ones, while a returned systemPrompt is invisible there (docs/extensions.md).
	pi.on("before_agent_start", async (event) => {
		event.systemPromptOptions.sections.pilotfish_policy = policy;
	});

	pi.registerTool({
		name: "pilotfish_agent",
		label: "Pilotfish agent",
		description:
			"Run one pilotfish role (scout, plan-verifier, security-reviewer, mech-executor, executor, verifier, security-executor) " +
			"as an isolated child pi process and return its final message. One role per call. Read the orchestration policy before use.",
		parameters: Params,

		async execute(_id, params, signal, onUpdate, ctx) {
			const overrides = readOverrides();
			const override = overrides.models[params.role];
			if (override !== undefined) {
				// Exact means "in pi's catalogue": the child resolves with fuzzy matching, which tries an
				// exact id first, so a known id never drifts to another model.
				const { provider, id } = parseModel(override);
				if (!ctx.modelRegistry.find(provider, id)) {
					throw new Error(`pilotfish: models.${params.role} in pilotfish.json is not an exact model: ${JSON.stringify(override)}. Run \`pi --list-models\` for the exact provider/id.`);
				}
			}
			// The parent's own model is passed as-is (no parsing: a custom id may end in ":high").
			const parentModel = ctx.model ? { provider: ctx.model.provider, id: ctx.model.id } : undefined;
			const model = override ?? (parentModel ? `${parentModel.provider}/${parentModel.id}` : undefined);
			const provider = override !== undefined ? parseModel(override).provider : parentModel?.provider;
			if (provider) {
				checkProviderReachable(params.role, provider, ctx.modelRegistry.getRegisteredProviderIds());
			}
			const stdinText = childStdin(params.task); // refuses a blank brief before anything is created

			let tmpDir: string | undefined;
			try {
				tmpDir = await fs.promises.mkdtemp(path.join(os.tmpdir(), "pilotfish-pi-"));
				const promptFile = path.join(tmpDir, `prompt-${params.role}.md`);
				await fs.promises.writeFile(promptFile, rolePrompt(params.role), { encoding: "utf-8", mode: 0o600 });
				const args = buildChildArgs(params.role, {
					promptFile,
					model: override,
					parentModel: override === undefined ? parentModel : undefined,
					// Call's level; else the parent's when the role runs on the parent's model. A pinned model with no
					// level keeps pi's own choice for it (per-model settings), and a pinned :level beats the call.
					thinking: params.thinking ?? (override === undefined ? ctx.thinkingLevel : undefined),
					childExtensions: overrides.childExtensions,
				});
				const inv = piInvocation(args);
				// A cancel that arrived while the prompt file was written must stop the launch, not kill it after.
				if (signal?.aborted) throw new Error(`pilotfish ${params.role}: cancelled before launch`);

				const messages: any[] = [];
				let stderr = "";
				const code = await new Promise<number | null>((resolve, reject) => {
					const proc = spawn(inv.command, inv.args, { cwd: ctx.cwd, shell: false, stdio: ["pipe", "pipe", "pipe"] });
					proc.stdin.on("error", () => {}); // a child that exits early closes stdin; its exit code reports why
					proc.stdin.end(stdinText);
					let buf = "";
					const line = (l: string) => {
						let ev: any;
						try {
							ev = JSON.parse(l);
						} catch {
							return;
						}
						if (ev.type === "message_end" && ["user", "assistant", "toolResult"].includes(ev.message?.role)) {
							messages.push(ev.message);
							onUpdate?.({ content: [{ type: "text", text: lastAssistantText(messages) || "(running...)" }], details: {} });
						}
					};
					// Decode as a stream so a multi-byte character split across chunks stays whole.
					proc.stdout.setEncoding("utf8");
					proc.stdout.on("data", (d: string) => {
						const lines = (buf + d).split("\n");
						buf = lines.pop() ?? "";
						lines.forEach(line);
					});
					proc.stderr.on("data", (d) => {
						stderr = (stderr + d.toString()).slice(-STDERR_CAP);
					});
					const abort = () => {
						proc.kill("SIGTERM");
						setTimeout(() => proc.kill("SIGKILL"), 5000).unref();
					};
					if (signal?.aborted) abort();
					else signal?.addEventListener("abort", abort, { once: true });
					proc.on("error", reject);
					proc.on("close", (c) => {
						if (buf.trim()) line(buf);
						signal?.removeEventListener("abort", abort);
						resolve(c);
					});
				});

				const last = messages.filter((m) => m.role === "assistant").at(-1);
				// Only a clean "stop" is an answer: "length" is a cut-off reply, "toolUse"/"pending"/"deferred" an unfinished turn.
				const failed = code !== 0 || last?.stopReason !== "stop";
				// The cap holds on both paths: a failed child can carry as much text as a finished one.
				const { text, complete } = await capReport(params.role, lastAssistantText(messages));
				if (failed) {
					throw new Error(`pilotfish ${params.role} failed (exit ${code}, stop ${last?.stopReason ?? "none"}): ${last?.errorMessage ?? ""}\n${stderr.trim()}\n${text}`.trim());
				}
				// A finished role whose report could not be kept whole is an incomplete delivery, not a success.
				// Its edits and commands already happened, so the message must not invite a blind rerun.
				if (!complete) {
					throw new Error(
						`pilotfish ${params.role}: finished, but its report is incomplete (the rest could not be saved). ` +
							`Anything it changed or ran has already taken effect: do not rerun it blindly; inspect the changes and this partial report.\n${text}`,
					);
				}
				return { content: [{ type: "text", text: text || "(no output)" }], details: { role: params.role, model } };
			} finally {
				if (tmpDir) await fs.promises.rm(tmpDir, { recursive: true, force: true });
			}
		},
	});
}
