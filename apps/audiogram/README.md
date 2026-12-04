# Independent audiogram deployment

This azd project deploys only the new audiogram application. It references the existing ACR, Container Apps environment and Foundry account; it does not update the Policy Q&A app, agent, search or storage.

The preprovision gate checks this application's actual write set: Container App/resource-group/identity creation and scoped runtime role assignments. It does not require project/agent/model-management data roles, because those operations are absent. This check passed on 2026-10-19. The developer's direct inference is unauthorized; cloud inference uses the application's dedicated MI, not a new developer grant.

The app is deployed at <https://ca-audiogram-tdazfm6mdtj6g.wittyground-32e6017d.swedencentral.azurecontainerapps.io/> in environment `audiogram-dev-swc`, resource group `rg-audiogram-dev-swc`, Sweden Central. `azd up` completed successfully. For code-only updates from this folder:

```powershell
$env:AZURE_DEV_USER_AGENT = 'microsoft_foundry_skill'
azd deploy audiogram -e audiogram-dev-swc --no-prompt
```

For a fresh deployment only, after the gate passes:

```powershell
azd env new audiogram-dev-swc
azd env set AZURE_RESOURCE_GROUP rg-audiogram-dev-swc
azd env set AZURE_SUBSCRIPTION_ID e7ff8a97-0379-4120-a316-2e4b84a181a5
azd env set AZURE_LOCATION swedencentral
azd env set AZD_AGENT_SKIP_ACR false
azd up
```

`rg-audiogram-dev-swc` was created by the isolated deployment. Existing shared resources remain in `rg-policy-qa-dev-swc`; names are parameters in `infra\main.bicep`. Do not recreate the environment for ordinary updates.

The template creates a dedicated app identity and resource group, and scoped AcrPull/OpenAI User runtime assignments on existing resources. It uses one 1-vCPU/2-GiB Container App with 0-2 replicas. Application payload tracing is disabled deliberately; ACA platform logs contain only status and timing from the application. No images or point values are logged.

After `azd up`, check `AUDIOGRAM_URL`, `GET /api/health`, and recognize an anonymized known-reference scan. Compare every source marker, series identity and coordinate, exercise edits/exports, and confirm the Policy Q&A URL is unchanged. Do not claim deployment or model accuracy from offline tests.
