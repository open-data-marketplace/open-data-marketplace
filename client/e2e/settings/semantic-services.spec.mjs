import { privateAccessMode, test, expect } from '../fixtures/browser.mjs'
import { mkdir } from 'node:fs/promises'

// Exercise the semantic panel through the same admin settings navigation as token management.
test('shows truthful semantic status, starts services, polls and preserves the settings design', async ({
  page,
}) => {
  const directory = process.env.E2E_ARTIFACT_DIR ?? '/tmp/semantic-settings-screenshots'
  await mkdir(directory, { recursive: true })
  await page.clock.install()
  let snapshot = {
    checked_at: '2026-10-21T12:00:00Z',
    embedding_loaded_in_api: false,
    embedding: {
      state: 'not_configured',
      live: false,
      can_start: false,
      detail: 'No pinned Qwen model revision is configured.',
    },
    indexing: {
      state: 'stopped',
      live: false,
      can_start: true,
      detail: 'The indexing worker is stopped.',
    },
    statistics: {
      data_products: 15,
      use_cases: 24,
      business_terms: 200,
      data_issues: 6,
      pending_jobs: 3,
      processing_jobs: 0,
      failed_jobs: 1,
    },
    active_model: 'Qwen/Qwen3-Embedding-0.6B',
    model_revision: 'a'.repeat(40),
    active_workers: 0,
    last_heartbeat_at: null,
    vector_store_ready: true,
  }
  let failures = 1
  let probes = 0
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  await page.route('**/api/**', async (route) => {
    const path = new URL(route.request().url()).pathname
    if (path === '/api/auth/session')
      return route.fulfill({
        json: {
          id: 7,
          username: 'alex',
          firstname: 'Alex',
          lastname: 'Example',
          email: 'alex@example.test',
          role: 'admin',
          roles_and_responsibilities: [],
        },
      })
    if (path === '/api/admin/semantic-services') {
      probes++
      if (failures-- > 0)
        return route.fulfill({
          status: 503,
          json: { detail: 'Service status is temporarily unavailable.' },
        })
      return route.fulfill({ json: snapshot })
    }
    if (path === '/api/admin/semantic-services/setup')
      return route.fulfill({
        json: {
          state: snapshot.indexing.live
            ? 'READY'
            : snapshot.indexing.state === 'starting'
              ? 'STARTING'
              : snapshot.vector_store_ready
                ? 'PREPARED'
                : 'MODEL_AVAILABLE',
          available_models: [
            {
              configuration_id: 'configured-model',
              provider: 'qwen3_local',
              deployment_name: snapshot.active_model,
              model_revision: snapshot.model_revision,
              embedding_dimensions: 1024,
            },
          ],
          active_model_id: 1,
          active_model_name: snapshot.active_model,
          requires_model_switch: false,
          vector_store_ready: snapshot.vector_store_ready,
          worker_ready: snapshot.indexing.live,
          detail: 'Observed service state.',
        },
      })
    if (path === '/api/admin/semantic-services/start') {
      snapshot = {
        ...snapshot,
        indexing: {
          state: 'starting',
          live: false,
          can_start: false,
          detail: 'Starting indexing.',
        },
      }
      return route.fulfill({ status: 503, json: { detail: 'Waiting for the worker heartbeat.' } })
    }
    const match = path.match(/^\/api\/admin\/semantic-services\/(embedding|indexing)\/start$/)
    if (match) {
      const key = match[1]
      snapshot = {
        ...snapshot,
        [key]: { state: 'starting', live: false, can_start: false, detail: `Starting ${key}.` },
      }
      return route.fulfill({ status: 202, json: snapshot })
    }
    if (path === '/api/authorization/capabilities') return route.fulfill({ json: {} })
    return route.fulfill({ json: [] })
  })
  await privateAccessMode(page)
  await page.goto('/#discover')
  await page.locator('summary[aria-label="alex\'s profile"]').click()
  await page.getByRole('link', { name: 'Settings', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Settings', exact: true })
  const nav = page.getByRole('complementary', { name: 'Settings navigation' })
  await nav.getByRole('button', { name: 'Semantic services' }).click()
  const panel = page.getByRole('region', { name: 'Semantic services', exact: true })
  await expect(panel.getByRole('alert')).toContainText('temporarily unavailable')
  await panel.getByRole('button', { name: 'Retry status check' }).click()
  await expect(panel.locator('.semantic-status--off')).toHaveCount(2)
  await expect(panel.locator('.semantic-counts strong')).toHaveText(['15', '24', '200', '6'])
  await panel.getByRole('button', { name: 'Start indexing' }).click()
  const setupDialog = page.getByRole('dialog', { name: 'Enable semantic indexing', exact: true })
  await setupDialog.getByRole('button', { name: 'Start indexing' }).click()
  await expect(panel.locator('.semantic-status--live')).toHaveCount(0)
  await expect(setupDialog.getByRole('button', { name: 'Starting…', exact: true })).toBeDisabled()
  await setupDialog.getByRole('button', { name: 'Cancel', exact: true }).click()
  snapshot = {
    ...snapshot,
    indexing: {
      state: 'running',
      live: true,
      can_start: false,
      detail: 'The indexing worker is live and processing queued catalogue changes.',
    },
    active_workers: 1,
    last_heartbeat_at: '2026-10-21T12:00:00Z',
  }
  await panel.getByRole('button', { name: 'Refresh status' }).click()
  await expect(panel.locator('.semantic-status--live')).toHaveCount(1)
  await expect(panel.getByRole('button', { name: 'Start embedding' })).toHaveCount(0)
  snapshot = {
    ...snapshot,
    embedding: {
      state: 'configured',
      live: true,
      can_start: true,
      detail: 'Qwen is configured and its model files are available locally.',
    },
  }
  await page.clock.fastForward(5000)
  await expect(panel.locator('.semantic-status--live')).toHaveCount(2)
  await expect(panel).toContainText('245 indexed items')
  await expect(panel).toContainText('Not loaded in this API process')
  await expect(panel).toContainText('each load their own model instance')
  // Capture the approved settings shell and semantic cards across narrow/wide light/dark layouts.
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    for (const width of [1536, 1024, 768, 390]) {
      await page.setViewportSize({ width, height: 1024 })
      await panel.evaluate((element) => {
        element.scrollTop = 0
      })
      await expect(
        panel.getByRole('heading', { name: 'Semantic services', exact: true }),
      ).toBeVisible()
      await panel.getByRole('button', { name: 'Refresh status' }).hover()
      await nav.getByRole('button', { name: 'Semantic services' }).focus()
      expect(await dialog.evaluate((element) => element.scrollWidth <= element.clientWidth)).toBe(
        true,
      )
      expect(await panel.evaluate((element) => element.scrollWidth <= element.clientWidth)).toBe(
        true,
      )
      await page.screenshot({ path: `${directory}/semantic-services-${theme}-${width}.png` })
      // Inspect all four entity counts even when the narrow Settings panel scrolls.
      await panel.locator('.semantic-counts').screenshot({
        path: `${directory}/semantic-counts-${theme}-${width}.png`,
      })
    }
  }
  // A failed probe replaces stale green indicators with explicit unverified status.
  failures = 1
  await panel.getByRole('button', { name: 'Refresh status' }).click()
  await expect(panel.getByRole('alert')).toContainText('unverified')
  await expect(panel.locator('.semantic-status--live')).toHaveCount(0)
  await panel.getByRole('button', { name: 'Retry status check' }).click()
  await expect(panel.locator('.semantic-status--live')).toHaveCount(2)
  // A running worker remains green when Qdrant is down; dependency readiness is shown separately.
  snapshot = { ...snapshot, vector_store_ready: false }
  await panel.getByRole('button', { name: 'Refresh status' }).click()
  await expect(panel.locator('.semantic-status--live')).toHaveCount(2)
  snapshot = { ...snapshot, embedding_loaded_in_api: true }
  await panel.getByRole('button', { name: 'Refresh status' }).click()
  await expect(panel).toContainText('Loaded in this API process')
  await expect(panel.locator('.semantic-status--live')).toHaveCount(2)
  snapshot = {
    ...snapshot,
    indexing: {
      state: 'unavailable',
      live: false,
      can_start: false,
      detail: 'The vector store or its collection is unavailable.',
    },
    vector_store_ready: false,
  }
  await panel.getByRole('button', { name: 'Refresh status' }).click()
  await expect(panel.getByRole('button', { name: 'Enable semantic indexing' })).toBeEnabled()
  await expect(panel).toContainText('collection is unavailable')
  snapshot = {
    ...snapshot,
    statistics: {
      data_products: 0,
      use_cases: 0,
      business_terms: 0,
      data_issues: 0,
      pending_jobs: 0,
      processing_jobs: 0,
      failed_jobs: 0,
    },
  }
  await panel.getByRole('button', { name: 'Refresh status' }).click()
  await expect(panel.locator('.semantic-counts strong')).toHaveText(['0', '0', '0', '0'])
  // Missing embedding configuration is red without suggesting a standalone server start.
  snapshot = {
    ...snapshot,
    embedding: {
      state: 'not_configured',
      live: false,
      can_start: false,
      detail: 'No pinned Qwen model revision is configured.',
    },
    embedding_loaded_in_api: false,
  }
  await panel.getByRole('button', { name: 'Refresh status' }).click()
  await expect(panel.locator('.semantic-status--off')).toHaveCount(2)
  await expect(panel.getByText('Not configured', { exact: true })).toBeVisible()
  await expect(panel.getByRole('button', { name: 'Start embedding' })).toHaveCount(0)
  await panel.evaluate((element) => {
    element.scrollTop = 0
  })
  await page.screenshot({ path: `${directory}/semantic-services-unconfigured-dark-390.png` })
  // Returning to agent settings unmounts the panel and its polling loop.
  await nav.getByRole('button', { name: 'External agents', exact: true }).click()
  await expect(panel).toHaveCount(0)
  const closedProbes = probes
  await page.clock.fastForward(10000)
  expect(probes).toBe(closedProbes)
  await expect(dialog.getByRole('heading', { name: 'Connect an external agent' })).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(dialog).not.toBeVisible()
  expect(errors).toEqual([])
})
