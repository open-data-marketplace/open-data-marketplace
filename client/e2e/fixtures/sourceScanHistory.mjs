import { overview } from './sourceOverview.mjs'
import profiles from '../../src/testFixtures/allConnectorProfiles.json' with { type: 'json' }

// Read-only UI fixtures exercise history and action contracts without submitting provider work.
export async function sourceScanHistoryFixture(page) {
  const run = (id, values = {}) => ({
    id,
    source_system_id: 42,
    trigger_type: 'manual',
    status: 'succeeded',
    scope_json: null,
    created_at: `2026-11-14T20:${String(44 - (17 - id) * 2).padStart(2, '0')}:00Z`,
    started_at: '2026-11-14T20:44:00Z',
    completed_at: '2026-11-14T20:48:53Z',
    updated_at: '2026-11-14T20:48:53Z',
    heartbeat_at: null,
    assets_discovered: 95414,
    assets_created: 0,
    assets_updated: 0,
    assets_unchanged: 95414,
    assets_marked_missing: 0,
    attributes_updated: 0,
    relationships_created: 0,
    databases_discovered: 0,
    schemas_discovered: 2000,
    tables_discovered: 8371,
    views_discovered: 153,
    columns_discovered: 85043,
    error_code: null,
    error_message: null,
    lineage_snapshot: { import_lineage: false },
    lineage_result: {
      status: 'disabled',
      label: 'Disabled',
      complete: false,
      observations_fetched: 0,
      relationships_created: 0,
      relationships_refreshed: 0,
      observations_deduplicated: 0,
      unresolved_endpoints: 0,
      excluded_endpoints: 0,
      external_endpoints: 0,
      unsupported_capability: 0,
      errors: 0,
      diagnostics: [],
    },
    ...values,
  })
  const rows = Array.from({ length: 17 }, (_, i) => run(17 - i))
  rows[1] = run(16, {
    lineage_snapshot: { import_lineage: true },
    lineage_result: {
      status: 'partial',
      label: 'Partial provider evidence',
      complete: false,
      observations_fetched: 20,
      relationships_created: 4,
      relationships_refreshed: 5,
      observations_deduplicated: 3,
      unresolved_endpoints: 6,
      excluded_endpoints: 7,
      external_endpoints: 8,
      unsupported_capability: 9,
      errors: 2,
      diagnostics: ['permission_denied'],
      scope_limited: true,
    },
  })
  rows[3] = run(14, { assets_created: 3338 })
  rows[4] = run(13, { assets_created: 9311 })
  rows[8] = run(9, {
    status: 'failed',
    error_code: 'provider_unavailable',
    error_message: 'The metadata provider could not be reached.',
  })
  rows[9] = run(8, { status: 'cancelled' })
  rows[10] = run(7, { status: 'partially_succeeded' })
  rows[11] = run(6, { trigger_type: 'scheduled' })
  rows[12] = run(5, { trigger_type: 'api' })
  const source = {
    id: 42,
    code: 'history_fixture',
    name: 'Unity Catalog robustness 20261113',
    source_type: 'unity_catalog',
    environment: 'Development',
    description: 'Source scan execution history',
    is_active: true,
    application_owner_id: null,
    application_domain_id: null,
    data_domain_id: null,
    external_url: null,
    asset_count: 104754,
    asset_counts: { catalog: 153, schema: 1847, table: 8904, view: 153, column: 93697 },
    relationship_count: 104601,
    connection_configured: true,
    credentials_configured: true,
    connection_health: 'succeeded',
    last_connection_test_at: null,
    last_successful_sync_at: '2026-11-14T20:48:53Z',
    next_scheduled_sync_at: null,
    sync_status: 'succeeded',
    latest_sync_run: rows[0],
    created_at: '2026-11-13T10:00:00Z',
    updated_at: '2026-11-14T20:48:53Z',
    connector_configuration: profiles.find((p) => p.code === 'unity_catalog'),
  }
  const state = { rows, source, calls: [], submitted: 0, tested: 0, failHistory: false }
  await page.route('**/api/**', async (route) => {
    const request = route.request(),
      url = new URL(request.url()),
      path = url.pathname
    state.calls.push({ path, query: url.search, method: request.method() })
    const json = (body) => route.fulfill({ json: body })
    if (path === '/api/config/public')
      return json({
        access_mode: 'private',
        authentication_enabled: true,
        registration_enabled: true,
      })
    if (path === '/api/auth/session')
      return json({
        id: 1,
        username: 'history.fixture',
        role: 'admin',
        firstname: 'UI',
        lastname: 'Administrator',
        roles_and_responsibilities: [],
      })
    if (path.includes('/authorization/capabilities'))
      return json({
        read: true,
        edit: true,
        create: true,
        manage: true,
        scan: true,
        edit_description: true,
      })
    if (path === '/api/source-systems/42/relationship-count')
      return json({ count: 104601, status: 'available' })
    if (path === '/api/source-systems/42/scan-history') return json({ items: [], total: 0 })
    if (path === '/api/source-systems/42/overview') return json(overview)
    if (path === '/api/source-systems/42') return json(source)
    if (path.endsWith('/connection/test')) {
      state.tested++
      return json({ success: true, message: 'Connection succeeded', server_version: '0.7.0' })
    }
    if (path.endsWith('/sync') && request.method() === 'POST') {
      state.submitted++
      return route.fulfill({
        status: 202,
        json: run(99, { status: 'queued', started_at: null, completed_at: null }),
      })
    }
    if (path.endsWith('/progress'))
      return json({
        run_id: 99,
        source_system_id: 42,
        status: 'queued',
        activities: [],
        assets_discovered: 0,
        assets_created: 0,
        assets_updated: 0,
        assets_unchanged: 0,
      })
    if (path.endsWith('/events'))
      return route.fulfill({ status: 200, contentType: 'text/event-stream', body: '' })
    if (path.endsWith('/sync-runs')) {
      if (state.historyGate) await state.historyGate
      if (state.failHistory) return route.fulfill({ status: 503, json: { detail: 'Unavailable' } })
      const filtered = url.searchParams.get('status')
        ? state.rows.filter((r) => r.status === url.searchParams.get('status'))
        : state.rows
      const offset = Number(url.searchParams.get('offset') || 0),
        limit = Number(url.searchParams.get('limit') || 25)
      return json({ items: filtered.slice(offset, offset + limit), total: filtered.length })
    }
    if (path.endsWith('/connection'))
      return json({
        id: 1,
        source_system_id: 42,
        connector_type: 'unity_catalog',
        host: 'localhost',
        port: 8081,
        username: null,
        database_name: null,
        credentials_configured: true,
        is_enabled: true,
        credential_version: 1,
        connection_options_json: { authentication_mode: 'none' },
        created_at: source.created_at,
        updated_at: source.updated_at,
      })
    if (path.endsWith('/schedule'))
      return json({
        id: 1,
        source_system_id: 42,
        is_enabled: false,
        interval_minutes: 60,
        timezone: 'UTC',
      })
    if (path.endsWith('/lineage-settings'))
      return json({ import_lineage: false, provider: 'native', capability: { supported: true } })
    if (path.endsWith('/containers')) return json([])
    if (path.endsWith('/relationships')) return json({ items: [], total: 0 })
    if (path.endsWith('/assets')) return json({ items: [], total: 0 })
    if (path.endsWith('/scan-policies')) return json([])
    return json([])
  })
  return state
}
