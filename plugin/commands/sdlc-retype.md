---
description: Change a work item's type (human decision), e.g. a bug that is really a change. Usage /sdlc-retype REQ-004 change <reason>
argument-hint: <REQ-xxx> <feature|change|bug|task> <reason>
disable-model-invocation: true
allowed-tools: Bash(sdlc retype:*)
---

!`sdlc retype $ARGUMENTS 2>&1`

Report one line from this result only. Never rerun or confirm.

- Pending: **type unchanged**. Only the developer can click **Confirm** under **Waiting for you** or run `sdlc confirm <id>` in their terminal and type the REQ. Use the returned request ID.
- Changed: state the type and restart stage, note the old text remains at the spec's end, and suggest `/sdlc-run <REQ>`.
- Error: give the reason.
