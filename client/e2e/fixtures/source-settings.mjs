import mysqlLineageCapability from './mysql-lineage-capability.json' with { type: 'json' }

export async function continueSourceRegistration(page) {
  await page.getByRole('button', { name: 'Next', exact: true }).click()
  await page.locator('#source-connection-host').waitFor()
  const options = page.getByText('Connector options', { exact: true })
  if (await options.count()) await options.click()
}

export async function replaySourceSettings(route) {
  // Configured test Sources retain connection, schedule and lineage reads when their metadata is edited.
  const request = route.request()
  const path = new URL(request.url()).pathname
  if (path === '/api/source-systems/lineage-capabilities/mysql') {
    await route.fulfill({ json: mysqlLineageCapability })
    return true
  }
  const match = path.match(
    /^\/api\/source-systems\/(\d+)\/(connection(?:\/test)?|schedule|lineage-settings|overview)$/,
  )
  if (!match) return false
  const sourceId = Number(match[1])
  const kind = match[2]
  const timestamp = '2026-10-23T08:00:00Z'
  let body
  if (kind === 'connection/test') {
    body = { success: true, checked_at: timestamp, server_version: '8.4', latency_ms: 10 }
  } else if (kind === 'connection') {
    body = {
      id: sourceId,
      source_system_id: sourceId,
      connector_type: 'mysql',
      host: 'test.example',
      port: 3306,
      database_name: null,
      username: 'metadata_reader',
      credentials_configured: true,
      connection_options_json: {},
      ssl_mode: 'verify_identity',
      is_enabled: true,
      credential_version: 1,
      last_connection_test_at: null,
      last_connection_test_status: null,
      last_connection_test_message: null,
      created_at: timestamp,
      updated_at: timestamp,
    }
  } else if (kind === 'schedule') {
    body = {
      id: sourceId,
      source_system_id: sourceId,
      is_enabled: true,
      interval_minutes: 1440,
      cron_expression: null,
      timezone: 'UTC',
      next_run_at: null,
      last_enqueued_at: null,
      created_at: timestamp,
      updated_at: timestamp,
    }
  } else if (kind === 'overview') {
    // Sources in these settings fixtures have no completed scan history.
    body = {
      days: Number(new URL(request.url()).searchParams.get('days')),
      period_started_at: '2026-09-23T08:00:00Z',
      as_of: timestamp,
      scans_total: 0,
      scans_succeeded: 0,
      scans_partial: 0,
      assets_created: 0,
      chart_scans: [],
      recent_scans: [],
      latest_completed_scan: null,
      last_successful_scan: null,
    }
  } else {
    body = {
      import_lineage: false,
      provider: 'native',
      fixture: null,
      capability: mysqlLineageCapability,
    }
  }
  await route.fulfill({ json: body })
  return true
}

export async function confirmSourceConnection(page) {
  if (await page.getByRole('heading', { name: 'Review the basics', exact: true }).count())
    await page.getByRole('button', { name: 'Next', exact: true }).click()
  const form = page.locator('form').filter({ has: page.locator('#source-connection-host') })
  await form.getByRole('button', { name: 'Test connection', exact: true }).click()
  await form.getByText('Connection successful', { exact: true }).waitFor()
}
