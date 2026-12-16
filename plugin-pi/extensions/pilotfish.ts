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
import { buildRegistrations, hasBash, loadRolePrompts, REGISTER_EVENT, ROLES } from "./roles.ts";

const HERE = path.dirname(fileURLToPath(import.meta.url));

// `<agent-dir>/pilotfish.json`, read at each session start. Missing file = key unset. Malformed throws.
function readChildExtensions(): unknown {
	const file = path.join(getAgentDir(), "pilotfish.json");
	let raw: string;
	try {
		raw = fs.readFileSync(file, "utf-8");
	} catch (e) {
		if ((e as NodeJS.ErrnoException).code === "ENOENT") return undefined;
		throw e;
	}
	let cfg: any;
	try {
		cfg = JSON.parse(raw);
	} catch (e) {
		throw new Error(`cannot parse ${file}: ${(e as Error).message}`);
	}
	if (typeof cfg !== "object" || cfg === null || Array.isArray(cfg)) throw new Error(`${file} must be a JSON object`);
	const list = cfg.childExtensions ?? undefined; // JSON null = not set, like a missing key
	if (list !== undefined && (!Array.isArray(list) || !list.every((e) => typeof e === "string"))) {
		throw new Error(`${file}: "childExtensions" must be an array of absolute path strings`);
	}
	return list;
}

export default function (pi: ExtensionAPI) {
	// A child that loads ambient extensions (a non-pilotfish agent, async, `extensions` unset) must not
	// take on the main-session policy or register roles. pi-subagents sets this variable in every child.
	if (process.env.PI_SUBAGENT_CHILD) return;

	const policy = fs.readFileSync(path.join(HERE, "..", "rules", "POLICY.md"), "utf-8");
	let registrations: { dispose(): void }[] = [];

	// A named section, not a returned systemPrompt: pi records sections in the transcript and
	// patches only changed ones, while a returned systemPrompt is invisible there (docs/extensions.md).
	pi.on("before_agent_start", async (event, ctx) => {
		// A signal for Main, not enforcement: enforcement is the user's `subagents.modelScope` (README).
		const providers = [...ctx.modelRegistry.getRegisteredProviderIds()];
		const note = providers.length
			? `\n\nProviders registered or changed by extensions in this session: ${providers.join(", ")}. ` +
				"Never use these providers for pilotfish roles."
			: "";
		event.systemPromptOptions.sections.pilotfish_policy = policy + note;
	});

	const dispose = () => {
		for (const r of registrations) r.dispose();
		registrations = [];
	};

	pi.on("session_start", async (_event, ctx) => {
		const say = (msg: string, level: "info" | "warning" | "error") => {
			const text = `pilotfish: ${msg.replace(/^pilotfish: /, "")}`;
			ctx.ui.notify(text, level);
			if (!ctx.hasUI) console.error(text); // headless runs have no notification surface
		};
		dispose(); // a reload must not leave the old instance's names registered

		let childExtensions: unknown;
		try {
			childExtensions = readChildExtensions();
		} catch (e) {
			say(`${(e as Error).message}; treating childExtensions as unset`, "error");
		}
		let prompts;
		try {
			prompts = loadRolePrompts();
		} catch (e) {
			say(`no roles registered: ${(e as Error).message}`, "error");
			return;
		}
		let defs;
		try {
			defs = buildRegistrations(prompts, childExtensions);
		} catch (e) {
			// A bad gate path concerns the bash roles only: the read-only roles (the reviewers) still register.
			say(`${(e as Error).message}; the bash roles are not registered until it is fixed`, "error");
			defs = buildRegistrations(prompts, undefined);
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

		for (const { name, definition } of defs) {
			const request: any = { version: 1, name, definition };
			pi.events.emit(REGISTER_EVENT, request);
			if (!request.result) {
				dispose();
				say("pi-subagents did not answer the registration event: install it (`pi install npm:pi-subagents`) and start a new session. No pilotfish role is available.", "error");
				return;
			}
			if (!request.result.ok) {
				say(`registering ${name} failed: ${request.result.error?.message ?? request.result.error}`, "error");
				continue;
			}
			registrations.push(request.result.registration);
		}
	});

	pi.on("session_shutdown", async () => dispose());
}
