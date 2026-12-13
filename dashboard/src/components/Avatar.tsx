import { useMemo } from "react";

// Enterprise-style agent badges: a line icon in the stage's dark colour on a light tint of it, in a circle. The icon
// says what the agent does (coder = code, reviewer = eye, security = lock…), the colour which stage it works in.
// People get their initials on neutral grey. Drawn locally as SVG, no network and no third-party artwork.
const STAGE_COLOR: Record<string, [string, string]> = { // [tint, ink]
  requirements: ["#E6F1FB", "#0C447C"], design: ["#EEEDFE", "#3C3489"], planning: ["#E1F5EE", "#085041"],
  development: ["#FBEAF0", "#72243E"], cicd: ["#F1EFE8", "#444441"], qa: ["#FAEEDA", "#633806"],
  release: ["#EAF3DE", "#27500A"], production: ["#F1EFE8", "#444441"], monitoring: ["#F1EFE8", "#444441"],
};
const NEUTRAL: [string, string] = ["#F1EFE8", "#444441"];

// 24×24 line icons (stroke only), in the style of common open icon sets
const ICON: Record<string, string> = {
  clipboard: "M9 5H7a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V7a2 2 0 0 0-2-2h-2M9 5a2 2 0 0 1 2-2h2a2 2 0 0 1 2 2v0a2 2 0 0 1-2 2h-2a2 2 0 0 1-2-2zM9 12h6M9 16h4",
  question: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM9.5 9.5a2.5 2.5 0 1 1 3.5 2.3c-.6.3-1 .9-1 1.6v.6M12 17.5v.01",
  gauge: "M5.6 18.4a9 9 0 1 1 12.8 0M12 13l3.5-3.5M12 14a1 1 0 1 0 0-2 1 1 0 0 0 0 2z",
  bug: "M9 9V7a3 3 0 0 1 6 0v2M8 9h8a1 1 0 0 1 1 1v4a5 5 0 0 1-10 0v-4a1 1 0 0 1 1-1zM3 13h4M17 13h4M12 20v-6M4 19l3.4-2M20 19l-3.4-2M4 7l3.8 2.2M20 7l-3.8 2.2",
  diff: "M6 3v12M18 9v12M6 15a3 3 0 1 0 0 6 3 3 0 0 0 0-6zM18 3a3 3 0 1 0 0 6 3 3 0 0 0 0-6zM6 6h6M15 18h3",
  vector: "M5 4h4v4H5zM15 16h4v4h-4zM15 4h4v4h-4zM9 6h6M17 8v8M7 8l8.5 8.5",
  database: "M4 6c0 1.7 3.6 3 8 3s8-1.3 8-3-3.6-3-8-3-8 1.3-8 3zM4 6v6c0 1.7 3.6 3 8 3s8-1.3 8-3V6M4 12v6c0 1.7 3.6 3 8 3s8-1.3 8-3v-6",
  layout: "M4 5a1 1 0 0 1 1-1h14a1 1 0 0 1 1 1v14a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1zM4 9h16M10 9v11",
  server: "M4 5a1 1 0 0 1 1-1h14a1 1 0 0 1 1 1v4a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1zM4 15a1 1 0 0 1 1-1h14a1 1 0 0 1 1 1v4a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1zM8 7v.01M8 17v.01",
  lock: "M6 11h12a1 1 0 0 1 1 1v7a1 1 0 0 1-1 1H6a1 1 0 0 1-1-1v-7a1 1 0 0 1 1-1zM8 11V7a4 4 0 0 1 8 0v4M12 15v2",
  file: "M14 3v4a1 1 0 0 0 1 1h4M17 21H7a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h7l5 5v11a2 2 0 0 1-2 2zM9 13h6M9 17h6",
  listcheck: "M3.5 5.5l1.5 1.5 2.5-2.5M3.5 11.5l1.5 1.5 2.5-2.5M3.5 17.5l1.5 1.5 2.5-2.5M11 6h9M11 12h9M11 18h9",
  flask: "M9 3h6M10 3v6L5 18a2 2 0 0 0 1.8 3h10.4a2 2 0 0 0 1.8-3l-5-9V3M7.5 14h9",
  calendar: "M5 5h14a1 1 0 0 1 1 1v13a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1zM16 3v4M8 3v4M4 11h16M9 15l2 2 4-4",
  code: "M7 8l-4 4 4 4M17 8l4 4-4 4M14 4l-4 16",
  eye: "M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12zM12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6z",
  pullrequest: "M6 6a2 2 0 1 0 0-4 2 2 0 0 0 0 4zM6 22a2 2 0 1 0 0-4 2 2 0 0 0 0 4zM18 22a2 2 0 1 0 0-4 2 2 0 0 0 0 4zM6 6v12M11 6h5a2 2 0 0 1 2 2v10M14 3l-3 3 3 3",
  message: "M8 9h8M8 13h6M18 4a3 3 0 0 1 3 3v8a3 3 0 0 1-3 3h-5l-5 3v-3H6a3 3 0 0 1-3-3V7a3 3 0 0 1 3-3z",
  plug: "M7 12l5 5-1.5 1.5a3.5 3.5 0 0 1-5-5zM17 12l-5-5 1.5-1.5a3.5 3.5 0 0 1 5 5zM3 21l2.5-2.5M18.5 5.5L21 3M10 11l-2 2M13 14l-2 2",
  shield: "M12 3a12 12 0 0 0 8.5 3A12 12 0 0 1 12 21 12 12 0 0 1 3.5 6 12 12 0 0 0 12 3zM9 12l2 2 4-4",
  search: "M10 17a7 7 0 1 0 0-14 7 7 0 0 0 0 14zM21 21l-6-6",
  rollback: "M9 14l-4-4 4-4M5 10h11a4 4 0 0 1 0 8h-1",
  flag: "M5 21V4M5 4h11l-2 4 2 4H5",
  hierarchy: "M12 7a2 2 0 1 0 0-4 2 2 0 0 0 0 4zM5 21a2 2 0 1 0 0-4 2 2 0 0 0 0 4zM19 21a2 2 0 1 0 0-4 2 2 0 0 0 0 4zM12 7v5M5 17l1.5-5h11l1.5 5",
  pulse: "M3 12h4l3 8 4-16 3 8h4",
  merge: "M7 18a2 2 0 1 0 0 4 2 2 0 0 0 0-4zM7 2a2 2 0 1 0 0 4 2 2 0 0 0 0-4zM17 12a2 2 0 1 0 0 4 2 2 0 0 0 0-4zM7 6v12M7 8a7 7 0 0 0 8 6",
};

// which icon an agent gets, from words in its name (first match wins); otherwise its stage's icon
const BY_ROLE: [RegExp, string][] = [
  [/orchestrator/, "hierarchy"], [/ambiguity/, "question"], [/nfr|performance/, "gauge"], [/bug/, "bug"],
  [/change-impact/, "diff"], [/architect/, "vector"], [/data-api/, "database"], [/ux|ui-tester/, "layout"],
  [/ops/, "server"], [/security/, "lock"], [/detail|doc-writer|notes/, "file"], [/task-planner|readiness/, "listcheck"],
  [/test-planner|test-writer/, "flask"], [/release-planner/, "calendar"], [/coder/, "code"],
  [/code-reviewer/, "eye"], [/pr-reviewer/, "pullrequest"], [/pr-responder/, "message"],
  [/integration/, "plug"], [/exploratory/, "search"], [/rollback/, "rollback"], [/deploy/, "flag"],
  [/analyst/, "clipboard"], [/triager/, "listcheck"], [/tester/, "shield"],
];
const BY_STAGE: Record<string, string> = {
  requirements: "clipboard", design: "vector", planning: "listcheck", development: "code", cicd: "merge",
  qa: "shield", release: "flag", production: "flag", monitoring: "pulse",
};

const initials = (name: string) => {
  const parts = name.replace(/@.*/, "").split(/[\s._-]+/).filter(Boolean);
  return ((parts[0]?.[0] ?? "?") + (parts[1]?.[0] ?? parts[0]?.[1] ?? "")).toUpperCase();
};

function tile(seed: string, stage: string, person: boolean): string {
  const [bg, ink] = person ? NEUTRAL : STAGE_COLOR[stage] ?? NEUTRAL;
  const inner = person
    ? `<text x="24" y="30" text-anchor="middle" font-family="Segoe UI, Arial, sans-serif" font-size="17" font-weight="600" fill="${ink}">${initials(seed).replace(/[<&>"]/g, "")}</text>`
    : `<g transform="translate(11 11) scale(1.0833)" fill="none" stroke="${ink}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="${
        ICON[BY_ROLE.find(([re]) => re.test(seed))?.[1] ?? BY_STAGE[stage] ?? "hierarchy"]}"/></g>`;
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 48 48"><circle cx="24" cy="24" r="24" fill="${bg}"/>${inner}</svg>`;
  return `data:image/svg+xml;utf8,${encodeURIComponent(svg)}`;
}

export function Avatar({ seed, stage, size = 40, person = false, working = false, title }: {
  seed: string; stage: string; size?: number; person?: boolean; working?: boolean; title?: string;
}) {
  const uri = useMemo(() => tile(seed, stage, person), [seed, stage, person]);
  return (
    <span className={`avatar ${working ? "working" : ""}`} style={{ width: size, height: size }} title={title}>
      <img src={uri} width={size} height={size} alt="" />
    </span>
  );
}

const PREFIX_STAGE: Record<string, string> = {
  req: "requirements", design: "design", plan: "planning", dev: "development", qa: "qa", rel: "release",
};

/** The stage an agent belongs to, from its name: "qa-uat-tester" → "qa". */
export const stageOfAgent = (name: string) =>
  PREFIX_STAGE[name.replace(/^(agentic-sdlc|sdlc-pilot):/, "").split("-")[0]] ?? "cicd";

/** A sub-agent's badge: the same badge everywhere the agent appears. */
export function AgentAvatar({ name, size = 28, working = false }: { name: string; size?: number; working?: boolean }) {
  const short = name.replace(/^(agentic-sdlc|sdlc-pilot):/, "");
  return <Avatar seed={short} stage={stageOfAgent(short)} size={size} working={working} title={short} />;
}
