param alertEmail string
param serverId string

resource operators 'Microsoft.Insights/actionGroups@2023-01-01' = {
  name: 'lab-operators'
  location: 'global'
  properties: {
    groupShortName: 'LabOps'
    enabled: true
    emailReceivers: [
      {
        name: 'operator'
        emailAddress: alertEmail
        useCommonAlertSchema: true
      }
    ]
  }
}

resource storageWarning 'Microsoft.Insights/metricAlerts@2018-03-01' = {
  name: 'lab-postgres-storage'
  location: 'global'
  properties: {
    description: 'PostgreSQL storage at 80%. Pause intake and review capacity; autogrow is off.'
    enabled: true
    severity: 2
    scopes: [serverId]
    evaluationFrequency: 'PT5M'
    windowSize: 'PT15M'
    criteria: {
      'odata.type': 'Microsoft.Azure.Monitor.SingleResourceMultipleMetricCriteria'
      allOf: [
        {
          criterionType: 'StaticThresholdCriterion'
          name: 'disk'
          metricName: 'storage_percent'
          metricNamespace: 'Microsoft.DBforPostgreSQL/flexibleServers'
          timeAggregation: 'Maximum'
          operator: 'GreaterThanOrEqual'
          threshold: 80
        }
      ]
    }
    actions: [{ actionGroupId: operators.id }]
  }
}
