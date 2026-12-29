param amount int
param alertEmail string
param budgetStartDate string

var notification = {
  enabled: true
  operator: 'GreaterThanOrEqualTo'
  contactEmails: [alertEmail]
}

// Azure limits each budget to five notifications.
resource budgets 'Microsoft.Consumption/budgets@2024-08-01' = [for kind in ['Forecasted', 'Actual']: {
  name: 'lab-hosting-${toLower(kind)}'
  properties: {
    category: 'Cost'
    amount: amount
    timeGrain: 'Monthly'
    timePeriod: {
      startDate: '${budgetStartDate}T00:00:00Z'
    }
    notifications: {
      warn: union(notification, { thresholdType: kind, threshold: 70 })
      pause: union(notification, { thresholdType: kind, threshold: 80 })
      restrict: union(notification, { thresholdType: kind, threshold: 90 })
    }
  }
}]
