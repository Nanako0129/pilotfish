#!/bin/sh
# SessionStart hook: warn when a session runs on a fast/weak, composite or
# low-effort tier that Main and the four review/security roles should not use.
# agy fires SessionStart for every conversation, subagents included (measured
# on agy 1.5.15 and 1.6.1), so the message tells cheap roles to ignore it and
# tells review/security roles to surface it in their reply.
# Denylist of non-frontier, composite and low-effort tiers seen so far
# (hydrogen, helium, flash, lite, orchestrator, -low / (low)). Any other name,
# including "auto", passes silently; extend the list when another weak tier
# ships.
# The first "modelName" key wins. One inside lastUserInput cannot match: its
# quotes are escaped there.
model=$(grep -o '"modelName"[[:space:]]*:[[:space:]]*"[^"]*"' | head -n 1 |
  sed 's/^"modelName"[[:space:]]*:[[:space:]]*"//; s/"$//')
case "$(printf '%s' "$model" | tr '[:upper:]' '[:lower:]')" in
  *hydrogen*|*helium*|*flash*|*lite*|*orchestrator*|*-low|*"(low)"*)
    # Only the name is echoed into JSON: drop anything that could break the string.
    shown=$(printf '%s' "$model" | tr -cd 'A-Za-z0-9._/ ()-')
    printf '{"injectSteps":[{"systemMessage":{"systemMessage":"pilotfish: this conversation runs on %s (a fast, composite, or low-effort tier). If you are the main agent: switch to a single frontier model (Medium effort or higher), or pass a single frontier model in invoke_subagent Model (Medium+ for plan-verifier/verifier/security-executor, High+ for security-reviewer; or use pilotfish-swarm for models outside invoke_subagent Model options), and say so whenever a review ran below the floor. If you are pilotfish-scout, pilotfish-mech-executor, or pilotfish-executor, ignore this message. If you are pilotfish-plan-verifier, pilotfish-verifier, pilotfish-security-reviewer, or pilotfish-security-executor, do NOT ignore it: state at the top of your reply that this run used %s (below the frontier/effort floor)."}}]}\n' "$shown" "$shown" ;;
  *) printf '{}\n' ;;
esac
