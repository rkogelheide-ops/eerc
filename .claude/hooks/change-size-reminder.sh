#!/usr/bin/env bash
# UserPromptSubmit hook: when a prompt names an issue or asks to implement or
# fix something, remind the agent of the "Change size" rule in AGENTS.md.
# Whatever it prints on stdout is added to the agent's context.
input=$(cat)
if printf '%s' "$input" | grep -Eiq '#[0-9]+|umsetz|implement|\bfix|\bbug|issue'; then
  echo 'Reminder (AGENTS.md "Change size"): if this prompt starts work on a change, classify it as small or normal in the first line of your reply, before touching code. Normal = counts, design doc, plan, owner OK, then code, fresh reviewer before the PR, full suite once. Small = issue comment, fix, targeted tests only.'
fi
exit 0
