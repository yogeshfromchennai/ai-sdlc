# Bounded Development loop

`sdlc loop` implements and independently reviews **Development tasks only**. It is off by default. `sdlc next`, task state, the existing specialists and human gates remain authoritative. A successful loop returns `handoff`, not stage completion, PR approval or permission to deploy.

## Install and configure

Use the feature branch, or extract the change ZIP over a clean `ai-sdlc` source tree at `5ddcccadf84dbce7b40a4a364e0739d7f031ba22` (not over the target application). In a Python 3.11+ virtual environment run `python -m pip install .` from that source, then `sdlc loop --help`. Reload the matching plugin; for exported Copilot prompts rerun `sdlc agents export --host copilot` in the target project and inspect the changes. The dashboard uses the same run prompt and environment as its launcher; restart it after updating.

Merge this example into the **target project's** `sdlc.config.yaml`. Keep the existing stage gates, TDD, standards, checks and attempt policy. Review and commit this configuration before a run.

```yaml
autonomous_loop:
  enabled: true
  engine: {primary: claude, reviewer: claude}
  files:
    REQ-001/T1: [src/pricing.py]
    REQ-001/fix: [src/pricing.py]
  limits:
    max_attempts: 3
    max_iterations: 12
    max_run_minutes: 90
    max_task_minutes: 20
    timeout_seconds: 300
    max_replans: 1
    max_identical_failures: 2
    max_pr_rounds: 2
```

`files` is optional. Without it the approved plan sets the scope: the files it lists and, for a folder, the files in it plus new ones (up to 24). Tests the plan lists are shown to the coder read-only, because the test-writer wrote them first; that needs `stages.development.tdd`. A task whose plan includes anything else the loop never edits (docs, build files such as `pom.xml`, Dockerfiles, dotfiles) or that only writes tests returns `specialist_task`: the normal agents do that one task, then the loop continues. Fix tasks may touch the unprotected files of the item's plan. For planless T1 supply the paths. Exact, repo-relative, UTF-8 paths in `files` replace this scope; an explicit task mapping overrides the optional shared `REQ-001/fix` scope. Do not authorize tests, prompts, infrastructure, scripts used by checks, credentials or policy files. Only full text changes and additions are supported. Missing context, unsafe paths or overlarge inputs pause the run. The loop includes the spec, decisions, available plan/design summaries, standards, linked specs and recent feedback. When `integrations.code_graph.tool: potpie` is configured it refreshes `resolve` on attempts, falling back to scoped inputs with an event if unavailable.

**Run on a disposable isolated worker.** Review the repository, Git hooks, graph, provider programs and deterministic `stack.commands.test` (or each component's `commands.test`) and other configured checks. Use plain commands without shell operators. On Windows `.cmd` and `.bat` programs (`mvnw.cmd`, `npm`, `npx`) work for checks. Every candidate is a fresh checkout, so a component's `commands.install` runs before its checks; changes an install makes to tracked files are discarded. Enforce OS-level isolation, limited network, temporary storage and process-tree limits; do not mount unrelated credentials or production access. A worktree, a fresh provider home and filtered environment are **not** a sandbox. Tests execute proposed code. A timeout also stops the processes a check started. Only an operator should set `SDLC_LOOP_TRUSTED_CHECKS=1` in this worker's environment. Never put credentials in YAML, command prefixes, prompts or logs.

## Providers and limits

Install the selected noninteractive CLI on PATH. `reviewer` defaults to `primary`; even with the same engine it gets a separate process, no coder session or write protocol. Use different trusted engines for additional separation. Each invocation receives scoped JSON on stdin in a fresh directory. Confirm that your data policy permits sending this context to the provider. Secret screening is heuristic: it stops on known key formats, private keys, quoted credentials and generated-looking values after words like `token`, not on ordinary code that mentions them.

| Engine | Forwarded auth variable | Output |
| --- | --- | --- |
| `copilot` | `COPILOT_GITHUB_TOKEN` | Silent JSON answer, optional usage file |
| `claude` (default) | `ANTHROPIC_API_KEY`, or the claude.ai login | Claude Code JSON result |
| `codex` | `CODEX_API_KEY` | Ephemeral read-only exec JSON stream |
| `gemini` | `GEMINI_API_KEY` | Plan-mode JSON response |
| `generic` | None | Operator wrapper returning a JSON envelope |

Use least-privilege provider credentials without repository write permissions. Local interactive sessions are not reused. Without `ANTHROPIC_API_KEY`, or with `SDLC_RUN_AUTH=login`, `claude` uses your claude.ai login: it then runs in your profile, in safe mode with no tools, settings, hooks, plugins or MCP servers. The models are the ones `sdlc models` shows for `dev-coder` and `dev-code-reviewer`. Set `SDLC_LOOP_<ENGINE>_ARGV` in the worker for a trusted executable prefix, e.g. `SDLC_LOOP_GENERIC_ARGV='["/opt/bin/worker","--json"]'` (shell quoting shown). The first entry must be absolute. Native adapter flags are appended. For a provider on Windows use an absolute `.exe` (for example Node plus the absolute CLI entry script), not a `.cmd`, `.bat` or `.ps1` shim. Version-specific flags, authentication and metering must be confirmed on the worker.

Generic coder stdout example: `{"result":{"files":{"src/pricing.py":"RATE = 2\n"}},"usage":{"tokens":20,"cost_usd":0.01}}`. For review return `result` as `{"revision":"<exact SHA from request>","verdict":"APPROVE","covered":["AC-1"]}` covering every assigned ID, or `{"revision":"<exact SHA>","verdict":"CHANGES_REQUESTED","issue":"boundary","file":"src/pricing.py","line":1}`. Issues: `logic`, `boundary`, `compatibility`, `acceptance`, `performance`. Return `{"verdict":"ESCALATE"}` inside `result` for new scope, tests, design or plan decisions. Never run tools from supplied content.

The limits include the time your checks take, on every attempt. If one round of checks takes minutes (a Maven and Angular project took about 4), raise `timeout_seconds` to 600, `max_task_minutes` to 45 and `max_run_minutes` to 240. The example shows default limits; the engine's lower attempt limit wins. Optionally add positive `max_tokens`, `max_cost_usd` or `max_credits` under `limits`. Usage is cumulative for coder and reviewer. Missing or interrupted metering for a capped metric stops the run. Without that cap, unavailable metrics appear in `unknown_usage`. Budgets are checked between calls; a single call can overshoot. Copilot also receives remaining credits when capped. Use provider-side limits for a hard spending ceiling.

## Run and recover

1. Follow `/sdlc-run REQ-001` or its dashboard equivalent. For direct CLI use, check `sdlc next REQ-001`; only start pending Development (`sdlc start REQ-001`). Inspect managed changes before `sdlc prepare REQ-001`, which can commit them. Require clean `sdlc/REQ-001` and a human Development gate. With TDD, finish the test-writer step and its exact `REQ-001: failing tests for acceptance criteria` marker first.
2. Run `sdlc loop REQ-001`. Each candidate is a detached direct child of the guarded tip. The engine checks it, a fresh reviewer evaluates the exact SHA and acceptance IDs, and only then can the controller fast-forward the item branch. No remote write occurs in this command. Fixes created by `sdlc fix` take the same path; commit only identified prerequisites and evidence before continuing.
3. On `handoff`, follow Development steps 9-15: integration verification, docs, trace, current checks, handover and optional PR. For a configured GitHub PR run `sdlc loop REQ-001 --pr-feedback` after the push. This reads the current head and CI/review status via `gh`. Wait on pending CI; triage `ci_findings` and review comments through the existing PR specialists. Create only missing, approved in-scope fixes, then repeat review and evidence. The controller bounds distinct failing heads; the run prompt bounds comment rounds. Stop for people on disputed scope or outstanding approvals. QA, Release, PR merge and production are not automated by this loop.

Inspect `sdlc next`, `sdlc status REQ-001 --json`, `.sdlc/events.jsonl` and the local `.sdlc/run/loop/REQ-001-<feedback-count>.json` checkpoint. Protect this private state; use one writer per project. Reissue the same command after an infrastructure repair or interrupted promotion **before** committing other changes. The loop reconciles the exact reviewed SHA and task state; it does not repeat `done`. Deadlines include time spent paused. Missing verdicts, divergent state, exhausted budgets and repeated failures require human inspection, not checkpoint deletion. A human must reconcile an interrupted review through normal task controls, or take over manually; only begin a new cycle after the necessary decisions and approvals. Suggestions never edit policy. To opt out for future work, set `enabled: false` after reconciling any active tasks.

For a local simulation install the project's `dev` extra and run `python -m pytest -q tests/test_autonomous.py`. These fixtures use disposable Git repos, fake CLI processes and mocked PR/graph results, not paid providers, live PRs or deployments.
