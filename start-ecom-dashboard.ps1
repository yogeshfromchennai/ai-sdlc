# Starts the Agentic SDLC dashboard for the ShopKube (ecom) repo.
# Every start reads the external settings file below (Jira, GitHub, Potpie/Neo4j), so edit that file to change them.
param(
    [string]$SettingsFile = 'C:\Users\yoges\.config\agentic-sdlc\ecom.env',
    [string]$Repo         = 'C:\Users\yoges\code\ecom'
)

# Tool paths, set explicitly so this works even from shells opened before the installs.
$env:PYTHONUTF8 = '1'
$env:JAVA_HOME  = 'C:\Program Files\Microsoft\jdk-21.0.13.103-hotspot'
$env:Path = "C:\Users\yoges\.local\bin;$env:JAVA_HOME\bin;C:\Program Files\nodejs;C:\Program Files\GitHub CLI;C:\Program Files\Git\cmd;$env:Path"
$env:SDLC_CLAUDE_BIN = 'C:\Users\yoges\.local\bin\claude.exe'

# --- Load the external settings file ---
if (-not (Test-Path $SettingsFile)) {
    Write-Host "Settings file not found: $SettingsFile" -ForegroundColor Red
    Write-Host "Create it with JIRA_EMAIL, JIRA_API_TOKEN (and optionally GH_TOKEN), then start again." -ForegroundColor Red
    exit 1
}
$allowed = 'JIRA_BASE_URL', 'JIRA_EMAIL', 'JIRA_API_TOKEN', 'JIRA_PAT', 'GH_TOKEN',
           'CONTEXT_ENGINE_BACKEND', 'CONTEXT_ENGINE_NEO4J_URI', 'CONTEXT_ENGINE_NEO4J_USERNAME', 'CONTEXT_ENGINE_NEO4J_PASSWORD'
$loaded = @()
foreach ($line in Get-Content $SettingsFile -Encoding UTF8) {
    $t = $line.Trim()
    if (-not $t -or $t.StartsWith('#')) { continue }
    $key, $value = $t -split '=', 2
    $key = $key.Trim(); $value = "$value".Trim().Trim('"').Trim("'")
    if ($allowed -notcontains $key) { Write-Host "Ignoring unknown setting: $key" -ForegroundColor Yellow; continue }
    if ($value) { Set-Item -Path "env:$key" -Value $value; $loaded += $key }
    else { Remove-Item -Path "env:$key" -ErrorAction SilentlyContinue }
}
# The Jira intake re-reads this same file on every sync, so token changes apply without a restart.
$env:JIRA_ENV_FILE = $SettingsFile

# Report what is configured (names only, never values).
Write-Host "Settings: $SettingsFile" -ForegroundColor Cyan
$jiraOk = ($loaded -contains 'JIRA_PAT') -or (($loaded -contains 'JIRA_EMAIL') -and ($loaded -contains 'JIRA_API_TOKEN'))
Write-Host ("  Jira:   " + $(if ($jiraOk) { 'credentials set' } else { 'MISSING JIRA_EMAIL / JIRA_API_TOKEN - stories will not be imported' })) -ForegroundColor $(if ($jiraOk) { 'Green' } else { 'Yellow' })
if ($loaded -contains 'GH_TOKEN') { $gh = 'GH_TOKEN set' }
else {
    & gh auth status *> $null
    $gh = if ($LASTEXITCODE -eq 0) { 'signed in with gh auth login' } else { 'NOT signed in - set GH_TOKEN or run gh auth login; pull requests will fail' }
}
Write-Host "  GitHub: $gh" -ForegroundColor $(if ($gh -like 'NOT*') { 'Yellow' } else { 'Green' })

# --- Potpie code graph: Neo4j container + daemon started with the settings above ---
if ($loaded -contains 'CONTEXT_ENGINE_NEO4J_PASSWORD') {
    $env:Path = "C:\Program Files\Docker\Docker\resources\bin;$env:Path"
    & docker start potpie-neo4j *> $null
    $neo = if ($LASTEXITCODE -eq 0) { 'Neo4j container running' } else { 'Neo4j container NOT running (is Docker Desktop up? run setup-potpie.ps1)' }
    Set-Location $Repo
    & potpie daemon restart *> $null
    $pp = if ($LASTEXITCODE -eq 0) { "daemon up, backend $env:CONTEXT_ENGINE_BACKEND" } else { 'daemon failed to start - run: potpie doctor' }
    Write-Host "  Potpie: $pp; $neo" -ForegroundColor $(if ($neo -like '*NOT*' -or $pp -like '*failed*') { 'Yellow' } else { 'Green' })
} else {
    Write-Host '  Potpie: no Neo4j settings - run setup-potpie.ps1' -ForegroundColor Yellow
}

Set-Location $Repo
sdlc dashboard
