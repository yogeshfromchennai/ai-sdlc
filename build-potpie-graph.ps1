# Builds (or refreshes) the Potpie baseline graph for the ShopKube (ecom) repo.
# A headless Claude Code run reads the repo with the potpie-repo-baseline skill and writes verified facts to the graph.
# It may only read files and run potpie; it cannot edit the repo. Re-run after big merges to refresh the graph.
# -Resume: fill the gaps of an earlier build instead of a full baseline.
param([string]$Model = 'sonnet', [switch]$Resume, [string]$Approver = 'yogeshfromchennai')
$SettingsFile = 'C:\Users\yoges\.config\agentic-sdlc\ecom.env'
$Repo = 'C:\Users\yoges\code\ecom'
$Work = 'C:\Users\yoges\.potpie\work\ecom'
$env:PYTHONUTF8 = '1'
$env:Path = "C:\Users\yoges\.local\bin;$env:Path"
foreach ($line in Get-Content -LiteralPath $SettingsFile -Encoding UTF8) {
    $t = $line.Trim()
    if (-not $t -or $t.StartsWith('#') -or -not $t.Contains('=')) { continue }
    $k, $v = $t.Split('=', 2)
    if ($k.Trim() -like 'CONTEXT_ENGINE_*' -and $v.Trim()) { Set-Item -Path "env:$($k.Trim())" -Value $v.Trim() }
}
New-Item -ItemType Directory -Force -Path $Work | Out-Null
Set-Location $Repo

$prompt = @"
Use the potpie-repo-baseline skill in Deep Baseline Mode to establish the baseline memory of this repository (ShopKube: Spring Boot microservices product/cart/order, Redis, Angular frontend, nginx gateway, Kubernetes manifests in k8s/, GitHub Actions CI) in the Potpie pot 'ecom'.
Rules:
- Read files with Read, Grep and Glob; run only potpie commands, one per call.
- Write mutation JSON files only under $Work (never inside the repo).
- Ignore node_modules, target, dist, .angular, .sdlc and .claude folders.
- Never record secrets, passwords, tokens or personal data.
- Cover: services and their REST endpoints, which service calls which, datastores, the gateway routes, Kubernetes deployments and services, CI/CD workflow, build and test commands, and explicit conventions.
- Commit every batch with potpie graph commit --verify.
Finish with: number of entities and claims written, the main services and their dependencies, and anything you could not record.
"@

if ($Resume) {
    $prompt = @"
The Potpie pot 'ecom' already holds a baseline of this repository (ShopKube). Resume it: add what is missing, using the potpie-graph and potpie-repo-baseline skills. Start with potpie status and potpie graph quality summary --json, and read what exists (graph read / search-entities) before writing, so nothing is duplicated.
Fill these gaps:
1. Maven: read the root pom.xml and each service pom.xml; record build dependencies that matter (Spring Boot version, Java 21, spring-data-redis, test libraries) as Dependency entities linked to the services that use them.
2. Specs: read specs/REQ-001.md to specs/REQ-008.md (Jira KAN-10 to KAN-17) and record each planned feature (login/JWT auth, secured cart and order APIs, Angular login UI, auth deploy, product database, admin APIs, admin dashboard, product DB deploy) as planned features linked to the services they change. Mark them planned, not built.
3. The links rejected earlier as claim_lifecycle_conflict (frontend DEPENDS_ON product-service and order-service; order-service DEFINED_IN the repo): find the existing claim they clash with; record them only if they are really missing.
4. Resolve or explain the open graph quality finding.
Rules:
- Read files with Read, Grep and Glob; run only potpie commands, one per call.
- Write mutation JSON files only under $Work (never inside the repo).
- Ignore node_modules, target, dist, .angular and .claude folders.
- Never record secrets, passwords, tokens or personal data.
- Commit every batch with potpie graph commit --verify; when a plan needs an approver, use --approved-by $Approver.
Finish with: what you added per gap, final entity and claim counts, and anything you could not record.
"@
}

& 'C:\Users\yoges\.local\bin\claude.exe' -p $prompt --model $Model --permission-mode acceptEdits `
    --allowedTools Read Grep Glob Write 'Bash(potpie:*)' 'PowerShell(potpie:*)' `
    --add-dir $Work
Write-Host ''
& potpie status
