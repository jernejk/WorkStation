<#
.SYNOPSIS
  Deploys the WorkStation proxy (Logic App + API connections) and prints what's left to do.

.DESCRIPTION
  1. Creates the resource group if needed and deploys infra/logicapp/azuredeploy.json.
  2. Lists the API connections, with a portal link for each, so you can sign them in (Authorize).
  3. Prints the HTTP trigger URL to put in .env as SAW_PROXY_URL (only once the connections are signed in,
     unless -Force).

  Needs the Azure CLI (az), signed in to the Azure subscription that will host the proxy. That subscription can
  be in any tenant: each connection is signed in separately, as the Microsoft 365 user whose data is read.

  Use a NEW resource group. Re-deploying over existing connections can reset their sign-in.

.EXAMPLE
  .\scripts\deploy-proxy.ps1 -Subscription <id> -ResourceGroup WorkStation -Location australiaeast
  # sign in each connection in the portal, then:
  .\scripts\deploy-proxy.ps1 -Subscription <id> -ResourceGroup WorkStation -UrlOnly
#>
param(
  [Parameter(Mandatory)] [string] $Subscription,
  [Parameter(Mandatory)] [string] $ResourceGroup,
  [string] $Location = "australiaeast",
  [string] $WorkflowName = "WorkStation-proxy",
  [switch] $UrlOnly,
  [switch] $Force
)
$ErrorActionPreference = "Stop"
$template = Join-Path $PSScriptRoot "..\infra\logicapp\azuredeploy.json"

az account set --subscription $Subscription | Out-Null

if (-not $UrlOnly) {
  if ((az group exists --name $ResourceGroup) -ne "true") {
    Write-Host "Creating resource group $ResourceGroup in $Location"
    az group create --name $ResourceGroup --location $Location --output none
  }
  Write-Host "Deploying the proxy (Logic App + API connections)..."
  az deployment group create --resource-group $ResourceGroup --name "workstation-proxy" `
    --template-file $template --parameters workflowName=$WorkflowName location=$Location --output none
}

$rg = "/subscriptions/$Subscription/resourceGroups/$ResourceGroup"
$names = (Get-Content $template -Raw | ConvertFrom-Json).resources |
  Where-Object type -eq "Microsoft.Web/connections" | ForEach-Object name
$pending = @()
Write-Host "`nAPI connections:"
foreach ($n in $names) {
  $status = az resource show --ids "$rg/providers/Microsoft.Web/connections/$n" --query "properties.overallStatus" -o tsv 2>$null
  $mark = if ($status -eq "Connected") { "OK " } else { $pending += $n; "-> " }
  Write-Host ("  {0}{1,-24} {2}" -f $mark, $n, $status)
}
if ($pending) {
  Write-Host "`nSign in each connection marked ->: open it, choose 'Edit API connection', 'Authorize', sign in as"
  Write-Host "the Microsoft 365 user whose data WorkStation should read, then 'Save'."
  foreach ($n in $pending) {
    Write-Host "  https://portal.azure.com/#resource$rg/providers/Microsoft.Web/connections/$n/edit"
  }
  if (-not $Force) {
    Write-Host "`nThen run again with -UrlOnly to get the proxy URL."
    return
  }
}

$url = az rest --method post `
  --uri "https://management.azure.com$rg/providers/Microsoft.Logic/workflows/$WorkflowName/triggers/When_an_HTTP_request_is_received/listCallbackUrl?api-version=2019-05-01" `
  --query value -o tsv
Write-Host "`nPut this in .env (it's a secret: anyone with it can read your mailbox through the proxy):"
Write-Host "SAW_PROXY_URL=$url"
