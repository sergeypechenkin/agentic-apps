#!/usr/bin/env pwsh
# azd postprovision: ingest corpus, build Foundry IQ KB, register skill, connection and toolbox.
$ErrorActionPreference = "Stop"

function Invoke-Checked {
    param([scriptblock] $Script, [string] $What)
    & $Script
    if ($LASTEXITCODE -ne 0) { throw "$What failed (exit $LASTEXITCODE)." }
}

$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

if (-not $env:AZURE_AI_MODEL_DEPLOYMENT_NAME) { $env:AZURE_AI_MODEL_DEPLOYMENT_NAME = "gpt-5.4-mini"; azd env set AZURE_AI_MODEL_DEPLOYMENT_NAME gpt-5.4-mini }

$venv = Join-Path $root "src/ingestion/.venv"
if (-not (Test-Path $venv)) { Invoke-Checked { python -m venv $venv } "venv" }
$py = Join-Path $venv "Scripts/python.exe"
if (-not (Test-Path $py)) { $py = Join-Path $venv "bin/python" }
Invoke-Checked { & $py -m pip install -q -r src/ingestion/requirements.txt } "pip install"

# Role assignments can take a few minutes to propagate; retry ingestion.
$ok = $false
for ($i = 1; $i -le 6 -and -not $ok; $i++) {
    & $py src/ingestion/provision_kb.py
    if ($LASTEXITCODE -eq 0) { $ok = $true } else { Write-Host "Ingestion attempt $i failed; waiting for RBAC propagation..."; Start-Sleep -Seconds 45 }
}
if (-not $ok) { throw "Ingestion failed after retries." }

$kb = (azd env get-value KB_MCP_ENDPOINT)
Invoke-Checked { azd ai skill create policy-qa --file ./skills/policy-qa/SKILL.md --force --no-prompt } "skill create"
Invoke-Checked {
    azd ai connection create policy-kb-mcp --kind remote-tool --force `
        --target $kb --auth-type agentic-identity `
        --audience https://search.azure.com --metadata "ApiType=Azure"
} "connection create"

$prev = $ErrorActionPreference; $ErrorActionPreference = "Continue"
azd ai toolbox show policy-kb *> $null
$exists = ($LASTEXITCODE -eq 0)
$ErrorActionPreference = $prev
if (-not $exists) {
    $resolved = (Get-Content ./src/tools.yaml -Raw).Replace('${KB_MCP_ENDPOINT}', $kb)
    $tmp = Join-Path ([System.IO.Path]::GetTempPath()) "toolbox-$([guid]::NewGuid()).yaml"
    Set-Content -Path $tmp -Value $resolved -NoNewline
    try { Invoke-Checked { azd ai toolbox create policy-kb --from-file $tmp } "toolbox create" }
    finally { Remove-Item $tmp -ErrorAction SilentlyContinue }
}
$proj = (azd env get-value FOUNDRY_PROJECT_ENDPOINT).TrimEnd('/')
Invoke-Checked { azd env set TOOLBOX_ENDPOINT "$proj/toolboxes/policy-kb/mcp?api-version=v1" } "env set"
Write-Host "Postprovision complete."
