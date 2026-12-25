// Native authentication only. This template does not enable ingress, start any
// replica, install an application registration, or write a provider/client secret.
// The owning environment prepares its exact app registration and protected
// onboarding-entra-client secret, installs this policy, and verifies it BEFORE
// exposing the application port or enabling HostedAccess.
@allowed(['test', 'prod'])
param stage string

@minLength(36)
@maxLength(36)
param tenantId string

@minLength(36)
@maxLength(36)
param applicationClientId string

@minLength(36)
@maxLength(36)
param authorizedOperatorObjectId string

resource app 'Microsoft.App/containerApps@2025-07-01' existing = {
  name: 'intelliman-onboarding-${stage}'
}

resource access 'Microsoft.App/containerApps/authConfigs@2025-07-01' = {
  parent: app
  name: 'current'
  properties: {
    platform: {
      enabled: true
    }
    globalValidation: {
      unauthenticatedClientAction: 'RedirectToLoginPage'
      redirectToProvider: 'azureactivedirectory'
      excludedPaths: []
    }
    httpSettings: {
      requireHttps: true
    }
    identityProviders: {
      azureActiveDirectory: {
        enabled: true
        registration: {
          clientId: applicationClientId
          clientSecretSettingName: 'onboarding-entra-client'
          openIdIssuer: 'https://login.microsoftonline.com/${tenantId}/v2.0'
        }
        validation: {
          allowedAudiences: [
            applicationClientId
          ]
          defaultAuthorizationPolicy: {
            allowedPrincipals: {
              identities: [
                authorizedOperatorObjectId
              ]
            }
          }
        }
      }
    }
    login: {
      tokenStore: {
        enabled: false
      }
    }
  }
}
