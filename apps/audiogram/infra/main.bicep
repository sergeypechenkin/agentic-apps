targetScope = 'subscription'

@minLength(1)
param environmentName string
param location string = 'swedencentral'
param resourceGroupName string = 'rg-${environmentName}'
param sharedResourceGroupName string = 'rg-policy-qa-dev-swc'
param containerAppsEnvironmentName string = 'cae-s3ojd3qjda6b2'
param containerRegistryName string = 'crfq5u2qvfbjlc6'
param foundryAccountName string = 'cog-fq5u2qvfbjlc6'

resource group 'Microsoft.Resources/resourceGroups@2021-04-01' = {
  name: resourceGroupName
  location: location
  tags: { 'azd-env-name': environmentName }
}

module app 'app.bicep' = {
  name: 'audiogram'
  scope: group
  params: {
    environmentName: environmentName
    location: location
    sharedResourceGroupName: sharedResourceGroupName
    containerAppsEnvironmentName: containerAppsEnvironmentName
    containerRegistryName: containerRegistryName
    foundryAccountName: foundryAccountName
  }
}

output AZURE_RESOURCE_GROUP string = group.name
output AZURE_CONTAINER_REGISTRY_ENDPOINT string = app.outputs.registryEndpoint
output AZURE_CONTAINER_REGISTRY_RESOURCE_ID string = app.outputs.registryId
output AZURE_CONTAINER_APPS_ENVIRONMENT_ID string = app.outputs.environmentId
output SERVICE_AUDIOGRAM_NAME string = app.outputs.appName
output AUDIOGRAM_URL string = app.outputs.url
