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

// pi-subagents' THINKING_LEVELS (src/shared/model-info.js).
export const THINKING_LEVELS = ["off", "minimal", "low", "medium", "high", "xhigh", "max"] as const;

/** One chain entry from `pilotfish.json` `models`: `provider/id[:level]`. */
export interface Entry {
	provider: string;
	id: string;
	thinking?: string;
}

/** Split at the first `/` (ids may contain `/`); strip `:level` only for a known level (ids may contain `:`). */
export function parseEntry(raw: unknown): Entry {
	if (typeof raw !== "string") throw new Error(`entry must be a string, got ${JSON.stringify(raw)}`);
	let rest = raw.trim();
	let thinking: string | undefined;
	const colon = rest.lastIndexOf(":");
	if (colon > 0 && (THINKING_LEVELS as readonly string[]).includes(rest.slice(colon + 1))) {
		thinking = rest.slice(colon + 1);
		rest = rest.slice(0, colon);
	}
	const slash = rest.indexOf("/");
	if (slash <= 0 || slash === rest.length - 1) throw new Error(`entry must be "provider/id[:level]", got ${JSON.stringify(raw)}`);
	return { provider: rest.slice(0, slash), id: rest.slice(slash + 1), ...(thinking ? { thinking } : {}) };
}

export interface ParsedModels {
	chains: Record<string, Entry[]>;
	invalid: Record<string, string>;
	unknownKeys: string[];
}

/**
 * `pilotfish.json` `models`, validated per role. A role with a bad chain lands in `invalid` (and is
 * not registered); other roles keep theirs. Throws only when `models` is present and not an object.
 */
export function parseModels(raw: unknown): ParsedModels {
	const out: ParsedModels = { chains: {}, invalid: {}, unknownKeys: [] };
	if (raw === undefined) return out; // only a missing key is "no chains"; `null` is malformed like any non-object
	if (typeof raw !== "object" || raw === null || Array.isArray(raw)) throw new Error('"models" must be an object of role name -> array of models');
	const names = new Set(ROLES.map((r) => `pilotfish-${r}`));
	for (const [name, chain] of Object.entries(raw as Record<string, unknown>)) {
		if (!names.has(name)) {
			out.unknownKeys.push(name);
			continue;
		}
		try {
			if (!Array.isArray(chain) || chain.length === 0) throw new Error("must be a non-empty array");
			const entries = chain.map(parseEntry);
			// The failed run's model is how Main finds its place in the chain, so each model appears once.
			const seen = new Set<string>();
			for (const e of entries) {
				const key = `${e.provider}/${e.id}`;
				if (seen.has(key)) throw new Error(`${key} appears twice`);
				seen.add(key);
			}
			out.chains[name] = entries;
		} catch (e) {
			out.invalid[name] = (e as Error).message;
		}
	}
	return out;
}

/** The part of pi's `Model` that selection reads. */
export interface FoundModel {
	provider: string;
	id: string;
	api?: string;
}

export interface Pick {
	chosen?: Entry;
	rest: Entry[];
	skipped: { entry: string; reason: string }[];
}

export const formatEntry = (e: Entry): string => `${e.provider}/${e.id}${e.thinking ? `:${e.thinking}` : ""}`;

/**
 * Startup selection: the first usable entry, and the usable ones after it (the relaunch list).
 * Usable = found, configured auth (snapshot only), not virtual, and its found provider is not one an
 * extension registered or changed. Results are rebuilt from the found model, not the config string.
 */
export function pickModel(
	entries: Entry[],
	lookup: (provider: string, id: string) => FoundModel | undefined,
	hasAuth: (m: FoundModel) => boolean,
	extProviders: ReadonlySet<string>,
): Pick {
	const usable: Entry[] = [];
	const skipped: Pick["skipped"] = [];
	for (const e of entries) {
		const m = lookup(e.provider, e.id);
		const reason = !m
			? "not found"
			: m.api === "pi-virtual"
				? "virtual model"
				: extProviders.has(m.provider)
					? "provider registered or changed by an extension"
					: !hasAuth(m)
						? "no credentials configured"
						: undefined;
		if (reason) skipped.push({ entry: formatEntry(e), reason });
		else usable.push({ provider: m!.provider, id: m!.id, ...(e.thinking ? { thinking: e.thinking } : {}) });
	}
	return { chosen: usable[0], rest: usable.slice(1), skipped };
}

/** A model id no provider has; `pilotfish-withheld` must never become a real provider id. */
export const PLACEHOLDER_MODEL = "pilotfish-withheld/none";

/**
 * Holds the name of a role pilotfish withholds, so a same-named user or project agent file collides
 * loudly instead of being launched under it. A launch fails before a child starts: `file-only` output
 * with no `output` path is rejected first (settings cannot change it), and a per-call `output` or
 * `outputMode` alone then fails on the model, which does not exist (live-check R7g, R7h). Only a per-call
 * `model` together with one of those gets through; the child then has no tools of its own, and its prompt
 * asks for `NOT CONFIGURED`, but models often work through the brief anyway (R7f, R7i).
 * `category` is a fixed short label, never user text (pi-subagents caps and lists the description).
 */
export function placeholder(name: string, category: string): Record<string, unknown> {
	return {
		description: `${name} is not available this session (${category}); do not launch it`,
		systemPrompt: "Reply only: NOT CONFIGURED.",
		tools: [],
		extensions: [],
		defaultContext: "fresh",
		outputMode: "file-only",
		model: PLACEHOLDER_MODEL,
	};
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
export function buildRegistrations(
	prompts: Record<Role, RolePrompt>,
	childExtensions?: unknown,
	models?: { chosen: Record<string, Entry | undefined>; omit: ReadonlySet<string> },
): Registration[] {
	if (childExtensions != null && !Array.isArray(childExtensions)) {
		throw new Error("pilotfish: childExtensions must be an array of absolute paths");
	}
	const out: Registration[] = [];
	for (const role of ROLES) {
		const bash = hasBash(role);
		if (bash && childExtensions == null) continue;
		const name = `pilotfish-${role}`;
		if (models?.omit.has(name)) continue; // a chain with no usable entry: fail closed, never the parent's model
		const definition: Record<string, unknown> = {
			description: prompts[role].description,
			systemPrompt: prompts[role].systemPrompt,
			tools: [...ROLE_TOOLS[role]],
			extensions: [], // no ambient extensions, foreground or background
			defaultContext: "fresh", // a fork would send the parent transcript to another provider
		};
		// Read-only roles never get an extension: an extension can change a child's tool list.
		if (bash) definition.subagentOnlyExtensions = (childExtensions as unknown[]).map(checkExtension);
		const chosen = models?.chosen[name];
		if (chosen) {
			definition.model = `${chosen.provider}/${chosen.id}`;
			if (chosen.thinking) definition.thinking = chosen.thinking;
		}
		out.push({ name, definition });
	}
	return out;
}
