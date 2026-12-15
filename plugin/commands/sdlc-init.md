---
description: Set up Agentic SDLC in this repo — scan the code, interview the developer about stack, tools and gates, then generate sdlc.config.yaml, CLAUDE.md rules, templates and permissions.
argument-hint: "[path]"
---

Resolve `$ARGUMENTS` (default current directory) as one quoted repo path. Work there throughout. Run each command separately.

## Detect once

1. Run `sdlc --help`. If missing, stop and suggest `uv tool install --editable "<engine-root>"` (folder with `pyproject.toml`, normally `${CLAUDE_PLUGIN_ROOT}/..`).
2. Existing `sdlc.config.yaml`? Ask **Update** or **Stop** before writing. Pre-fill from it; preserve unmodified settings including models and document format. Init rebuilds config, including default `work_types`. If customizations would be lost, stop and identify them.
3. Run `sdlc detect --path "."`. Use its stack, components, commands, CI, git and standards. Read only relevant README, Makefile or CI sections for gaps. Don't execute discovered commands.

## Collect answers

Use AskUserQuestion in batches of at most four. Skip settled facts; confirm choices, not guesses. Put the current or detected option first (Detected), otherwise the suggested default (Recommended). Allow custom commands. Build one JSON object using these keys; omit unanswered fields and empty commands, not explicit false values. Never store credentials.

**Project and tools**

- `project`: `name` (folder), `type` new/existing from `suggested_type`, `compliance` multi-select SOC2, HIPAA, GDPR, PCI or none (`[]`).
- `stack`: `languages`, `framework` (resolve ambiguous `frameworks`), `package_manager`, `test_tools`, `commands`. Confirm detected components: `components.<name>` = `{"path":"backend","kind":"backend","commands":{"test":"pytest"}}`; kind frontend/backend/fullstack/other. Use repo-relative folders and per-component commands; keep repo-wide tools in `stack.commands`. Omit `components` for a single stack.
- Command keys: `install`, `test`, `lint`, `typecheck`, `build`, `e2e` where relevant, local `run`, optional DEV/QA `deploy_test`, `coverage` (pytest-cov/Vitest/Jest). Offer detected dependency `audit`, `sast` and `secrets` scanners. Every configured check must pass `sdlc check`; built-in secret scanning stays on.

**Stages and gates**

For each `stages.<name>`, use `gate` arrays of role IDs (`+` means both), `enabled` booleans and `autonomy` strings. Requirements/design/planning each: L2 Propose recommended, L1 Assist or L3 Auto with review. Development: L2 recommended or L3.

| Stage | Choices |
|---|---|
| requirements | Scope: developer, pm + tech-lead, or tech-lead |
| design | developer, tech-lead, or tech-lead + security. `security_review_on` multi-select auth, pii, payments, public APIs |
| planning | Tasks, tests and release plan: tech-lead recommended, developer or pm + tech-lead |
| development | peer; `parallel_coders` 2/3 (recommended)/4/6; `tdd` tests first yes recommended/no; `coverage_min` line % 80 recommended/70/none (omit); preserve configured `max_attempts` |
| qa | On recommended/off; qa-lead, tech-lead or developer. Functional, integration, regression, security, exploratory, compatibility, UAT, UI where applicable, performance and defect triage |
| cicd, release, production, monitoring | Multi-select; explicitly disable unselected stages. Manual CI/CD and monitoring; release readiness with release-manager; production by a person with on-call gate |

For each available `environments.dev`, `staging`, `production`, collect `deploy`, `url`, `smoke` (command array), and rollback if known. Agents may deploy only to dev/staging. Production instructions are for people only; never set production `agent_ok`.

**Integrations**

Start `integrations` with `tracker: local`, `vcs: git`, detected `ci`. Specs, state and dashboard stay local; don't ask about Jira.

- `hosts`: `["claude"]` recommended or `["claude","copilot"]`. Copilot adds `.github/agents/`, `.github/prompts/`, `.vscode/mcp.json` and `AGENTS.md` for `sdlc mcp`.
- Preserve existing `autonomous_loop` on update. Leave it disabled unless a developer explicitly opts in after reviewing `docs/autonomous-loop.md`; never set runtime trust or credentials.
- Only with a GitHub remote (`git remote -v`) and successful `gh auth status`, offer `pull_requests`: one draft PR per REQ (recommended) or off. Agents push the item branch, review and reply; people approve and merge. Explain that a person can run `sdlc github protect` in a terminal to require **Agentic SDLC / QA** and **Agentic SDLC / Release**; private repos need GitHub Pro, Team or Enterprise.

**Standards, skills and templates**

Show `standards_default` one line each (coding, testing, security, api, git, code-review, documentation, ui) and the spec, design, plan, QA and release templates. Ask which to use:

- Found files (only if `standards_found`): list proposed replacements. Map approved ones in `standards`, e.g. `"coding":"CONTRIBUTING.md"`. For extra skills use a new key, e.g. `"payments":{"path":".claude/skills/payments/SKILL.md","agents":["dev-coder","dev-code-reviewer"]}`.
- Developer paths: verify files or expand a skills folder and map as above. For a matching template tree (`spec.md`, `design/README.md`, `qa/functional.md`, `standards/coding.md`), set top-level `templates_from` to its folder. Confirm replacements before import.
- Defaults (recommended when none found): omit overrides. Unreplaced defaults remain editable.

## Generate and report

Write the answers to `.sdlc/init-answers.json` (create `.sdlc/` if needed). Run `sdlc init --path "." --answers .sdlc/init-answers.json` once. On any error report the cause and partial changes; don't retry blindly.

For Git development, ask before `git init` if missing; separately ask before a first commit if no HEAD. Stage only reviewed generated files by explicit path, never unrelated changes or runtime data. Report any outstanding prerequisite.

Summarize returned `config` and `generated`, enabled stages and gates, custom vs default standards/templates. Recommend reviewing `sdlc.config.yaml`, `## Agentic SDLC` in `CLAUDE.md`, permissions and `docs/standards/`. Browse Library or `sdlc standards` / `sdlc templates`. Next: `/sdlc-new "<title>"`, `/sdlc-run <REQ>`; `/sdlc-status` anytime.
