---
description: Approve the gate a work item is waiting at (human decision). Usage /sdlc-approve REQ-001 [comment]
argument-hint: <REQ-xxx> [comment]
disable-model-invocation: true
allowed-tools: Bash(sdlc approve:*)
---

!`sdlc approve $ARGUMENTS 2>&1`

Report one line from this result only. Never rerun or confirm.

- Pending: **not approved**. Only the developer can click **Confirm** under **Waiting for you** or run `sdlc confirm <id>` in their terminal and type the REQ. Use the returned request ID.
- Approved: name the next stage; suggest `/sdlc-run <REQ>` if automated.
- Error: give the reason and suggest `sdlc status <REQ>`.
