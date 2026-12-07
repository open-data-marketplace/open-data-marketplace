import { createServer } from 'node:http'
import { mkdir } from 'node:fs/promises'
import { fileURLToPath } from 'node:url'
import { test, expect, privateAccessMode } from '../fixtures/browser.mjs'
import connectorProfiles from '../../src/testFixtures/connectorProfiles.json' with { type: 'json' }
import { overview, sourceOverview } from '../fixtures/sourceOverview.mjs'

const evidence = fileURLToPath(
  new URL('../../../test-results/scan-dialog-redesign/browser/', import.meta.url),
)
const scopeRows = [
  {
    catalog_name: 'finance_prod',
    schema_name: 'policy',
    status: 'processing',
    discovered: 64,
    created: 0,
    updated: 2,
    unchanged: 62,
  },
  {
    catalog_name: 'finance_prod',
    schema_name: 'customer',
    status: 'completed',
    discovered: 100,
    created: 0,
    updated: 0,
    unchanged: 100,
  },
  {
    catalog_name: 'finance_prod',
    schema_name: 'claims',
    status: 'completed',
    discovered: 25,
    created: 5,
    updated: 0,
    unchanged: 20,
  },
  {
    catalog_name: 'finance_prod',
    schema_name: 'payroll',
    status: 'warning',
    discovered: 0,
    created: 0,
    updated: 0,
    unchanged: 0,
  },
  {
    catalog_name: 'catalog_with_a_very_long_name_describing_customer_portfolio_reporting',
    schema_name: 'schema_with_a_very_long_name_that_remains_accessible_in_full',
    status: 'completed',
    discovered: 1250000,
    created: 10,
    updated: 5,
    unchanged: 1249985,
  },
  ...Array.from({ length: 60 }, (_, index) => ({
    catalog_name: 'analytics',
    schema_name: `schema_${index}`,
    status: 'completed',
    discovered: 0,
    created: 0,
    updated: 0,
    unchanged: 0,
  })),
].map((row, index) => ({
  ...row,
  scope_id: `unity_catalog://controlled/${row.catalog_name}/${row.schema_name}`,
  started_at: '2026-11-18T21:04:16Z',
  completed_at: row.status === 'processing' ? null : '2026-11-18T21:04:18Z',
  duration_ms: row.status === 'processing' ? null : 1800 + index,
}))
const baseRun = {
  id: 5,
  source_system_id: 18,
  trigger_type: 'manual',
  status: 'queued',
  scope_json: null,
  started_at: null,
  completed_at: null,
  heartbeat_at: null,
  assets_discovered: 0,
  assets_created: 0,
  assets_updated: 0,
  assets_unchanged: 0,
  relationships_created: 0,
  attributes_updated: 0,
  assets_marked_missing: 0,
  databases_discovered: 0,
  schemas_discovered: 0,
  tables_discovered: 0,
  views_discovered: 0,
  columns_discovered: 0,
  error_code: null,
  error_message: null,
  created_at: '2026-11-09T10:00:00Z',
  updated_at: '2026-11-09T10:00:00Z',
}

for (const [width, height, theme, sourceType] of [
  [1440, 900, 'light', 'soda'],
  [390, 844, 'dark', 'soda'],
  [1440, 900, 'light', 'postgresql'],
  [390, 844, 'dark', 'postgresql'],
]) {
  test(`shared queue measured progress ${sourceType} ${width} ${theme}`, async ({
    page,
  }, testInfo) => {
    // Exercise the same queue dialog with a quality workload and a single database.
    const quality = sourceType === 'soda'
    const name = quality ? 'Soda Data Cloud' : 'Warehouse PostgreSQL'
    await page.setViewportSize({ width, height })
    await page.addInitScript(
      (value) => localStorage.setItem('marketplace-appearance', value),
      theme,
    )
    await sourceOverview(page)
    const run = {
      ...baseRun,
      source_system_id: 1,
      job_kind: quality ? 'quality' : 'sync',
      status: 'running',
      quality_metrics_json: {
        checks_seen: 8,
        checks_created: 3,
        results_created: 3,
        results_duplicate: 2,
      },
    }
    const progress = {
      ...run,
      run_id: run.id,
      sequence: 1,
      phase: 'reading',
      activities: [],
      work: { unit: quality ? 'observations' : 'tables', completed: 2, total: 10 },
    }
    await page.route('**/api/source-scan-queue**', (route) =>
      route.fulfill({
        json: new URL(route.request().url()).pathname.endsWith('/sources')
          ? [{ id: 1, name }]
          : {
              items: [
                {
                  id: run.id,
                  source_system_id: 1,
                  source_name: name,
                  source_type: sourceType,
                  scope_label: 'bank',
                  trigger_type: 'api',
                  requested_by: 'Quality pipeline',
                  status: 'running',
                  phase: 'reading',
                  waiting_for_id: null,
                  created_at: run.created_at,
                  started_at: run.created_at,
                  completed_at: null,
                  can_cancel: false,
                },
              ],
              total: 1,
              selected_source: null,
              summary: { running: 1, queued: 0, succeeded_today: 0, cancelled_today: 0 },
              as_of: '2026-11-21T13:00:00Z',
              day_started_at: '2026-11-21T00:00:00Z',
            },
      }),
    )
    await page.route('**/api/source-systems/1/sync-runs/5**', (route) => {
      if (new URL(route.request().url()).pathname.endsWith('/events'))
        return route.fulfill({
          contentType: 'text/event-stream',
          body: `data: ${JSON.stringify(progress)}\n\n`,
        })
      return route.fulfill({ json: run })
    })
    await page.goto('/#admin/technical-metadata/scan-queue')
    await page.getByRole('button', { name: 'View details for request #5' }).click()
    const dialog = page.getByRole('dialog')
    await expect(
      dialog.getByRole('heading', {
        name: quality ? 'Quality scan progress' : 'Metadata scan progress',
      }),
    ).toBeVisible()
    const bar = dialog.getByRole('progressbar')
    await expect(bar).toHaveAttribute('aria-valuenow', '20')
    await expect(
      dialog.getByText(
        quality ? '2 of 10 observations processed · 20%' : '2 of 10 tables discovered · 20%',
      ),
    ).toBeVisible()
    if (quality) {
      await expect(dialog.getByText('8 checks seen')).toBeVisible()
      await expect(
        dialog.getByText('Only matched quality evidence is saved.', { exact: false }),
      ).toBeVisible()
      await expect(dialog.getByText('Processed scopes', { exact: true })).toHaveCount(0)
    }
    await page.screenshot({
      path: testInfo.outputPath(`queue-${sourceType}-${width}-${theme}.png`),
    })
    await dialog.getByRole('button', { name: 'Close', exact: true }).click()
    await expect(dialog).toHaveCount(0)
  })
}

async function controlledScan(page, active = false) {
  // This UI fixture never reaches a real scan endpoint or changes development records.
  let accepted
  const gate = new Promise((resolve) => {
    accepted = resolve
  })
  const clients = new Set()
  const state = {
    requests: 0,
    connections: 0,
    run: active ? { ...baseRun, status: 'running' } : null,
    snapshot: null,
    cancellations: 0,
    progressReads: 0,
    scopes: structuredClone(scopeRows),
    accept: () => accepted(),
  }
  state.publish = (status, overrides = {}) => {
    const total =
      status === 'queued' ? 0 : state.scopes.reduce((sum, scope) => sum + scope.discovered, 0)
    const created =
      status === 'queued' ? 0 : state.scopes.reduce((sum, scope) => sum + scope.created, 0)
    const updated =
      status === 'queued' ? 0 : state.scopes.reduce((sum, scope) => sum + scope.updated, 0)
    state.run = {
      ...baseRun,
      status,
      assets_discovered: total,
      assets_created: created,
      assets_updated: updated,
      assets_unchanged: total - created - updated,
      started_at: status === 'queued' ? null : '2026-11-18T21:04:16Z',
    }
    const sequence = (state.snapshot?.sequence ?? 0) + 1
    state.snapshot = {
      run_id: 5,
      source_system_id: 18,
      sequence,
      phase:
        status === 'queued'
          ? 'queued'
          : ['succeeded', 'partially_succeeded', 'failed', 'cancelled'].includes(status)
            ? 'completed'
            : 'saving',
      activities: [
        ...(state.snapshot?.activities ?? []),
        {
          sequence,
          at: '2026-11-09T10:00:00Z',
          phase: 'saving',
          level: 'info',
          message:
            status === 'queued'
              ? 'Queued — waiting for worker.'
              : `Saved batch: ${created} created, ${updated} updated, ${total - created - updated} unchanged.`,
        },
      ],
      status,
      assets_discovered: total,
      assets_created: created,
      assets_updated: updated,
      assets_unchanged: total - created - updated,
      relationships_created: 0,
      assets_marked_missing: 0,
      error_code: null,
      error_message: null,
      scope_details_available: status !== 'queued',
      scope_revision: sequence,
      started_at: state.run.started_at,
      current_scope: status === 'running' ? state.scopes[0] : null,
      performance: {
        elapsed_seconds: 112.85,
        execution_seconds: 111.49,
        queue_seconds: 1.36,
        worker_seconds: 111.87,
        quota_seconds: null,
        cooldown_seconds: null,
        quota_database_seconds: null,
        effective_request_rate_min: null,
        effective_request_rate_max: null,
        http_seconds: 24.32,
        requests: 231,
        sql_executions: 87602,
        commits: 499,
        availability: 'partial',
        settings: { worker_processes: 3, request_rate: 10, burst: 1, quota_scope: '28105ba605c3' },
        phases: [
          { name: 'staging', seconds: 26.08 },
          { name: 'discovery', seconds: 26.48 },
          { name: 'application', seconds: 81.28 },
          { name: 'preparation', seconds: 0.02 },
          { name: 'ownership_lock', seconds: 2.43 },
          { name: 'application_context', seconds: 0 },
        ],
      },
      discovery: state.snapshot?.discovery,
      ...overrides,
    }
    for (const response of clients)
      response.write(
        `id: ${sequence}\nevent: progress\ndata: ${JSON.stringify(state.snapshot)}\n\n`,
      )
  }
  const server = createServer((request, response) => {
    // A real HTTP stream exercises browser streaming, EOF and reconnect rather than polling fixtures.
    response.writeHead(200, {
      'Content-Type': 'text/event-stream',
      'Cache-Control': 'no-store',
      'Access-Control-Allow-Origin': request.headers.origin ?? '*',
      'Access-Control-Allow-Credentials': 'true',
    })
    state.connections += 1
    clients.add(response)
    response.on('close', () => clients.delete(response))
    if (!state.snapshot) state.publish(active ? 'running' : 'queued')
    else
      response.write(
        `id: ${state.snapshot.sequence}\nevent: progress\ndata: ${JSON.stringify(state.snapshot)}\n\n`,
      )
  })
  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve))
  const address = server.address()
  await page.route('**/api/**', async (route) => {
    const request = route.request(),
      url = new URL(request.url()),
      path = url.pathname
    if (path.endsWith('/events'))
      return route.continue({ url: `http://127.0.0.1:${address.port}/events` })
    if (path === '/api/auth/session')
      return route.fulfill({
        json: {
          id: 1,
          username: 'controlled.progress.admin',
          firstname: 'Controlled',
          lastname: 'Administrator',
          email: 'controlled@example.test',
          role: 'admin',
          is_disabled: false,
          roles_and_responsibilities: [],
        },
      })
    if (path.includes('/authorization/capabilities'))
      return route.fulfill({
        json: {
          resource_type: 'source_system',
          read: true,
          edit: true,
          create: true,
          manage: true,
          scan: true,
        },
      })
    if (path === '/api/source-systems/18/sync') {
      state.requests += 1
      await gate
      state.run = { ...baseRun }
      return route.fulfill({ status: 202, json: state.run })
    }
    if (path.endsWith('/cancel')) {
      state.cancellations += 1
      state.publish('cancelled')
      return route.fulfill({ json: state.snapshot })
    }
    if (path.endsWith('/progress')) {
      state.progressReads += 1
      return route.fulfill({ json: state.snapshot })
    }
    if (path.endsWith('/scopes')) {
      const query = url.searchParams
      let items = state.scopes.map((scope) =>
        scope.status === 'processing' && !['queued', 'running'].includes(state.run.status)
          ? {
              ...scope,
              status:
                state.run.status === 'failed'
                  ? 'failed'
                  : state.run.status === 'cancelled'
                    ? 'cancelled'
                    : 'completed',
              completed_at: '2026-11-18T21:06:18Z',
              duration_ms: 122000,
            }
          : scope,
      )
      const search = (query.get('search') ?? '').toLowerCase()
      items = items.filter((scope) =>
        `${scope.catalog_name} ${scope.schema_name}`.toLowerCase().includes(search),
      )
      if (query.get('scope_status'))
        items = items.filter((scope) => scope.status === query.get('scope_status'))
      if (query.get('changes_only') === 'true')
        items = items.filter(
          (scope) => scope.created || scope.updated || ['warning', 'failed'].includes(scope.status),
        )
      const offset = Number(query.get('offset') ?? 0)
      return route.fulfill({
        json: { items: items.slice(offset, offset + 50), total: items.length, available: true },
      })
    }
    if (path === '/api/source-systems/18')
      return route.fulfill({
        json: {
          id: 18,
          code: 'controlled_progress',
          name: 'Controlled metadata progress',
          source_type: 'databricks_unity_catalog',
          connector_configuration: connectorProfiles[1],
          environment: 'Test fixture',
          description: 'Controlled browser validation; no live source scan.',
          is_active: true,
          asset_count: 3,
          application_domain_id: null,
          application_owner_id: null,
          connection_configured: true,
          credentials_configured: false,
          connection_health: 'succeeded',
          latest_sync_run: state.run,
          sync_status: state.run?.status ?? null,
          asset_counts: { database: 0, catalog: 1, schema: 1, table: 1, view: 0, column: 0 },
          relationship_count: 2,
          created_at: '',
          updated_at: '',
          last_connection_test_at: null,
          last_successful_sync_at: null,
          next_scheduled_sync_at: null,
        },
      })
    if (path.endsWith('/overview')) return route.fulfill({ json: overview })
    if (path.endsWith('/relationship-count'))
      return route.fulfill({ json: { count: 2, status: 'available' } })
    if (path.endsWith('/connection'))
      return route.fulfill({
        json: {
          connector_type: 'unity_catalog',
          host: 'controlled.invalid',
          port: 8081,
          is_enabled: true,
          connection_options_json: { authentication: 'none', protocol: 'http' },
          credentials_configured: false,
        },
      })
    if (path.endsWith('/schedule')) return route.fulfill({ status: 404, json: {} })
    if (path.endsWith('/scan-history'))
      return route.fulfill({ json: { items: [], total: 0, offset: 0, limit: 8 } })
    if (path.endsWith('/sync-runs'))
      return route.fulfill({
        json: { items: state.run ? [state.run] : [], total: state.run ? 1 : 0 },
      })
    if (path.endsWith('/assets')) return route.fulfill({ json: { items: [], total: 0 } })
    return route.fulfill({ json: [] })
  })
  await privateAccessMode(page)
  state.disconnect = () => {
    for (const response of clients) response.destroy()
  }
  state.cleanup = async () => {
    // Close the server and its active event streams even if the browser already closed.
    await new Promise((resolve) => {
      server.close(resolve)
      server.closeAllConnections()
    })
  }
  return state
}

for (const [width, height, theme] of [
  [1440, 1000, 'light'],
  [1440, 900, 'dark'],
  [1920, 1080, 'light'],
  [1024, 768, 'light'],
  // Half the desktop CSS viewport exercises the layout available at 200% zoom.
  [720, 500, 'light'],
  [390, 844, 'light'],
  [390, 844, 'dark'],
]) {
  test(`scan dialog lifecycle ${width} ${theme}`, async ({ page }, testInfo) => {
    await page.setViewportSize({ width, height })
    if (width === 720) await page.emulateMedia({ reducedMotion: 'reduce' })
    await page.addInitScript(
      (value) => localStorage.setItem('marketplace-appearance', value),
      theme,
    )
    const state = await controlledScan(page)
    const errors = []
    page.on('pageerror', (error) => errors.push(error.message))
    try {
      await page.goto('/#admin/technical-metadata/source-systems/18?browser_schema_selected=5674')
      const original = page.url()
      const start = page.locator('.source-header-buttons .save-button')
      await start.click()
      const dialog = page.getByRole('dialog', { name: 'Unity Catalog scan' })
      await expect(dialog).toBeVisible()
      await expect(dialog.getByRole('status').getByText('Queueing…', { exact: true })).toBeVisible()
      state.accept()
      await expect(
        dialog.getByRole('status').getByText('Queued — waiting for worker', { exact: true }),
      ).toBeVisible()
      await expect(start).toHaveText('In Progress')
      expect(state.requests).toBe(1)
      await page.screenshot({
        path: testInfo.outputPath(`queued-${width}-${theme}.png`),
        fullPage: false,
      })
      await dialog.getByRole('button', { name: 'Close', exact: true }).click()
      await expect(dialog).not.toBeVisible()
      await expect(start).toBeFocused()
      // The live snapshot reports completed catalog work independently of the active schema.
      const discovery = {
        catalogs_pinned: true,
        total: 10,
        queued: 8,
        running: 1,
        complete: 1,
        failed: 0,
        revoked: 0,
        unique_observations: 64,
        replayed_observations: 0,
        requests: 12,
        phase: 'discovery',
      }
      state.publish('running', { discovery })
      await start.click()
      await expect(
        dialog.getByText('Processing schema finance_prod.policy', { exact: true }),
      ).toBeVisible()
      await expect(dialog.locator('.scan-operation')).not.toContainText(
        /Received metadata batch|Saved batch:/,
      )
      expect(state.requests).toBe(1)
      const catalogBar = dialog.getByRole('progressbar', { name: 'Catalog discovery progress' })
      await expect(catalogBar).toHaveAttribute('aria-valuenow', '10')
      state.publish('running', { discovery: { ...discovery, queued: 7, complete: 2 } })
      await expect(catalogBar).toHaveAttribute('aria-valuenow', '20')
      await expect(dialog.getByText('2 of 10 catalogs discovered · 20%')).toBeVisible()
      state.publish('running', {
        discovery: { ...discovery, queued: 7, complete: 2, partial_catalogs: 0.65 },
      })
      await expect(catalogBar).toHaveAttribute('aria-valuenow', '26.5')
      await expect(dialog.getByText('2 of 10 catalogs discovered · 26.5%')).toBeVisible()
      await mkdir(evidence, { recursive: true })
      await page.screenshot({
        path: testInfo.outputPath(`running-${width}-${theme}.png`),
        fullPage: false,
      })
      if (width === 720)
        expect(
          await dialog
            .locator('.scan-progress')
            .evaluate((element) => getComputedStyle(element, '::before').animationName),
        ).toBe('none')
      await dialog.getByRole('heading', { name: 'Timing', exact: true }).scrollIntoViewIfNeeded()
      await page.screenshot({
        path: `${evidence}/performance-content-${width}-${theme}.png`,
        fullPage: false,
      })
      await dialog.getByTestId('scan-dialog-body').evaluate((element) => {
        element.scrollTop = 0
      })
      await dialog.getByRole('tab', { name: 'Processed scopes' }).click()
      await expect(dialog.getByRole('columnheader', { name: 'Catalog', exact: true })).toBeVisible()
      await expect(dialog.getByText('customer', { exact: true })).toBeVisible()
      await expect(
        dialog
          .getByRole('region', { name: 'Catalog and schema progress' })
          .getByText('Processing', { exact: true }),
      ).toBeVisible()
      await page.screenshot({ path: `${evidence}/scopes-${width}-${theme}.png`, fullPage: false })
      await dialog.locator('tbody tr').first().scrollIntoViewIfNeeded()
      await page.screenshot({
        path: `${evidence}/scope-rows-${width}-${theme}.png`,
        fullPage: false,
      })
      // The modal body is the only overflowing vertical surface, including a full fifty-row page.
      const scrollers = await dialog.evaluate((element) =>
        [...element.querySelectorAll('*')]
          .filter(
            (child) =>
              ['auto', 'scroll'].includes(getComputedStyle(child).overflowY) &&
              child.scrollHeight > child.clientHeight + 1,
          )
          .map((child) => child.className),
      )
      expect(scrollers).toEqual(['tag-dialog__body'])
      const body = dialog.getByTestId('scan-dialog-body')
      await body.evaluate((element) => {
        element.scrollTop = 100
      })
      const position = await body.evaluate((element) => element.scrollTop)
      state.publish('running')
      await expect.poll(() => body.evaluate((element) => element.scrollTop)).toBe(position)
      await body.evaluate((element) => {
        element.scrollTop = 0
      })
      const search = dialog.getByRole('searchbox', { name: 'Search catalog or schema' })
      await search.fill('finance_prod')
      await expect(dialog.locator('tbody tr')).toHaveCount(4)
      await dialog.getByLabel('Show changes only').check()
      await expect(dialog.locator('tbody tr')).toHaveCount(3)
      state.publish('running')
      await expect(search).toHaveValue('finance_prod')
      await expect(dialog.getByRole('tab', { name: 'Processed scopes' })).toHaveAttribute(
        'aria-selected',
        'true',
      )
      await expect(dialog.getByLabel('Show changes only')).toBeChecked()
      await dialog.getByRole('tab', { name: 'Settings', exact: true }).click()
      await dialog
        .getByRole('tabpanel', { name: 'Settings', exact: true })
        .getByRole('heading', { name: 'Pinned settings' })
        .scrollIntoViewIfNeeded()
      await page.screenshot({ path: `${evidence}/settings-${width}-${theme}.png`, fullPage: false })
      await dialog.getByRole('tab', { name: 'Performance', exact: true }).click()
      // Native focus containment wraps both keyboard directions across modal actions.
      await dialog.getByRole('button', { name: 'Close', exact: true }).focus()
      await page.keyboard.press('Tab')
      await expect(dialog.getByRole('button', { name: 'Close Unity Catalog scan' })).toBeFocused()
      await page.keyboard.press('Shift+Tab')
      await expect(dialog.getByRole('button', { name: 'Close', exact: true })).toBeFocused()
      state.disconnect()
      await expect(dialog.getByRole('button', { name: 'Reconnect' })).toBeVisible()
      await dialog.getByRole('button', { name: 'Reconnect' }).click()
      await expect(dialog.getByRole('button', { name: 'Reconnect' })).not.toBeVisible()
      // The control hides before the mocked transport receives the replacement connection.
      await expect.poll(() => state.connections).toBe(2)
      expect(state.requests).toBe(1)
      await expect(dialog.getByText('Technical activity', { exact: true })).toBeVisible()
      state.publish('succeeded')
      await expect(
        dialog.getByRole('status').getByText('Completed successfully', { exact: true }),
      ).toBeVisible()
      await expect(start).toHaveText('Scan metadata')
      expect(page.url()).toBe(original)
      await dialog.locator('.tag-dialog__body').evaluate((element) => {
        element.scrollTop = 0
      })
      await page.screenshot({
        path: testInfo.outputPath(`completed-${width}-${theme}.png`),
        fullPage: false,
      })
      expect(
        await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
      ).toBe(true)
      expect(errors).toEqual([])
      if (width === 1440 && theme === 'light') {
        await dialog.getByRole('link', { name: 'View scan history' }).click()
        await expect(dialog).not.toBeVisible()
        // Retained stream diagnostics are opened through the explicit legacy activity entry.
        await page.getByRole('button', { name: 'View scan activity and lineage history' }).click()
        await page.getByRole('button', { name: 'Toggle details for scan 5', exact: true }).click()
        await page.locator('.scan-more-details > summary').click()
        expect(state.progressReads).toBe(0)
        await page.locator('.source-scan-diagnostics > summary').click()
        await expect(page.locator('.source-scan-diagnostics ol')).toContainText('Saved batch:')
        expect(state.progressReads).toBe(1)
        await page.screenshot({
          path: `${evidence}/history-diagnostics-1440-light.png`,
          fullPage: false,
        })
        expect(errors).toEqual([])
      }
    } finally {
      await state.cleanup()
    }
  })
}

test('active-run recovery is silent and terminal updates never reopen a closed dialog', async ({
  page,
}) => {
  const state = await controlledScan(page, true)
  try {
    await page.goto('/#admin/technical-metadata/source-systems/18?browser_schema_selected=5674')
    const start = page.locator('.source-header-buttons .save-button')
    await expect(start).toHaveText('In Progress')
    await expect(page.getByRole('dialog')).not.toBeVisible()
    await page.reload()
    await expect(start).toHaveText('In Progress')
    await expect(page.getByRole('dialog')).not.toBeVisible()
    expect(state.requests).toBe(0)
    await start.click()
    await expect(page.getByRole('dialog')).toBeVisible()
    await page.keyboard.press('Escape')
    await expect(page.getByRole('dialog')).not.toBeVisible()
    state.publish('partially_succeeded')
    await expect(start).toHaveText('Scan metadata')
    await expect(page.getByRole('dialog')).not.toBeVisible()
    expect(state.requests).toBe(0)
  } finally {
    await state.cleanup()
  }
})

test('closing never cancels; cancellation is explicit and terminal scope state refreshes', async ({
  page,
}) => {
  const state = await controlledScan(page, true)
  try {
    await page.goto('/#admin/technical-metadata/source-systems/18')
    const start = page.locator('.source-header-buttons .save-button')
    await start.click()
    const dialog = page.getByRole('dialog', { name: 'Unity Catalog scan' })
    await dialog.getByRole('button', { name: 'Close Unity Catalog scan' }).click()
    expect(state.cancellations).toBe(0)
    await start.click()
    await dialog.getByRole('tab', { name: 'Processed scopes' }).click()
    await expect(
      dialog
        .getByRole('region', { name: 'Catalog and schema progress' })
        .getByText('Processing', { exact: true }),
    ).toBeVisible()
    await dialog.getByRole('button', { name: 'Cancel scan', exact: true }).click()
    await expect(dialog.getByRole('status')).toHaveText('Cancelled')
    await expect(
      dialog
        .getByRole('region', { name: 'Catalog and schema progress' })
        .getByText('Cancelled', { exact: true }),
    ).toBeVisible()
    expect(state.cancellations).toBe(1)
    expect(state.requests).toBe(0)
    await dialog.getByRole('tab', { name: 'Performance' }).focus()
    await page.keyboard.press('ArrowRight')
    await expect(dialog.getByRole('tab', { name: 'Processed scopes' })).toBeFocused()
    await page.keyboard.press('End')
    await expect(dialog.getByRole('tab', { name: 'Settings', exact: true })).toBeFocused()
    await page.keyboard.press('Escape')
    await expect(dialog).not.toBeVisible()
  } finally {
    await page.goto('about:blank')
    await state.cleanup()
  }
})

test('empty scope filters, zero-change warnings and scan failure stay explicit', async ({
  page,
}) => {
  await page.setViewportSize({ width: 1440, height: 1000 })
  const state = await controlledScan(page, true)
  try {
    await page.goto('/#admin/technical-metadata/source-systems/18')
    await page.locator('.source-header-buttons .save-button').click()
    const dialog = page.getByRole('dialog', { name: 'Unity Catalog scan' })
    await dialog.getByRole('tab', { name: 'Processed scopes' }).click()
    const status = dialog.getByLabel('Filter by scan status')
    await status.selectOption('warning')
    await dialog.getByLabel('Show changes only').check()
    await expect(dialog.locator('tbody tr')).toHaveCount(1)
    await expect(dialog.locator('tbody tr')).toContainText('payroll')
    await dialog.getByRole('searchbox').fill('no_matching_scope')
    await expect(dialog.getByText('No scopes match these filters.')).toBeVisible()
    await dialog.getByRole('searchbox').fill('')
    await status.selectOption('')
    await dialog.getByLabel('Show changes only').uncheck()
    state.publish('failed')
    await expect(dialog.getByRole('status')).toHaveText('Failed')
    await expect(dialog.getByRole('button', { name: 'Cancel scan', exact: true })).toHaveCount(0)
    await expect(dialog.locator('tbody tr').first()).toContainText('Failed')
    await page.screenshot({ path: `${evidence}/failed-1440-light.png`, fullPage: false })
    expect(state.requests).toBe(0)
    expect(state.cancellations).toBe(0)
  } finally {
    await page.goto('about:blank')
    await state.cleanup()
  }
})

test('legacy scope data and unavailable performance retain technical diagnostics', async ({
  page,
}) => {
  await page.setViewportSize({ width: 1440, height: 1000 })
  const state = await controlledScan(page, true)
  try {
    state.publish('running', { scope_details_available: false, performance: null })
    await page.goto('/#admin/technical-metadata/source-systems/18')
    await page.locator('.source-header-buttons .save-button').click()
    const dialog = page.getByRole('dialog', { name: 'Unity Catalog scan' })
    await dialog.getByRole('tab', { name: 'Processed scopes' }).click()
    await expect(dialog.getByText(/Scope details are unavailable for this scan/)).toBeVisible()
    await dialog.getByRole('tab', { name: 'Performance' }).click()
    await expect(dialog.locator('.scan-performance-grid')).toContainText('Unavailable')
    await dialog.getByText('Technical activity', { exact: true }).click()
    await expect(dialog.locator('.source-scan-diagnostics ol')).toBeVisible()
    await page.screenshot({ path: `${evidence}/legacy-1440-light.png`, fullPage: false })
    expect(state.requests).toBe(0)
    expect(state.cancellations).toBe(0)
  } finally {
    await page.goto('about:blank')
    await state.cleanup()
  }
})
