/**
 * Builds the argv of a pilotfish child `pi` process. Pure: no host imports, so
 * `node` can import it directly (tests/test_pi_plugin.py does).
 *
 * This file is the only place that decides what a child may do: the allowlist
 * table below is hard-coded and validated on every call, never read from a role
 * file, an override file or the model's arguments.
 */

import * as fs from "node:fs";
import * as path from "node:path";
import { fileURLToPath } from "node:url";

export const ROLES = [
	"scout",
	"plan-verifier",
	"security-reviewer",
	"mech-executor",
	"executor",
	"verifier",
	"security-executor",
] as const;
export type Role = (typeof ROLES)[number];

export const THINKING_LEVELS = ["off", "minimal", "low", "medium", "high", "xhigh", "max"] as const;

// Plain names only. No `*`, no `+name`/`-name`, no `codemode`/`tool_search`
// (those reach MCP tools), no extension tool.
export const ALLOWED_TOOLS = ["read", "grep", "find", "ls", "bash", "edit", "write"] as const;

const READ_ONLY = ["read", "grep", "find", "ls"] as const;
export const ROLE_TOOLS: Record<Role, readonly string[]> = {
	"scout": READ_ONLY,
	"plan-verifier": READ_ONLY,
	"security-reviewer": READ_ONLY,
	"verifier": [...READ_ONLY, "bash"],
	"mech-executor": [...READ_ONLY, "bash", "edit", "write"],
	"executor": [...READ_ONLY, "bash", "edit", "write"],
	"security-executor": [...READ_ONLY, "bash", "edit", "write"],
};

export interface ChildOptions {
	/** Path of the temp file holding the role prompt. */
	promptFile: string;
	/** The user's override, `provider/id[:level]`; parsed and validated here. */
	model?: string;
	/** The parent session's own model, passed through unparsed. Ignored when `model` is set. */
	parentModel?: { provider: string; id: string };
	thinking?: string;
	/**
	 * Absolute paths of extensions to load; honoured for bash-capable roles only. Unset (undefined
	 * or null) means the user never chose, and a bash-capable role then refuses to start.
	 */
	childExtensions?: string[] | null;
}

// Loading pilotfish itself in a child would put the main-session policy into a leaf.
const PACKAGE_NAME = JSON.parse(
	fs.readFileSync(path.join(path.dirname(fileURLToPath(import.meta.url)), "..", "package.json"), "utf-8"),
).name as string;

export function validateTools(tools: readonly string[]): string[] {
	if (!Array.isArray(tools) || tools.length === 0) throw new Error("pilotfish: empty tool allowlist");
	for (const t of tools) {
		if (!(ALLOWED_TOOLS as readonly string[]).includes(t)) throw new Error(`pilotfish: tool not allowed: ${JSON.stringify(t)}`);
	}
	if (new Set(tools).size !== tools.length) throw new Error("pilotfish: duplicate tool in allowlist");
	return [...tools];
}

const PROVIDER = /^[A-Za-z0-9][A-Za-z0-9._-]*$/;
// Shape only: catalogue ids carry `@` (`@cf/...`), `~` (`~vendor/...`) and more, so the id is any
// printable text that cannot read as a flag. Whether it names a real model is checked by the
// caller against pi's model registry (pilotfish.ts), which this pure module cannot see.
const MODEL_ID = /^[^\s\-/][^\s]*$/;

/** Parse `provider/id[:level]`; a provider-less pattern is rejected. */
export function parseModel(spec: string): { provider: string; id: string; level?: string } {
	const slash = spec.indexOf("/");
	const provider = slash < 0 ? "" : spec.slice(0, slash);
	let id = slash < 0 ? "" : spec.slice(slash + 1);
	let level: string | undefined;
	const colon = id.lastIndexOf(":");
	if (colon >= 0 && (THINKING_LEVELS as readonly string[]).includes(id.slice(colon + 1))) {
		level = id.slice(colon + 1);
		id = id.slice(0, colon);
	}
	if (!PROVIDER.test(provider) || !MODEL_ID.test(id)) {
		throw new Error(`pilotfish: model must be exactly provider/id[:level], got ${JSON.stringify(spec)}`);
	}
	return { provider, id, level };
}

function checkExtension(entry: unknown): string {
	if (typeof entry !== "string" || !path.isAbsolute(entry) || entry.includes("\0")) {
		throw new Error(`pilotfish: childExtensions entries must be absolute paths, got ${JSON.stringify(entry)}`);
	}
	const resolved = path.resolve(entry);
	let real = resolved;
	try {
		real = fs.realpathSync.native(resolved); // .native also canonicalizes case on APFS
	} catch {
		/* a missing file fails in the child, loudly */
	}
	// Any copy of this package counts (another worktree or clone), found by its package.json name.
	for (let dir = real; ; dir = path.dirname(dir)) {
		try {
			if (JSON.parse(fs.readFileSync(path.join(dir, "package.json"), "utf-8")).name === PACKAGE_NAME) {
				throw new Error("pilotfish: childExtensions must not point inside a pilotfish-pi package");
			}
		} catch (e) {
			if ((e as Error).message.startsWith("pilotfish:")) throw e;
		}
		if (dir === path.dirname(dir)) break;
	}
	return resolved;
}

export function buildChildArgs(role: string, opts: ChildOptions): string[] {
	if (!Object.hasOwn(ROLE_TOOLS, role)) throw new Error(`pilotfish: unknown role ${JSON.stringify(role)}`);
	const tools = validateTools(ROLE_TOOLS[role as Role]);
	if (typeof opts.promptFile !== "string" || !opts.promptFile) throw new Error("pilotfish: promptFile is required");

	const args = [
		"--mode", "json", "-p", "--no-session",
		"--no-extensions", "--no-mcp", "--exclude-tools", "mcp__*",
		"--no-approve",
		"--tools", tools.join(","),
		"--append-system-prompt", opts.promptFile,
	];

	let thinking = opts.thinking;
	if (opts.model !== undefined) {
		const m = parseModel(opts.model);
		args.push("--provider", m.provider, "--model", m.id);
		// The user's pinned level beats the per-call argument: the policy has the main session pass
		// `thinking` on every call, so a call-first order would make the file's level dead config.
		thinking = m.level ?? thinking;
	} else if (opts.parentModel) {
		args.push("--provider", opts.parentModel.provider, "--model", opts.parentModel.id);
	}
	if (thinking !== undefined) {
		if (!(THINKING_LEVELS as readonly string[]).includes(thinking)) {
			throw new Error(`pilotfish: thinking must be one of ${THINKING_LEVELS.join(", ")}`);
		}
		args.push("--thinking", thinking);
	}

	// Extensions can lift the allowlist, so read-only roles never get one.
	if (tools.includes("bash")) {
		// Fail closed: --no-extensions drops the main session's safety gates (a hard-rules
		// extension, say), so a shell role starts only once the user has named what to load back,
		// or said [] to run without them.
		if (opts.childExtensions == null) {
			throw new Error(
				`pilotfish: ${role} runs bash without your main-session extensions. Set "childExtensions" in ` +
					`<agent-dir>/pilotfish.json: absolute paths of the safety extensions to load (a hard-rules gate, ` +
					`for example), or [] to run ${role} without any.`,
			);
		}
		for (const entry of opts.childExtensions) args.push("-e", checkExtension(entry));
	}

	// The task is not in argv: the caller writes childStdin(task) to the child's stdin. That keeps it
	// out of the process list and free of ARG_MAX.
	return args;
}

/**
 * What goes to the child's stdin. pi trims piped stdin and treats a prompt that starts with `/` as a
 * command, skill or template, so the `Task: ` prefix keeps the brief as the model's text, and a blank
 * task (which pi would drop, sending no prompt at all) is refused here.
 */
export function childStdin(task: unknown): string {
	if (typeof task !== "string" || !task.trim()) throw new Error("pilotfish: task must be a non-empty brief");
	return `Task: ${task}`;
}

/**
 * Fail closed when the role's provider exists only through an extension: the child runs with
 * --no-extensions and would otherwise fuzzy-match another model or fall back to a built-in
 * endpoint, reporting success. A bash role that loads childExtensions is let through (the user named
 * what to load back; pilotfish cannot see inside it). Read-only roles never load extensions.
 * ponytail: also refuses an extension that only re-points a built-in provider; that is the chosen cost.
 */
export function checkProviderReachable(
	role: string,
	provider: string,
	extensionProviders: readonly string[],
	childExtensions?: string[] | null,
): void {
	if (!extensionProviders.includes(provider)) return;
	const loadsExtensions = ROLE_TOOLS[role as Role]?.includes("bash") && (childExtensions?.length ?? 0) > 0;
	if (loadsExtensions) return;
	throw new Error(
		`pilotfish: ${role} would run on provider "${provider}", which an extension registers or changes, but ` +
			`roles run without extensions, so it could reach a different model or endpoint. Pin models.${role} ` +
			`in pilotfish.json to a model of a provider no extension touches` +
			(ROLE_TOOLS[role as Role]?.includes("bash") ? ", or load that extension through childExtensions." : "."),
	);
}
