#!/usr/bin/env pwsh
# Grants the hosted agent's instance identity least-privilege roles (idempotent).
$ErrorActionPreference = "Stop"
$rg = azd env get-value AZURE_RESOURCE_GROUP
# azd keeps the casing of Bicep output names (e.g. azurE_AI_SEARCH_SERVICE_NAME), so read values case-insensitively
$envValues = @{}
azd env get-values | ForEach-Object { if ($_ -match '^([^=]+)="?(.*?)"?$') { $envValues[$matches[1].ToUpper()] = $matches[2] } }
$search = $envValues["AZURE_AI_SEARCH_SERVICE_NAME"]
$proj = (azd env get-value FOUNDRY_PROJECT_ENDPOINT)
$acct = ([Uri]$proj).Host.Split('.')[0]
$agent = azd ai agent show policy-agent 2>&1 | Out-String
$pid_ = ($agent -split "`n" | Where-Object { $_ -match "^Instance Identity Principal ID" }) -replace ".*\s(\S+)\s*$", '$1'
if (-not $pid_) { Write-Warning "Agent instance identity not found; skipping RBAC"; exit 0 }
$searchId = az resource show -n $search -g $rg --resource-type Microsoft.Search/searchServices --query id -o tsv
if (-not $searchId) { throw "Search service $search not found in $rg" }
$acctId = az cognitiveservices account show -n $acct -g $rg --query id -o tsv
$grants = @(
  @("Search Index Data Reader", $searchId),
  @("Cognitive Services OpenAI User", $acctId),
  @("53ca6127-db72-4b80-b1b0-d745d6d5456d", $acctId)  # Azure AI User (skills download)
)
foreach ($g in $grants) {
  az role assignment create --assignee-object-id $pid_ --assignee-principal-type ServicePrincipal --role $g[0] --scope $g[1] -o none 2>$null
}
Write-Host "Agent identity RBAC ensured for $pid_"
