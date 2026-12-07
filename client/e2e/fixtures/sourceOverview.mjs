import { uxCatalogue } from './ux-regression.mjs'
import profiles from '../../src/testFixtures/connectorProfiles.json' with { type: 'json' }

// Match the approved concept's illustrative facts without changing a live Source system.
export const source = {
  id: 1,
  code: 'marketplace_database',
  name: 'Marketplace Database',
  source_type: 'mysql',
  connector_configuration: profiles[0],
  environment: 'Development',
  description: 'Technical metadata for the Marketplace platform.',
  application_domain_id: 1,
  application_domain_name: 'Business applications',
  data_domain_id: null,
  data_domain_name: null,
  application_owner_id: null,
  external_url: null,
  is_active: true,
  asset_count: 12648,
  created_at: '2026-10-01T00:00:00Z',
  updated_at: '2026-11-15T09:45:00Z',
  connection_configured: true,
  credentials_configured: true,
  connection_health: 'succeeded',
  last_connection_test_at: '2026-11-15T09:42:00Z',
  sync_status: 'succeeded',
  last_successful_sync_at: '2026-11-15T09:45:00Z',
  next_scheduled_sync_at: '2026-11-15T14:00:00Z',
  asset_counts: { database: 4, schema: 28, table: 612, view: 34, column: 11970 },
  relationship_count: 1842,
  latest_sync_run: null,
}
const dates = [
  '2026-10-18',
  '2026-10-21',
  '2026-10-24',
  '2026-10-27',
  '2026-10-30',
  '2026-11-02',
  '2026-11-05',
  '2026-11-08',
  '2026-11-11',
  '2026-11-15',
]
const values = [8, 12, 0, 24, 32, 16, 54, 42, 42, 18]
export const scans = dates.map((date, index) => ({
  id: index + 1,
  status: index === 7 ? 'partially_succeeded' : 'succeeded',
  created_at: `${date}T09:42:46Z`,
  started_at: `${date}T09:42:46Z`,
  completed_at: `${date}T09:45:00Z`,
  assets_created: values[index],
  assets_updated: index === 9 ? 42 : index === 8 ? 61 : 18,
  assets_marked_missing: index === 7 ? 3 : 0,
}))
// Give the representative recent scans their distinct recorded execution durations.
Object.assign(scans[9], {
  created_at: '2026-11-15T09:43:00Z',
  started_at: '2026-11-15T09:43:00Z',
  completed_at: '2026-11-15T09:45:14Z',
})
Object.assign(scans[8], {
  created_at: '2026-11-11T14:00:00Z',
  started_at: '2026-11-11T14:00:00Z',
  completed_at: '2026-11-11T14:02:08Z',
})
Object.assign(scans[7], {
  created_at: '2026-11-08T14:00:00Z',
  started_at: '2026-11-08T14:00:00Z',
  completed_at: '2026-11-08T14:03:06Z',
})
export const overview = {
  days: 30,
  period_started_at: '2026-10-16T12:00:00Z',
  as_of: '2026-11-15T12:00:00Z',
  scans_total: 10,
  scans_succeeded: 9,
  scans_partial: 1,
  assets_created: 248,
  chart_scans: scans,
  recent_scans: scans.slice(-3).reverse(),
  latest_completed_scan: scans.at(-1),
  last_successful_scan: scans.at(-1),
}
export async function sourceOverview(page) {
  // Unknown requests remain trapped by the shared catalogue fixture instead of touching live data.
  const catalogue = await uxCatalogue(page)
  // Keep a deterministic day while allowing Vue's event-listener timestamps to advance.
  await page.clock.setSystemTime(new Date('2026-11-15T12:00:00Z'))
  const state = {
    source: { ...source },
    overview: structuredClone(overview),
    fail: false,
    hold: null,
    admin: true,
    owner: false,
    periods: [],
    writes: [],
  }
  await page.route('**/api/**', async (route) => {
    const url = new URL(route.request().url()),
      path = url.pathname.replace('/api', '')
    const json = (body) => route.fulfill({ json: body })
    if (path === '/config/public')
      return json({
        access_mode: 'private',
        authentication_enabled: true,
        registration_enabled: false,
      })
    if (path === '/auth/session')
      return json({
        id: 71,
        username: 'owner',
        role: state.admin ? 'admin' : 'guest',
        is_disabled: false,
        roles_and_responsibilities: [],
      })
    if (path.startsWith('/authorization/capabilities'))
      return json({
        resource_type: 'source_system',
        read: true,
        edit: state.admin,
        create: state.admin,
        scan: state.admin || state.owner,
        edit_description: state.admin || state.owner,
      })
    if (path === '/source-systems/1/relationship-count')
      return json({ count: state.source.relationship_count, status: 'available' })
    if (path === '/source-systems/1') {
      if (route.request().method() === 'PATCH') {
        const change = route.request().postDataJSON()
        state.writes.push(change)
        state.source = { ...state.source, ...change }
      }
      return json(state.source)
    }
    if (path === '/source-systems/1/overview') {
      state.periods.push(Number(url.searchParams.get('days')))
      if (state.hold) await state.hold
      return state.fail
        ? route.fulfill({ status: 503, json: { detail: 'Unavailable' } })
        : json(state.overview)
    }
    if (path === '/source-systems/1/connection')
      return json({
        id: 1,
        source_system_id: 1,
        connector_type: 'mysql',
        host: 'source.example',
        port: 3306,
        username: 'reader',
        database_name: null,
        credentials_configured: true,
        connection_options_json: null,
        ssl_mode: 'verify_identity',
        is_enabled: true,
        credential_version: 1,
        last_connection_test_at: source.last_connection_test_at,
        last_connection_test_status: 'succeeded',
        last_connection_test_message: null,
        created_at: '',
        updated_at: '',
      })
    if (path === '/source-systems/1/schedule')
      return json({
        id: 1,
        source_system_id: 1,
        interval_minutes: 1440,
        cron_expression: null,
        timezone: 'UTC',
        is_enabled: true,
        next_run_at: source.next_scheduled_sync_at,
        created_at: '',
        updated_at: '',
      })
    if (path === '/source-systems/1/asset-containers') return json([])
    if (path === '/source-systems/1/sync-runs') return json({ items: [], total: 0 })
    if (path === '/source-systems/1/connection/test')
      return json({
        success: true,
        checked_at: source.last_connection_test_at,
        sanitized_message: 'Connection succeeded',
        server_version: '8.0.46',
      })
    return route.fallback()
  })
  return { state, unexpected: catalogue.unexpected }
}
