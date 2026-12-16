# AI-SDLC by Yogeshwaran Magesh

This MIT-licensed fork is maintained by [Yogeshwaran Magesh (@yogeshfromchennai)](https://github.com/yogeshfromchennai).
The original copyright and permission notice are in [LICENSE](LICENSE).

**AI agents run your software lifecycle. People approve every gate.**

AI-SDLC turns a request like *"Let users export their expenses as CSV"* into reviewed, tested, released
software, in any repo, new or existing. A team of specialised Claude Code agents does the work at each stage
(requirements, design, planning, development, QA, release). An orchestrator directs them. You approve each stage,
and you, never an agent, take it to production.

```
You ask  →  Requirements  →  Design  →  Planning  →  Development  →  QA  →  Release  →  🚀 You go live
                   👤 you approve after every stage
```

- **32 agents, one per job:** analyst, architect, security reviewer, test writer, coders working in parallel,
  code and PR reviewers, functional, security, UAT and performance testers, release verifiers and more.
- **People stay in charge:** approvals, risk decisions and production deploys are human-only. The engine
  enforces this, whatever AI tool is used.
- **A live dashboard:** describe the work in plain words, watch the orchestrator and its agents work, approve
  from the browser, and see AI cost per item, stage and agent.
- **Your rules:** agents follow your coding, testing, security and API standards, or sensible defaults you can
  edit, and fill your templates.
- **Evidence for every step:** specs, designs, plans, test reports, checks, a pull request per work item and
  release notes, all as files in your repo.

![The dashboard's Home: describe what you need, see what your AI team can do, pick up where you left off](docs/images/home.png)

## Quick start

You need [Claude Code](https://claude.com/claude-code), [uv](https://docs.astral.sh/uv/), git, and optionally
the GitHub CLI (`gh`) for pull requests.

**1. Install once per machine**

```bash
uv tool install "git+https://github.com/yogeshfromchennai/ai-sdlc@main"
claude plugin marketplace add yogeshfromchennai/ai-sdlc
claude plugin install agentic-sdlc@agentic-sdlc
sdlc --version
```

The package, marketplace, plugin namespace and MCP server retain the `agentic-sdlc` identifier for compatibility.

**2. Set up a repo (existing or new)**

```bash
cd your-repo            # a new repo: `git init` and make a first commit first
claude                  # then type: /agentic-sdlc:sdlc-init
sdlc doctor             # checks that everything is ready
```

Setup scans the code, detects the stack and its test, lint and run commands, and asks a few questions (who
approves, which stages, your own standards). It adds only:

- `sdlc.config.yaml`;
- a `.sdlc/` folder;
- `docs/standards/` and templates;
- a section in `CLAUDE.md`.

Your code is not changed.

**3. Give it work**

```bash
sdlc dashboard          # opens http://127.0.0.1:8765
```

On **Home**, describe a task or paste a Jira key or configured site's `/browse/KEY-123` link. Review the
workflow before starting agents. Manual work does not need Jira. **Jira inbox** lists the first 100 matches
from `integrations.jira.jql` when `integrations.tracker` is `jira`. Configure the site in `sdlc.config.yaml`
and credentials in **Connectors**. A key lookup searches within that query. **Import only** creates one local
item; **Import & start agents** also requests a run, subject to the existing blockers and human gates.
Already imported stories open the existing item. The configured background poller is independent: set
`integrations.jira.poll_minutes` to `0` before launching the dashboard for manual-only intake.

Use **Work items** or Ctrl+K to open a **Live run**. Select a role to filter activity, drag the divider or use
its arrow keys to resize, and open **Impact** for observed edits (not inferred dependencies). **Approvals**
keeps evidence and human decisions together. **Analytics** shows recorded checks, not a live Jenkins feed.
In Claude Code you can start manual work with `/agentic-sdlc:sdlc-new "title"` and
`/agentic-sdlc:sdlc-run REQ-001`.

**Factory Copilot** is read-only. Choose a work item to ask about blockers, edits, checks, usage, graph
status or next steps. Local answers use the dashboard server only. History is in memory, per item, until
you clear it, reload or sign out. To offer natural-language answers, the operator sets
`SDLC_FACTORY_PROVIDER=copilot` or `SDLC_FACTORY_PROVIDER=claude` in the dashboard process environment
and configures that trusted [CLI adapter](docs/autonomous-loop.md). Restart the dashboard. Each question
defaults to local. Opting in sends only that question and compact workflow facts (status, counts, Jira
presence, graph freshness and usage), not prior turns, titles, paths, files or logs. Never enter secrets.
Calls can incur provider charges, time out after 30 seconds and do not draw on the development loop's budget.
Generated answers can be wrong; check the linked evidence. Only existing controls can act on a suggestion.

In **Live run → Canvas**, select a stage, role or task to see its evidence. Steps and arrows describe the
plan, not actual concurrency. **Timeline** shows recorded events. **Context → Preview** lists possible
stage inputs and task scope. **Recorded** shows observed reads and the names assembled for loop calls
since this update, not model reasoning or proof of consumption. Observations use the latest 2,000 item
events. Estimates and metered totals may overlap. Branch graph status compares the local branch tip with
the last recorded Potpie update; opening this view does not query or refresh the graph.

When the autonomous loop is enabled and idle, **Pin** includes one recorded, approved, item-specific
design workstream or planning appendix (up to 8,000 characters) in subsequent development loop contexts.
The choice is shared by this checkout, persists in `.sdlc/run/context/`, and is checked again at assembly.
A changed or ineligible pin pauses execution. Review it again or **Exclude** it. This never removes
mandatory inputs or changes the normal stage plan.

## A look around

**Watch the agents work.** The Stage hub puts the orchestrator in the centre and every stage around it. The stage
in focus shows its sub-agents step by step: who is working, what they are doing, and who is waiting.

![Live view: the orchestrator directing each stage, the development lead's sub-agents at work](docs/images/board-live.png)

**Every work item at a glance.** The stages it goes through, each stage's agents and their progress, your reviews
between stages (✓ once approved), and the go-live step that is always yours.

![Summary view: stages, agents, review checkpoints and go live](docs/images/board-summary.png)

**Your AI team.** One lead per stage and its sub-agents, in the order they run.

![Your AI team: leads and their sub-agents](docs/images/team.png)

**Your rules.** The Library holds the standards and templates agents follow. Review, download or upload your own
version, or add a new standard or skill for the agents you choose.

![Library: standards, skills and templates](docs/images/library.png)

## How it works

| Part | What it is |
| --- | --- |
| `sdlc` command | The engine: config, work-item state, gates, the task plan, checks, pull requests, releases. Agents and people both use it, and it refuses human-only actions from agents. |
| Claude Code plugin | The agents, the `/agentic-sdlc:*` commands and hooks that record what every agent does. |
| Dashboard | The web app (`sdlc dashboard`): Jira and manual intake, live runs, approvals, agents, analytics and a library of standards, skills and templates. |

**Work types**

| Type | Stages |
| --- | --- |
| Feature | All stages |
| Change | Design only when it is big enough |
| Bug | Starts with triage and a reproduction |
| Task | Upgrades and refactors: development, QA and release |

**Production** is always deployed by a person. Agents deploy only to your test and staging environments.

## Safety

- Gates (approve or send back), decisions about known defects, and production deploys are human-only. From an
  agent they are refused or turned into a request a person must confirm.
- Headless agent runs may only use your project's own commands, `git`, `sdlc` and your package manager's
  dependency commands. A hook blocks production deploy commands.
- A built-in secret scan and your configured checks (tests, lint, audit, SAST) must pass before Development can
  be approved.

## Docs

- [Reference](docs/REFERENCE.md): every command, stage, check and setting.
- [Rolling it out across a company](docs/DISTRIBUTION.md): policy, version pins, portfolio view.
- [Company policy example](docs/org.example.yaml).
- [Changelog](CHANGELOG.md).

GitHub Copilot users can run the same agents through the `sdlc mcp` server; see the reference.

## Status and contributing

Early (0.x): expect changes. [Issues](https://github.com/yogeshfromchennai/ai-sdlc/issues) and pull requests are welcome. Run
`uv sync --extra dev && uv run pytest` before opening one, and `cd dashboard && npm ci && npm run build` if you
change the UI.

## License

MIT. The agent avatars use the [DiceBear](https://www.dicebear.com/) "Bottts" style by Pablo Stanley, free for
personal and commercial use.
