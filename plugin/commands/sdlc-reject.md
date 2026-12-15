---
description: Send the waiting gate back to the agents with feedback (human decision). Usage /sdlc-reject REQ-001 what to change
argument-hint: <REQ-xxx> <what to change>
disable-model-invocation: true
allowed-tools: Bash(sdlc reject:*)
---

!`sdlc reject $ARGUMENTS 2>&1`

Report one line from this result only. Never rerun or confirm.

- Pending: **not sent back**. Only the developer can click **Confirm** under **Waiting for you** or run `sdlc confirm <id>` in their terminal and type the REQ. Use the returned request ID.
- Rejected: `/sdlc-run <REQ>` resumes this stage with their feedback.
- Error: give the reason.
