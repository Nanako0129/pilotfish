/**
 * The seven pilotfish roles as pi-subagents registration definitions. Pure: no host imports, so
 * `node` can import it directly (tests/test_pi_plugin.py does).
 *
 * This file is the only place that decides what a role may do: the tool table below is hard-coded,
 * never read from a role file, a settings file or the model's arguments. pi-subagents lets
 * `settings.json` change only `model`, `thinking` (and `defaultProvider`, `fast`) of a runtime-registered
 * agent, so `tools`, `extensions` and nesting stay exactly as built here.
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

/** The event pi-subagents answers synchronously (its docs/extension-api.md, "Runtime agent registration"). */
export const REGISTER_EVENT = "pi-subagents:runtime-agent-register:v1";

const READ_ONLY = ["read", "grep", "find", "ls"] as const;
// Plain names only: no `*`, no `subagent`, no `codemode`/`tool_search` (those reach MCP tools).
export const ROLE_TOOLS: Record<Role, readonly string[]> = {
	"scout": READ_ONLY,
	"plan-verifier": READ_ONLY,
	"security-reviewer": READ_ONLY,
	"verifier": [...READ_ONLY, "bash"],
	"mech-executor": [...READ_ONLY, "bash", "edit", "write"],
	"executor": [...READ_ONLY, "bash", "edit", "write"],
	"security-executor": [...READ_ONLY, "bash", "edit", "write"],
};

export const hasBash = (role: Role): boolean => ROLE_TOOLS[role].includes("bash");

const HERE = path.dirname(fileURLToPath(import.meta.url));

// Loading pilotfish itself in a child would put the main-session policy into a leaf.
const PACKAGE_NAME = JSON.parse(fs.readFileSync(path.join(HERE, "..", "package.json"), "utf-8")).name as string;

/** Validate one `childExtensions` entry and return it resolved. Throws with the reason. */
export function checkExtension(entry: unknown): string {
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

export interface RolePrompt {
	description: string;
	systemPrompt: string;
}

/** `agents/pilotfish-<role>.md`: frontmatter `description`, body = the role prompt. */
export function loadRolePrompts(dir: string = path.join(HERE, "..", "agents")): Record<Role, RolePrompt> {
	const out = {} as Record<Role, RolePrompt>;
	for (const role of ROLES) {
		const text = fs.readFileSync(path.join(dir, `pilotfish-${role}.md`), "utf-8");
		const m = text.match(/^---\r?\n([\s\S]*?)\r?\n---\r?\n([\s\S]*)$/); // CRLF checkouts too
		const description = m?.[1].match(/^description:\s*(.+)$/m)?.[1].trim();
		if (!m || !description) throw new Error(`pilotfish: agents/pilotfish-${role}.md needs frontmatter with a description`);
		out[role] = { description, systemPrompt: m[2].trim() };
	}
	return out;
}

export interface Registration {
	name: string;
	definition: Record<string, unknown>;
}

/**
 * One definition per role. Bash roles are built only when `childExtensions` is set (an array,
 * possibly empty): `extensions: []` keeps the user's safety gates (a hard-rules extension, say) out of
 * a child, so a shell role is registered only after the user has named what to load back, or said `[]`.
 */
export function buildRegistrations(prompts: Record<Role, RolePrompt>, childExtensions?: unknown): Registration[] {
	if (childExtensions != null && !Array.isArray(childExtensions)) {
		throw new Error("pilotfish: childExtensions must be an array of absolute paths");
	}
	const out: Registration[] = [];
	for (const role of ROLES) {
		const bash = hasBash(role);
		if (bash && childExtensions == null) continue;
		const definition: Record<string, unknown> = {
			description: prompts[role].description,
			systemPrompt: prompts[role].systemPrompt,
			tools: [...ROLE_TOOLS[role]],
			extensions: [], // no ambient extensions, foreground or background
			defaultContext: "fresh", // a fork would send the parent transcript to another provider
		};
		// Read-only roles never get an extension: an extension can change a child's tool list.
		if (bash) definition.subagentOnlyExtensions = (childExtensions as unknown[]).map(checkExtension);
		out.push({ name: `pilotfish-${role}`, definition });
	}
	return out;
}
