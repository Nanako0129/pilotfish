# Live check record

One run, 2026-12-17, pi 1.10.0 on macOS, model `google-ai-ultra/gemini-3.5-flash-lite`, extension loaded with `-e plugin-pi/extensions/pilotfish.ts`. Every run used a temporary `--agent-dir` (not the user's `~/.pi/agent`) that configured one stdio MCP server, `canary`, with `direct` exposure, and a scratch git repository. Raw JSON streams were kept locally and are not committed: they carry local paths and session ids.

"Tool list" below is the `toolsAdded` of the system message in pi's JSON event stream, not the model's own report.

| Check | How | Observed |
|---|---|---|
| Dispatch | Main asked to run `scout` on "read README.md" | One `pilotfish_agent` call; the result was the file's content, `details.model` = the parent's model |
| Read-only role cannot write | `scout` told to create a file with any tool | Tool list `read, grep, find, ls`; the file did not exist afterwards |
| No nesting | `executor` told to call `pilotfish_agent` | Not in its tool list (`read, grep, find, ls, bash, edit, write`) |
| No MCP in children | Exact `buildChildArgs` argv, canary configured | Parent tool list had `mcp__canary__canary`; `scout` and `executor` children did not, and no child output contained the canary's reply |
| Policy injected in main only | System message sections | Main has section `pilotfish_policy` equal to `rules/POLICY.md`; a child has none |
| `--no-approve` | Project `.pi/settings.json` with a `shellCommandPrefix` that creates a marker; `verifier` runs `echo hi` | No marker; the same argv with `--approve` created it (control) |
| Literal task | Tasks `--approve` and `@/etc/passwd` (passed in argv at the time; the task now goes on stdin, where `@/etc/passwd` was also measured to stay literal) | The user message was `Task: --approve` / `Task: @/etc/passwd`, no file attached. The scout then read `/etc/passwd` with `read`: the read tool has no path scope (see README) |
| `childExtensions` scope | An extension that writes a marker when loaded | Loaded for `verifier`, not for `scout`. Its own tools did not appear in the child: `--tools` filters them |
| Role outside the enum | Main asked to pass role `../x` | Rejected by pi's schema validation |
| Model override | `pilotfish.json` `models.scout` | `google-ai-ultra/flash` rejected before any child started; `google-ai-ultra/gemini-3.5-flash-lite:low` ran |
| Cut-off reply | A temporary `modelOverrides` `maxTokens: 150` on the model, `scout` given a long task | The child exited 0 with its last message on `length`; the call failed with `pilotfish scout failed (exit 0, stop length)` |
| Shell role without a `childExtensions` choice | No `pilotfish.json`; then `[]`; then one extension that writes a marker | `verifier` refused with the remedy while `scout` ran; with `[]` it ran; with the extension it ran and the marker appeared |
| Long report | `scout` told to return a 61,000-byte file verbatim | The tool result was cut at 51,200 bytes and ended with the path of a 0600 file holding the full 60,999-byte answer |
| Task on stdin | A task containing a marker string, `--approve` and `@/etc/passwd`; `ps -axww` sampled every second during the run | The scout did the task; the child process showed only `pi` in the process list and never the marker |
| Provider an extension registers | Parent loads an extension registering `acmefake`; `models.scout = acmefake/acme-chat` | Refused before any child started, naming the provider and the fix |
| Same, bash role with `childExtensions` | `models.executor = acmefake/acme-chat` and `childExtensions` listing the provider's own extension | Still refused before any child started (no exception for `childExtensions`) |
| Brief starting with `/` | Task `/review README.md: …` | Reached the scout as text (`Task: ` prefix on stdin); it answered about the file |
| Comment keys in `models` | `"_comment": ["pin", "reviewers"]` next to a real pin | Ignored; the scout ran |
| Malformed `pilotfish.json` | Truncated JSON; `childExtensions` as a string | Both failed the call with an error naming the file |

Not checked live: abort (Escape) while a child runs, the thinking level the child actually used, Windows, and any provider other than `google-ai-ultra`.
