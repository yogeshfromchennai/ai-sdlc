// Types mirror schema/state.schema.json and schema/event.schema.json.

export type StageStatus = "pending" | "in_progress" | "awaiting_approval" | "approved" | "skipped" | "blocked";
export type TaskStatus = "pending" | "running" | "in_review" | "done" | "failed" | "blocked";

export interface StageState {
  status: StageStatus;
  gate: string[];
  artifacts: string[];
  feedback: { by: string; comment: string; at: string }[];
  summary?: string;
  started?: string;
  ended?: string;
  awaiting_since?: string;
  decision?: { result: string; by: string; comment: string; at: string };
}

export interface Task {
  id: string;
  title: string;
  deps: string[];
  files: string[];
  acceptance: string[];
  status: TaskStatus;
  attempts: number;
  branch: string;
  log: { ts: string; action: string; note: string }[];
}

export type WorkTypeName = "feature" | "change" | "bug" | "task";

export interface Link {
  rel: "updates" | "fixes" | "blocked_by";
  req: string;
}

export interface Defect {
  id: string;
  title: string;
  severity: "critical" | "high" | "medium" | "low";
  blocker: boolean;
  status: string;
  task: string | null;
  found_by: string;
  duplicate_of?: string;
  log: { ts: string; action: string; note: string; by: string }[];
}

export interface Effort {
  ai: { cost_usd: number; hours: number; runs: number; estimated: boolean } | null;
  human: { hours: number; done_hours: number; basis: string; rough: boolean; parts: { stage: string; hours: number }[] } | null;
}

export interface Item {
  checks?: { ts: string; head: string; passed: boolean; results: { name: string; status: string }[] };
  pr?: { number: number; url: string; head: string; updated: string; draft?: boolean; label?: string;
         statuses?: Record<string, string> } | null;
  jira?: { key: string; url: string; status?: string; issuetype?: string };
  id: string;
  title: string;
  type?: WorkTypeName; // missing on items made before work types: a feature
  links?: Link[];
  size?: string | null;
  defects?: Defect[];
  created: string;
  updated: string;
  status: "active" | "blocked" | "done";
  current_stage: string | null;
  stages: Record<string, StageState>;
  tasks: Task[];
  history: { ts: string; what: string; [k: string]: unknown }[];
  deployments?: { env: string; ok: boolean; version?: string; ts: string; by: string }[];
}

export interface Run {
  id: string;
  req: string;
  command: string;
  log: string;
  started: string;
  pid: number | null;
  status: "running" | "finished" | "failed" | "stopped" | "paused";
  exit_code: number | null;
  ended: string | null;
  error?: string | null;
  summary?: string | null;
  cost_usd?: number | null;
  session_id?: string | null;
  resumed_from?: string | null;
}

export interface FlowStage {
  stage: string;
  title: string;
  status: StageStatus;
  lead: string;
  human: boolean;
  automated: boolean;
  gate: string[];
  decided_by?: string | null;
  agents: { name: string; step: number; status: "done" | "working" | "waiting" | "skipped"; runs: number; reason?: string }[];
  extra: { name: string; status: "done" | "working" | "waiting"; runs: number }[];
}

export interface GoLive {
  state: "ready" | "live";
  env: string;
  version: string;
  pr?: { number: number; url: string; draft?: boolean; label?: string } | null;
  deploy_command?: string | null;
  url?: string | null;
  deployed?: { version?: string; by: string; ts: string } | null;
}

export interface Coders { effective: number; own: number | null; default: number; max: number }

export interface BranchGit { branch: string; remote: string; on_remote: boolean; ahead: number; head: string }

export interface ItemDetail extends Item {
  loop?: { max_iterations: number; max_attempts: number; max_run_minutes: number;
    iterations?: number; unavailable?: boolean; reasons?: Record<string, string> } | null;
  stage_titles: Record<string, string>;
  git?: BranchGit | null;
  auto_push?: boolean;
  auto_merge?: boolean;
  coders?: Coders;
  can_retype: boolean;
  deployments?: { env: string; commit: string; version?: string; ts: string; by: string; ok: boolean }[];
  smoke?: { env: string; ok: boolean; ts: string }[];
  reviews: Record<string, string>;
  run: Run | null;
  user?: string;
  flow?: FlowStage[];
  last_run?: Run | null;
  agents_active?: boolean;
  paused?: { finished: { name: string; task?: string | null }[]; interrupted: { name: string; task?: string | null }[];
             cost_usd?: number | null; paused_at?: string | null } | null; // agents at work, started here or elsewhere (e.g. from a terminal)
  latest_run?: Run | null;
  go_live?: GoLive | null;
  doc_format?: DocFormat;
  doc_format_own?: boolean; // set for this item (sdlc new --format), not the repo's
  blockers?: Blocker[];
  next: { action: string; message?: string; stage?: string; steps?: { agent: string; does: string; output: string }[] };
}

export interface StageInfo {
  name: string;
  title: string;
  purpose: string;
  automated: boolean;
  agents: string[];
  enabled?: boolean;
  autonomy?: string;
  gate?: string[];
  parallel_coders?: number;
}

export interface WorkType {
  name: WorkTypeName;
  title: string;
  purpose: string;
  stages: string[];
  stage_titles: Record<string, string>;
  design_if_size: string[];
  agents: Record<string, string[]>;
}

export interface Project {
  root: string;
  project: { name: string; type: string; compliance: string[] };
  stack: { languages: string[]; framework: string | null; commands: Record<string, string> };
  stages: StageInfo[];
  work_types: WorkType[];
}

export interface SdlcEvent {
  ts: string;
  source: "engine" | "hook" | "agent" | "jira";
  event: string;
  req?: string;
  stage?: string;
  task?: string;
  agent?: string;
  agent_id?: string;
  status?: string;
  detail?: string;
  tool?: string;
  by?: string;
}

export interface LiveAgent {
  agent_id: string;
  agent: string;
  req?: string;
  task?: string;
  started: string;
  last: string | null;
  last_ts: string;
  actions: number;
}

export interface Metrics {
  items: { total: number; active: number; blocked: number; done: number };
  gates: { approved: number; rejected: number; rework_rate: number | null; avg_wait_min: number | null };
  tasks: { total: number; done: number; first_try: number; blocked: number };
  agents: { runs: number; tool_calls: number };
  stage_minutes: { stage: string; title: string; avg: number | null; count: number }[];
  by_type: { type: WorkTypeName; title: string; total: number; open: number; done: number; avg_cycle_h: number | null }[];
  ai: Usage;
}

export interface UsageRow {
  name: string;
  tokens: number;
  cost_usd: number;
  unpriced_tokens: number;
}

export interface Usage {
  total: UsageRow;
  runs_actual_usd: number;
  by_item: UsageRow[];
  by_stage: UsageRow[];
  by_agent: UsageRow[];
  by_model: UsageRow[];
  note: string;
}

export const tokens = (n: number) =>
  n >= 1_000_000 ? `${(n / 1_000_000).toFixed(1)}M` : n >= 1000 ? `${Math.round(n / 1000)}K` : String(n);
export const usd = (n: number) => (n >= 100 ? `$${Math.round(n)}` : `$${n.toFixed(2)}`);

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(path, init);
  if (r.status === 401) window.dispatchEvent(new Event("sdlc-signed-out")); // session ended: show the login screen
  if (!r.ok) {
    let msg = r.statusText;
    try {
      msg = (await r.json()).detail ?? msg;
    } catch {
      /* not JSON */
    }
    throw new Error(msg);
  }
  return r.json();
}

// The server puts a per-launch token in the page; human actions must carry it (agents calling the API cannot).
const humanToken = () => document.querySelector<HTMLMetaElement>('meta[name="sdlc-human"]')?.content ?? "";

const post = (path: string, body: unknown) =>
  req<{ ok: boolean; next_stage?: string | null; message?: string }>(path, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-SDLC-Human": humanToken() },
    body: JSON.stringify(body),
  });

export interface PendingRequest {
  id: string;
  action: string;
  req: string;
  summary: string;
  ts: string;
  from: string;
}

export const api = {
  project: () => req<Project>("/api/project"),
  items: () => req<Item[]>("/api/items"),
  item: (id: string) => req<ItemDetail>(`/api/items/${id}`),
  events: (limit = 200, reqId?: string) =>
    req<SdlcEvent[]>(`/api/events?limit=${limit}${reqId ? `&req=${reqId}` : ""}`),
  live: () => req<LiveAgent[]>("/api/live"),
  metrics: () => req<Metrics>("/api/metrics"),
  effort: () => req<Record<string, Effort>>("/api/effort"),
  file: (path: string) => req<{ path: string; content: string }>(`/api/file?path=${encodeURIComponent(path)}`),
  approve: (id: string, comment: string) => post(`/api/items/${id}/approve`, { comment }),
  reject: (id: string, comment: string) => post(`/api/items/${id}/reject`, { comment }),
  decideDefect: (id: string, defect: string, action: "defer" | "accept" | "reopen", comment: string) =>
    post(`/api/items/${id}/defects/${defect}`, { action, comment }),
  retype: (id: string, type: WorkTypeName, comment: string) => post(`/api/items/${id}/retype`, { type, comment }),
  unblock: (id: string, task: string) => post(`/api/items/${id}/tasks/${task}/unblock`, {}),
  run: (id: string) => req<Run>(`/api/items/${id}/run`, { method: "POST", headers: { "X-SDLC-Human": humanToken() } }),
  pending: () => req<PendingRequest[]>("/api/pending"),
  usage: (id?: string) => req<Usage>(`/api/usage${id ? `?req=${id}` : ""}`),
  confirm: (rid: string) => post(`/api/pending/${rid}/confirm`, {}),
  dismiss: (rid: string) => post(`/api/pending/${rid}/dismiss`, {}),
  runs: () => req<Run[]>("/api/runs"),
  runLog: (runId: string) => req<{ run: Run; text: string }>(`/api/runs/${runId}/log`),
  stopRun: (runId: string, pause = false) =>
    req<Run>(`/api/runs/${runId}/stop${pause ? "?pause=true" : ""}`, { method: "POST", headers: { "X-SDLC-Human": humanToken() } }),
  resume: (id: string) => req<Run>(`/api/items/${id}/resume`, { method: "POST", headers: { "X-SDLC-Human": humanToken() } }),
};

export function since(ts: string | undefined, now = Date.now()): string {
  if (!ts) return "";
  const s = Math.max(0, Math.round((now - new Date(ts).getTime()) / 1000));
  if (s < 60) return `${s}s`;
  if (s < 3600) return `${Math.floor(s / 60)}m`;
  if (s < 86400) return `${Math.floor(s / 3600)}h ${Math.floor((s % 3600) / 60)}m`;
  return `${Math.floor(s / 86400)}d`;
}

export function clock(ts: string): string {
  return new Date(ts).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

export const typeOf = (i: Item): WorkTypeName => i.type ?? "feature";

/** Stage title for this item: a bug's Requirements stage is called Triage. */
export function stageTitle(project: Project | null, item: Item, stage: string): string {
  const wt = project?.work_types?.find((w) => w.name === typeOf(item));
  return wt?.stage_titles[stage] ?? project?.stages.find((s) => s.name === stage)?.title ?? stage;
}

export const shortAgent = (a?: string) => (a ?? "").replace(/^(agentic-sdlc|sdlc-pilot):/, "");

// ---- Home page: the agent team, the last unfinished job, and new requests ----

export interface TeamAgent {
  name: string;
  does: string;
  output: string;
  about: string;
  model: string;
  step: number;
  when: string;
  for: string[];
  status: "ready" | "working";
}

export interface TeamLead {
  stage: string;
  title: string;
  lead: string;
  purpose: string;
  status: "ready" | "working" | "off" | "human";
  enabled: boolean;
  gate: string[];
  agents: TeamAgent[];
}

export interface LastJob {
  req: string;
  title: string;
  type: WorkTypeName;
  updated: string;
  stage: string | null;
  stage_title: string;
  action: string;
  message: string;
  can_resume: boolean;
  running: boolean;
  turn: "agents" | "you" | "waiting";
  paused?: boolean;
  others: number;
}

export interface Home {
  user: string;
  project: string;
  team: TeamLead[];
  last_job: LastJob | null;
  work_types: { name: WorkTypeName; title: string; purpose: string; plan: PlanStep[] }[];
}

export interface PlanStep {
  stage: string;
  title: string;
  agents: string[];
  gate: string[];
  automated: boolean;
  note: string;
}

export interface Proposal {
  type: WorkTypeName;
  type_title: string;
  purpose: string;
  title: string;
  links: Link[];
  related: { req: string; title: string; shared: string[]; score: number }[];
  reasons: string[];
  confidence: "high" | "medium" | "low";
  plan: PlanStep[];
  plans: Record<WorkTypeName, PlanStep[]>;
  types: Record<WorkTypeName, string>;
}

export interface Started {
  blockers?: Blocker[];
  req: string;
  title: string;
  type: WorkTypeName;
  stage: string;
  spec: string;
  run: Run | null;
  run_error?: string;
}

export const homeApi = {
  home: () => req<Home>("/api/home"),
  classify: (text: string) =>
    req<Proposal>("/api/home/classify", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text }),
    }),
  start: (body: { text: string; title: string; type: WorkTypeName; links: Link[]; run: boolean; parallel_coders?: number | null }) =>
    req<Started>("/api/home/start", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-SDLC-Human": humanToken() },
      body: JSON.stringify(body),
    }),
};

/** "req-ambiguity-checker" → "Ambiguity checker" */
export const agentTitle = (name: string) => {
  const s = shortAgent(name).replace(/^(req|design|plan|dev|qa|rel)-/, "").replace(/-/g, " ");
  const words = s.replace(/\b(nfr|api|ux|ui|uat|pr|qa)\b/g, (w) => w.toUpperCase());
  return words.charAt(0).toUpperCase() + words.slice(1);
};

// ---- Library: standards, skills and templates ----

export type LibSource = "default" | "company" | "edited" | "yours" | "missing";

export interface LibStandard {
  name: string;
  title: string;
  about: string;
  path: string;
  source: LibSource;
  exists: boolean;
  agents: string[];
  all?: boolean;
  kind: "standard" | "skill";
}

export interface LibTemplate {
  name: string;
  title: string;
  path: string;
  group: string;
  source: LibSource;
  exists: boolean;
  agents: string[];
  variant: "short" | "long" | "both"; // spec and change have a short and a long version
  in_use: boolean; // new work items start from it with the repo's documents.format
  pair: string | null; // the other version's template name
}

export interface Library {
  standards: LibStandard[];
  templates: LibTemplate[];
  format: DocFormat;
  found: { path: string; kind: "standard" | "skill"; suggested_for: string }[];
  agents: string[];
}

export type LibKind = "standard" | "template";
interface LibChange { ok: boolean; path: string; previous?: string | null; entry: LibStandard | LibTemplate | null }
const send = <T,>(path: string, method: string, body?: unknown) =>
  req<T>(path, {
    method,
    headers: { "Content-Type": "application/json", "X-SDLC-Human": humanToken() },
    body: body === undefined ? undefined : JSON.stringify(body),
  });

export interface CodeGraph {
  ok: boolean; error: string | null; daemon_up?: boolean; backend?: string; backend_ready?: boolean; pot?: string;
  sources: string[]; counts: { claims?: number; entities?: number; predicates?: number; invalidated?: number };
  freshness: { oldest?: string; newest?: string }; views: string[]; skills_missing: string[]; next?: string;
  quality: { status?: string; open_conflicts?: number; open_findings?: number; counts: Record<string, number> };
  agent_lookups: number; recent_lookups: { run: string; command: string }[];
  update: {
    running?: { req: string; since: string; head: string; started: string } | null;
    last?: { req: string; ok: boolean; at: string; summary?: string; error?: string; files?: number; since?: string; head?: string; cost_usd?: number };
  };
}

export interface GraphNode { id: string; name: string; kind: string; summary: string; created?: string }
export interface GraphLink { source: string; target: string; name: string; fact: string; created?: string }
export interface GraphData { nodes: GraphNode[]; links: GraphLink[] }

export const graphApi = {
  status: () => req<CodeGraph>("/api/codegraph"),
  explorer: () => sendJson<{ url: string }>("/api/codegraph/explorer", {}),
  graph: () => req<GraphData>("/api/codegraph/graph"),
  update: (req: string) => sendJson<{ started: boolean; files: number }>("/api/codegraph/update", { req }),
};

export const libraryApi = {
  get: () => req<Library>("/api/library"),
  downloadUrl: (kind: LibKind, name: string) => `/api/library/${kind}/download?name=${encodeURIComponent(name)}`,
  replace: (kind: LibKind, name: string, content: string, filename: string) =>
    send<LibChange>(`/api/library/${kind}/${name}`, "POST", { content, filename }),
  reset: (kind: LibKind, name: string) => send<LibChange>(`/api/library/${kind}/${name}/reset`, "POST"),
  similar: (title: string, content: string) =>
    req<{ match: { name: string; title: string; reason: string } | null }>(
      `/api/library/similar?title=${encodeURIComponent(title)}`,
      { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ content }) }),
  add: (body: { name: string; title: string; agents: string[] | "all"; skill: boolean; content: string; filename: string }) =>
    send<LibChange>("/api/library/standard", "POST", body),
  remove: (name: string) => send<LibChange>(`/api/library/standard/${name}`, "DELETE"),
};

// ---- What a person must fix before agents can start ----

export interface Blocker {
  code: "spec" | "uncommitted" | "other_branch" | "stuck_worktree" | "orphan_task" | "bad_commits" | "agent_help";
  blocking?: boolean;
  steps?: string[];
  known?: boolean;
  decision?: boolean;
  title: string;
  detail: string;
  action: "edit_spec" | "commit" | "switch" | "free_worktrees" | "reset_tasks" | "fix_commits" | "read";
  pushed?: boolean;
  commits?: { sha: string; subject: string }[];
  sections?: string[];
  file?: string;
  files?: string[];
  target?: string;
  branch?: string;
}

export interface SpecForm {
  file: string;
  type: WorkTypeName;
  gaps: string[];
  sections: { name: string; required: boolean; kind: "text" | "checklist"; hint: string; value: string; filled: boolean }[];
}

const sendJson = <T,>(path: string, body: unknown) =>
  req<T>(path, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-SDLC-Human": humanToken() },
    body: JSON.stringify(body),
  });

export type RunSection = "canvas" | "context" | "impact" | "evidence" | "activity";
export type Destination = RunSection | "approvals";
export type FactoryAnswer = {
  mode: string; answer: string; notice: string; meter: { cost_usd?: number; tokens?: number; credits?: number };
  sources: { id: string; text: string; target: Destination }[];
};
export type Observation = {
  index: number;
  kind: string; at: string | null; stage: string | null; task: string | null; agent: string | null;
  model?: string; run?: string; path?: string; elapsed_seconds?: number; tokens?: number; cost_usd?: number;
  credits?: number; estimate?: number | null; attempt?: number; graph?: boolean; feedback?: boolean; previous?: boolean;
  manifest?: Record<string, string[]>;
};
export interface ContextReference {
  path: string; source: string; required: boolean; planned: boolean; state: string; id?: string; digest?: string;
}
export interface ItemContext {
  scope: Record<string, string[]>; artifacts: Record<string, string[]>; ready: string[];
  roles: Record<string, { model: string | null; output: string }>; graph: string; references: ContextReference[];
  events: Observation[]; limited: boolean; has_pin?: boolean; stale?: boolean; warning?: string; enabled?: boolean;
}
export const factoryApi = {
  mode: () => req<{ provider: string | null }>("/api/factory"),
  ask: (id: string, question: string, provider: boolean) =>
    sendJson<FactoryAnswer>(`/api/items/${id}/ask`, { question, use_provider: provider }),
  context: (id: string) => req<ItemContext>(`/api/items/${id}/context`),
  pin: (id: string, ref?: ContextReference) =>
    sendJson<{ saved: boolean }>(`/api/items/${id}/context`, { choice: ref?.id ?? null, digest: ref?.digest }),
};

export const fixApi = {
  all: () => req<{ req: string; title: string; type: WorkTypeName; blockers: Blocker[] }[]>("/api/blockers"),
  spec: (id: string) => req<SpecForm>(`/api/items/${id}/spec`),
  saveSpec: (id: string, values: Record<string, string>) => sendJson<SpecForm>(`/api/items/${id}/spec`, { values }),
  suggestSpec: (id: string) =>
    sendJson<{ values: Record<string, string>; cost_usd: number | null; model: string }>(`/api/items/${id}/spec/suggest`, {}),
  commit: (files: string[], message: string, target: string) =>
    sendJson<{ branch: string; commit: string; switched: boolean; from?: string; note?: string }>(
      "/api/git/commit", { files, message, target }),
  explainHelp: (id: string) => sendJson<{ steps: string[]; cost_usd: number | null }>(`/api/items/${id}/help/explain`, {}),
  decide: (id: string, accepted: boolean, note: string) =>
    sendJson<{ ok: boolean; spec: string }>(`/api/items/${id}/decision`, { accepted, note }),
  helpHandled: (id: string) => sendJson<{ ok: boolean }>(`/api/items/${id}/help-handled`, {}),
  fixCommits: (id: string) => sendJson<{ dropped: string[]; reworded: string[]; force_pushed?: boolean; backup?: string }>(`/api/items/${id}/fix-commits`, {}),
  resetTasks: (id: string) => sendJson<{ reset: string[] }>(`/api/items/${id}/reset-tasks`, {}),
  freeWorktrees: (id: string) => sendJson<{ freed: string[] }>(`/api/items/${id}/free-worktrees`, {}),
  switchTo: (target: string) => sendJson<{ branch: string; from: string }>("/api/git/switch", { target }),
  runAnyway: (id: string) =>
    req<Run>(`/api/items/${id}/run?force=true`, { method: "POST", headers: { "X-SDLC-Human": humanToken() } }),
};

// ---- Claude Code sign-in ----

export const isAuthError = (m?: string | null) =>
  !!m && /authenticat|oauth|session expired|sign-in has expired|not (logged|signed) in|invalid api key/i.test(m);

export const authApi = {
  status: () => req<{ logged_in: boolean; method?: string; email?: string; detail?: string }>("/api/claude/auth"),
  login: () => req<{ started: boolean }>("/api/claude/login", { method: "POST", headers: { "X-SDLC-Human": humanToken() } }),
};

// ---- Live control-room view of a stage ----

export interface LiveRun {
  id: string; agent: string; task?: string | null; start: string; stop: string | null; actions: number;
  last: string | null; last_ts: string; result: string | null; took: number | null;
}

export interface LiveStage {
  stage: string | null;
  stages: string[];
  title?: string;
  lead?: string;
  status?: StageStatus;
  gate?: string[];
  running?: boolean;
  orchestrator?: { status: "working" | "idle"; last: string | null; last_ts: string | null; actions: number };
  agents?: { name: string; step: number; status: "done" | "working" | "waiting" | "skipped"; planned: boolean; runs: LiveRun[]; reason?: string }[];
  handoffs?: { ts: string; kind: "dispatch" | "done" | "orchestrator" | "human" | "engine"; agent: string; text: string; took?: number | null }[];
}

export const liveApi = {
  stage: (id: string, stage?: string) =>
    req<LiveStage>(`/api/items/${id}/live${stage ? `?stage=${encodeURIComponent(stage)}` : ""}`),
};

export const dur = (s: number | null | undefined) =>
  s == null ? "" : s < 60 ? `${s}s` : s < 3600 ? `${Math.floor(s / 60)}m ${s % 60}s` : `${Math.floor(s / 3600)}h ${Math.floor((s % 3600) / 60)}m`;

// ---- Open questions the agents left for the review ----

export interface OpenQuestion {
  id: string; text: string; answered: boolean; answer: string; blocking: boolean; options: { key: string; label: string }[];
}
export interface Questions { file: string | null; questions: OpenQuestion[]; open: number; blocking_open: number; saved?: string[] }

export const qApi = {
  get: (id: string) => req<Questions>(`/api/items/${id}/questions`),
  save: (id: string, answers: Record<string, string>) => sendJson<Questions>(`/api/items/${id}/questions`, { answers }),
  suggest: (id: string) => sendJson<{ answers: Record<string, string>; cost_usd: number | null }>(`/api/items/${id}/questions/suggest`, {}),
};

// ---- Settings: document format and the model each agent runs on (sdlc.config.yaml) ----

export type DocFormat = "short" | "long";

export interface DocInfo {
  name: string;
  title: string;
  group: string;
  agents: string[];
  short: { template: string; own_template: boolean; words: number | null };
  long: { template: string; own_template: boolean; words: number | null };
}

export interface ModelSettings {
  profile: string;
  orchestrator: string;
  default: string;
  stages: Record<string, string>;
  agents: Record<string, string>;
}

export interface Settings {
  documents: { format: DocFormat; formats: DocFormat[]; list: DocInfo[] };
  models: ModelSettings; // what sdlc.config.yaml sets ("" = not set)
  profile: { name: string; default: string; choices: string[] };
  orchestrator: { model: string; builtin: string };
  agents: { agent: string; stage: string; model: string; source: string; builtin: string; profiles: Record<string, string> }[];
  stages: { name: string; title: string }[];
  choices: string[];
  max_model: string | null;
  development: { parallel_coders: number; max: number };
  prices: Record<string, { input: number; output: number }>;
}

export interface ConnectorField {
  key: string; label: string; kind: "text" | "url" | "secret" | "program"; hint: string; optional: boolean;
  set: boolean; source: "settings" | "env" | null; value: string; // a secret's value is never sent
}
export interface Connector { name: string; title: string; text: string; fields: ConnectorField[] }

export const connectorsApi = {
  all: () => req<Connector[]>("/api/connectors"),
  save: (name: string, values: Record<string, string>, clear: string[]) =>
    send<Connector[]>(`/api/connectors/${name}`, "PUT", { values, clear }),
  test: (name: string) => send<{ ok: boolean; detail: string }>(`/api/connectors/${name}/test`, "POST"),
  importEnv: () => send<{ imported: number; connectors: Connector[] }>("/api/connectors/import", "POST"),
};

export const settingsApi = {
  get: () => req<Settings>("/api/settings"),
  save: (body: { documents_format?: DocFormat; models?: ModelSettings }) => send<Settings>("/api/settings", "PUT", body),
};

export const codersApi = {
  setDefault: (n: number) => send<Settings>("/api/settings/parallel", "PUT", { parallel_coders: n }),
  setItem: (id: string, n: number | null) =>
    send<{ parallel_coders: number | null; effective: number }>(`/api/items/${id}/parallel`, "PUT", { parallel_coders: n }),
};

// ---- Repository the agents push to ----

export interface PrStatus {
  pr?: { number: number; url: string; merged?: boolean } | null;
  state?: "OPEN" | "MERGED" | "CLOSED"; draft?: boolean; mergeable?: string; merge_state?: string;
  conflicts?: boolean; can_merge?: boolean; error?: string;
}

export interface RepoInfo {
  root: string;
  git: boolean;
  branch: string | null;
  remotes: { name: string; url: string }[];
  remote: string;
  push_url: string | null;
  remote_missing: boolean;
  auto_push: boolean;
  auto_pr: boolean;
  auto_merge: boolean;
}

export const repoApi = {
  info: () => req<RepoInfo>("/api/repo"),
  select: (body: { remote?: string; url?: string; name?: string; auto_push?: boolean; auto_pr?: boolean; auto_merge?: boolean }) =>
    req<RepoInfo>("/api/repo", {
      method: "PUT",
      headers: { "Content-Type": "application/json", "X-SDLC-Human": humanToken() },
      body: JSON.stringify(body),
    }),
  prStatus: (id: string) => req<PrStatus>(`/api/items/${id}/pr-status`),
  openPr: (id: string) => sendJson<{ pr?: string; number?: number; created?: boolean }>(`/api/items/${id}/open-pr`, {}),
  merge: (id: string) => sendJson<PrStatus & { number: number }>(`/api/items/${id}/merge`, {}),
  push: (id: string) =>
    sendJson<{ branch: string; remote: string; head: string; git: BranchGit | null }>(`/api/items/${id}/push`, {}),
};

// ---- Sign-in ----

export interface AuthState { user: string | null; setup_needed: boolean }

export const sessionApi = {
  status: () => req<AuthState>("/api/auth/status"),
  login: (username: string, password: string, remember = false) =>
    sendJson<{ user: string }>("/api/auth/login", { username, password, remember }),
  setup: (username: string, password: string, remember = false) =>
    sendJson<{ user: string }>("/api/auth/setup", { username, password, remember }),
  logout: () => req<{ user: null }>("/api/auth/logout", { method: "POST" }),
};

export interface JiraStatus {
  imported: Record<string, string>;
  enabled: boolean; base_url: string | null; jql?: string; poll_minutes: number; auto_start: boolean;
  credentials: string | null; last?: { at: string; error: string | null; imported: string[] } | null;
}
export interface Story {
  key: string; title: string; kind: string; type: WorkTypeName; description: string; revision: string;
  status: string | null; priority: string | null; assignee: string | null; req: string | null;
}
export interface JiraSyncResult { matched: number; already_imported: number; imported: { key: string; req?: string }[]; failed: unknown[] }
export const jiraApi = {
  inbox: (reference: string) => req<{ stories: Story[]; existing?: string; limited?: boolean }>(
    `/api/jira/inbox?reference=${encodeURIComponent(reference)}`),
  importStory: ({ key, revision }: Story, run: boolean) =>
    req<{ req: string; existing?: boolean; run_error?: string }>("/api/jira/import", {
      method: "POST", headers: { "Content-Type": "application/json", "X-SDLC-Human": humanToken() },
      body: JSON.stringify({ key, revision, run }),
    }),
  status: () => req<JiraStatus>("/api/jira"),
  sync: () => req<JiraSyncResult>("/api/jira/sync", { method: "POST", headers: { "X-SDLC-Human": humanToken() } }),
};
