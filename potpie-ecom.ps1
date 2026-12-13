# Runs potpie for the ShopKube (ecom) pot with the Neo4j settings from the external settings file.
# Usage: powershell -ExecutionPolicy Bypass -File C:\Users\yoges\agentic-sdlc\potpie-ecom.ps1 <potpie args...>
#   e.g. ... potpie-ecom.ps1 status      ... potpie-ecom.ps1 ui      ... potpie-ecom.ps1 search "checkout"
$SettingsFile = 'C:\Users\yoges\.config\agentic-sdlc\ecom.env'
$env:PYTHONUTF8 = '1'
$env:Path = "C:\Users\yoges\.local\bin;$env:Path"
foreach ($line in Get-Content -LiteralPath $SettingsFile -Encoding UTF8) {
    $t = $line.Trim()
    if (-not $t -or $t.StartsWith('#') -or -not $t.Contains('=')) { continue }
    $k, $v = $t.Split('=', 2)
    if ($k.Trim() -like 'CONTEXT_ENGINE_*' -and $v.Trim()) { Set-Item -Path "env:$($k.Trim())" -Value $v.Trim() }
}
Set-Location 'C:\Users\yoges\code\ecom'
& potpie @args
exit $LASTEXITCODE
