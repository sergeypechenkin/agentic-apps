targetScope = 'resourceGroup'

param environmentName string
param location string
param sharedResourceGroupName string
param containerAppsEnvironmentName string
param containerRegistryName string
param foundryAccountName string

resource environment 'Microsoft.App/managedEnvironments@2024-03-01' existing = {
  name: containerAppsEnvironmentName
  scope: resourceGroup(sharedResourceGroupName)
}
resource registry 'Microsoft.ContainerRegistry/registries@2023-07-01' existing = {
  name: containerRegistryName
  scope: resourceGroup(sharedResourceGroupName)
}
resource foundry 'Microsoft.CognitiveServices/accounts@2025-06-01' existing = {
  name: foundryAccountName
  scope: resourceGroup(sharedResourceGroupName)
}
resource identity 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: 'id-audiogram-${uniqueString(resourceGroup().id)}'
  location: location
}

module permissions 'permissions.bicep' = {
  name: 'audiogram-permissions'
  scope: resourceGroup(sharedResourceGroupName)
  params: {
    principalId: identity.properties.principalId
    registryName: containerRegistryName
    foundryAccountName: foundryAccountName
  }
}

resource app 'Microsoft.App/containerApps@2024-03-01' = {
  name: 'ca-audiogram-${uniqueString(resourceGroup().id)}'
  location: location
  tags: { 'azd-env-name': environmentName, 'azd-service-name': 'audiogram' }
  identity: {
    type: 'UserAssigned'
    userAssignedIdentities: { '${identity.id}': {} }
  }
  properties: {
    managedEnvironmentId: environment.id
    configuration: {
      activeRevisionsMode: 'Single'
      ingress: {
        external: true
        targetPort: 8080
        allowInsecure: false
        transport: 'http'
      }
      registries: [{ server: registry.properties.loginServer, identity: identity.id }]
    }
    template: {
      containers: [{
        name: 'audiogram'
        // azd deploy replaces this bootstrap image; never reuse the Policy Q&A revision.
        image: 'mcr.microsoft.com/azuredocs/containerapps-helloworld:latest'
        resources: { cpu: json('1'), memory: '2Gi' }
        env: [
          { name: 'AZURE_CLIENT_ID', value: identity.properties.clientId }
          { name: 'AZURE_OPENAI_ENDPOINT', value: 'https://${foundry.name}.openai.azure.com' }
          { name: 'AZURE_AI_MODEL_DEPLOYMENT_NAME', value: 'gpt-5.4-mini' }
          { name: 'OTEL_SDK_DISABLED', value: 'true' }
        ]
      }]
      scale: {
        minReplicas: 0
        maxReplicas: 2
        rules: [{ name: 'http', http: { metadata: { concurrentRequests: '2' } } }]
      }
    }
  }
  dependsOn: [permissions]
}

output registryEndpoint string = registry.properties.loginServer
output registryId string = registry.id
output environmentId string = environment.id
output appName string = app.name
output url string = 'https://${app.properties.configuration.ingress.fqdn}'
