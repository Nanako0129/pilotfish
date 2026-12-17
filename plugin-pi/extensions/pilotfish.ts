/**
 * pilotfish for pi: the orchestration policy, and the seven roles registered into the user's
 * pi-subagents. Dispatch, model and effort selection are pi-subagents' (`subagent` tool, `settings.json`);
 * this extension only supplies the policy and the role definitions. What a role may do is decided in
 * ./roles.ts, not here.
 */

import * as fs from "node:fs";
import * as path from "node:path";
import { fileURLToPath } from "node:url";
import { type ExtensionAPI, getAgentDir } from "@earendil-works/pi-coding-agent";
import {
	buildRegistrations,
	type Entry,
	formatEntry,
	hasBash,
	loadRolePrompts,
	parseModels,
	pickModel,
	REGISTER_EVENT,
	ROLES,
} from "./roles.ts";

const HERE = path.dirname(fileURLToPath(import.meta.url));

// `<agent-dir>/pilotfish.json`, read at each session start. Missing file = {}. Unreadable, unparsable
// or not an object throws: the caller then registers no role, since the user's intent is unknown.
function readConfig(): Record<string, unknown> {
	const file = path.join(getAgentDir(), "pilotfish.json");
	let raw: string;
	try {
		raw = fs.readFileSync(file, "utf-8");
	} catch (e) {
		if ((e as NodeJS.ErrnoException).code === "ENOENT") return {};
		throw e;
	}
	let cfg: any;
	try {
		cfg = JSON.parse(raw);
	} catch (e) {
		throw new Error(`cannot parse ${file}: ${(e as Error).message}`);
	}
	if (typeof cfg !== "object" || cfg === null || Array.isArray(cfg)) throw new Error(`${file} must be a JSON object`);
	return cfg;
}

function checkChildExtensions(cfg: Record<string, unknown>): unknown {
	const list = cfg.childExtensions ?? undefined; // JSON null = not set, like a missing key
	if (list !== undefined && (!Array.isArray(list) || !list.every((e) => typeof e === "string"))) {
		const file = path.join(getAgentDir(), "pilotfish.json");
		throw new Error(`${file}: "childExtensions" must be an array of absolute path strings`);
	}
	return list;
}

// What the user's settings (merged user + trusted project) change about a chain head. pi-subagents
// ranks `agentOverrides`, then `agentOverridesByProvider[<the parent's current provider>]`, above a
// registered definition's model and thinking; `false` deletes the field. Undefined = the head applies.
const EFFORT_ONLY = "effort set by settings";
function settingsOverride(settings: any, name: string, provider: string | undefined): string | undefined {
	const sub = settings?.subagents;
	const o = { ...sub?.agentOverrides?.[name], ...(provider ? sub?.agentOverridesByProvider?.[provider]?.[name] : {}) };
	if (o.model === false) return "model removed by settings: runs on your default or the main session's model";
	if (o.model !== undefined) return "overridden by settings";
	if (o.thinking !== undefined) return EFFORT_ONLY;
	return undefined;
}

export default function (pi: ExtensionAPI) {
	// A child that loads ambient extensions (a non-pilotfish agent, async, `extensions` unset) must not
	// take on the main-session policy or register roles. pi-subagents sets this variable in every child.
	if (process.env.PI_SUBAGENT_CHILD) return;

	const policy = fs.readFileSync(path.join(HERE, "..", "rules", "POLICY.md"), "utf-8");
	let registrations: { dispose(): void }[] = [];
	// Chains of the registered roles, for the policy section: the registered head and the rest
	// (relaunch order). Settings overrides are looked up per turn, against the current provider.
	let chains: { name: string; chosen: Entry; rest: Entry[] }[] = [];
	// Roles not registered this session. Their names are not reserved, so Main is told not to launch them.
	let withheld: string[] = [];

	// A named section, not a returned systemPrompt: pi records sections in the transcript and
	// patches only changed ones, while a returned systemPrompt is invisible there (docs/extensions.md).
	pi.on("before_agent_start", async (event, ctx) => {
		// A signal for Main, not enforcement: enforcement is the user's `subagents.modelScope` (README).
		const providers = [...ctx.modelRegistry.getRegisteredProviderIds()];
		const note = providers.length
			? `\n\nProviders registered or changed by extensions in this session: ${providers.join(", ")}. ` +
				"Never use these providers for pilotfish roles."
			: "";
		// Re-checked every turn: a provider can be registered or dropped after session start.
		const ext = new Set(providers);
		const ok = (e: Entry) => !ext.has(e.provider) && ctx.modelRegistry.find(e.provider, e.id) !== undefined;
		const settings = pi.getSettings();
		const lines = chains.map(({ name, chosen, rest }) => {
			// Unusable entries stay in the line, marked, so a failed run's model can always be found in it.
			const next = rest.filter(ok).map(formatEntry);
			const tail = rest.map((e) => (ok(e) ? formatEntry(e) : `${formatEntry(e)} (unavailable)`));
			const override = settingsOverride(settings, name, ctx.model?.provider);
			// A settings model replaces the head, so a dead head says nothing about what a launch uses.
			const head = override && override !== EFFORT_ONLY
				? `${formatEntry(chosen)} (${override})`
				: ok(chosen)
					? `${formatEntry(chosen)} (${override ?? "registered"})`
					: next.length
					? `${formatEntry(chosen)} (do not use; launch with the next entry as model)`
					: `${formatEntry(chosen)} (do not use; do not launch this role, report to the user)`;
			return `- ${name}: ${[head, ...tail].join(" → ")}`;
		});
		const chainNote = lines.length ? `\n\nModel chains (see "Model fallback"):\n${lines.join("\n")}` : "";
		const withheldNote = withheld.length
			? `\n\nNot registered this session (never launch these; tell the user): ${withheld.join(", ")}.`
			: "";
		event.systemPromptOptions.sections.pilotfish_policy = policy + note + chainNote + withheldNote;
	});

	const dispose = () => {
		for (const r of registrations) r.dispose();
		registrations = [];
		chains = [];
		withheld = [];
	};

	pi.on("session_start", async (_event, ctx) => {
		const say = (msg: string, level: "info" | "warning" | "error") => {
			const text = `pilotfish: ${msg.replace(/^pilotfish: /, "")}`;
			ctx.ui.notify(text, level);
			if (!ctx.hasUI) console.error(text); // headless runs have no notification surface
		};
		dispose(); // a reload must not leave the old instance's names registered

		let cfg: Record<string, unknown>;
		let models;
		try {
			cfg = readConfig();
			models = parseModels(cfg.models);
		} catch (e) {
			say(`${(e as Error).message}; no role registered until it is fixed`, "error");
			withheld = ROLES.map((r) => `pilotfish-${r}`);
			return;
		}
		let childExtensions: unknown;
		try {
			childExtensions = checkChildExtensions(cfg);
		} catch (e) {
			say(`${(e as Error).message}; treating childExtensions as unset`, "error");
		}
		if (models.unknownKeys.length) {
			say(`pilotfish.json "models" has unknown keys, ignored: ${models.unknownKeys.join(", ")}`, "warning");
		}
		const omit = new Set<string>();
		for (const [name, reason] of Object.entries(models.invalid)) {
			omit.add(name);
			say(`${name} not registered: its "models" chain is invalid (${reason})`, "error");
		}
		const ext = new Set(ctx.modelRegistry.getRegisteredProviderIds());
		const chosen: Record<string, Entry | undefined> = {};
		const picks: Record<string, { chosen: Entry; rest: Entry[] }> = {};
		for (const [name, entries] of Object.entries(models.chains)) {
			// A bash role left unregistered by the childExtensions gate is reported there, not here.
			if (hasBash(name.slice("pilotfish-".length) as (typeof ROLES)[number]) && childExtensions == null) continue;
			const pick = pickModel(
				entries,
				(p, id) => ctx.modelRegistry.find(p, id),
				(m) => ctx.modelRegistry.hasConfiguredAuth(m as any), // snapshot only; resolves no key
				ext,
			);
			const why = pick.skipped.map((s) => `${s.entry}: ${s.reason}`).join("; ");
			if (!pick.chosen) {
				omit.add(name);
				say(`${name} not registered: no usable model in its chain (${why})`, "error");
				continue;
			}
			if (why) say(`${name}: skipped ${why}; using ${formatEntry(pick.chosen)}`, "warning");
			chosen[name] = pick.chosen;
			picks[name] = { chosen: pick.chosen, rest: pick.rest };
		}
		let prompts;
		try {
			prompts = loadRolePrompts();
		} catch (e) {
			say(`no roles registered: ${(e as Error).message}`, "error");
			withheld = ROLES.map((r) => `pilotfish-${r}`);
			return;
		}
		let defs;
		try {
			defs = buildRegistrations(prompts, childExtensions, { chosen, omit });
		} catch (e) {
			// A bad gate path concerns the bash roles only: the read-only roles (the reviewers) still register.
			say(`${(e as Error).message}; the bash roles are not registered until it is fixed`, "error");
			defs = buildRegistrations(prompts, undefined, { chosen, omit });
		}
		const skipped = ROLES.filter((r) => hasBash(r) && childExtensions == null);
		if (skipped.length) {
			say(
				`${skipped.map((r) => `pilotfish-${r}`).join(", ")} not registered: they run bash, and extensions are off in a child, ` +
					`which would drop your safety gates. Set "childExtensions" in ${path.join(getAgentDir(), "pilotfish.json")}: ` +
					"absolute paths of the extensions to load into them, or [] to run them without any.",
				"warning",
			);
		}

		const registered = new Set<string>();
		for (const { name, definition } of defs) {
			const request: any = { version: 1, name, definition };
			pi.events.emit(REGISTER_EVENT, request);
			if (!request.result) {
				dispose();
				say("pi-subagents did not answer the registration event: install it (`pi install npm:pi-subagents`) and start a new session. No pilotfish role is available.", "error");
				withheld = ROLES.map((r) => `pilotfish-${r}`);
				return;
			}
			if (!request.result.ok) {
				say(`registering ${name} failed: ${request.result.error?.message ?? request.result.error}`, "error");
				continue;
			}
			registrations.push(request.result.registration);
			registered.add(name);
			const pick = picks[name];
			if (pick) {
				const override = settingsOverride(pi.getSettings(), name, ctx.model?.provider);
				if (override) say(`${name}: ${override}, over the head of its "models" chain`, "warning");
				chains.push({ name, ...pick });
			}
		}
		withheld = ROLES.map((r) => `pilotfish-${r}`).filter((n) => !registered.has(n));
	});

	pi.on("session_shutdown", async () => dispose());
}
