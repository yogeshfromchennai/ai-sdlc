---
description: Show the Agentic SDLC pipeline board, gates waiting for approval, blocked tasks and recent agent activity.
argument-hint: "[REQ-xxx]"
allowed-tools: Bash(sdlc status:*), Bash(sdlc log:*)
---

!`sdlc status $ARGUMENTS 2>&1`

Recent activity:

!`sdlc log $ARGUMENTS -n 15 2>&1`

Show the board and activity verbatim in a code block. Add up to three lines prioritizing gates, blockers and next action (`/sdlc-approve`, `/sdlc-reject`, `/sdlc-run`). Report errors; missing config: `/sdlc-init`. Don't repeat calls or act.
