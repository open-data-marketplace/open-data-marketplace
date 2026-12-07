import { mkdir } from 'node:fs/promises'
import { privateAccessMode, test, expect } from '../fixtures/browser.mjs'

const model = {
  configuration_id: 'configured-deployment',
  provider: 'azure_openai',
  deployment_name: 'text-embedding-3-small',
  model_revision: 'azure-v1',
  embedding_dimensions: 1536,
}
const initial = {
  state: 'MODEL_AVAILABLE',
  available_models: [model],
  active_model_id: null,
  active_model_name: null,
  requires_model_switch: false,
  vector_store_ready: false,
  worker_ready: false,
  detail: 'Select the configured model.',
}

async function harness(page, { role = 'admin', state = initial, backend } = {}) {
  let current = structuredClone(state)
  let prepareFailure = ''
  let startFailure = ''
  let prepareCalls = 0
  let releasePrepare
  let prepareGate
  await privateAccessMode(page)
  await page.route('**/api/**', async (route) => {
    const path = new URL(route.request().url()).pathname
    if (path === '/api/config/public')
      return route.fulfill({
        json: { access_mode: 'private', authentication_enabled: true, registration_enabled: true },
      })
    if (path === '/api/auth/session')
      return route.fulfill({
        json: {
          id: 7,
          username: 'alex',
          firstname: 'Alex',
          lastname: 'Example',
          email: 'alex@example.test',
          role,
          roles_and_responsibilities: [],
        },
      })
    if (backend && path.startsWith('/api/admin/semantic-services')) {
      // The isolated API replaces Vite's same-origin proxy, including its trusted origin.
      const response = await route.fetch({
        url: `${backend}${path.slice(4)}`,
        headers: { ...route.request().headers(), origin: backend, referer: `${backend}/` },
      })
      return route.fulfill({ response })
    }
    if (path === '/api/admin/semantic-services/setup') return route.fulfill({ json: current })
    if (path === '/api/admin/semantic-services/prepare') {
      prepareCalls++
      expect(route.request().postDataJSON()).toEqual({
        configuration_id: model.configuration_id,
        confirm_model_switch: current.requires_model_switch,
      })
      if (prepareGate) await prepareGate
      if (prepareFailure) return route.fulfill({ status: 503, json: { detail: prepareFailure } })
      current = {
        ...current,
        state: 'PREPARED',
        active_model_id: 12,
        active_model_name: model.deployment_name,
        requires_model_switch: false,
        vector_store_ready: true,
        detail: 'Model prepared.',
      }
      return route.fulfill({ json: current })
    }
    if (path === '/api/admin/semantic-services/start') {
      if (startFailure) return route.fulfill({ status: 503, json: { detail: startFailure } })
      current = {
        ...current,
        state: 'READY',
        worker_ready: true,
        detail: 'Indexing service ready.',
      }
      return route.fulfill({ json: current })
    }
    if (path === '/api/admin/semantic-services')
      return route.fulfill({
        json: {
          checked_at: new Date().toISOString(),
          embedding_backend: 'azure_openai',
          embedding_loaded_in_api: false,
          embedding: {
            state: 'configured',
            live: true,
            can_start: false,
            detail: 'Hosted deployment.',
          },
          indexing: {
            state: current.worker_ready ? 'running' : 'stopped',
            live: current.worker_ready,
            can_start: current.state === 'PREPARED',
            detail: current.worker_ready ? 'Worker healthy.' : 'Prepare the configured model.',
          },
          statistics: {
            data_products: 0,
            use_cases: 0,
            business_terms: 0,
            data_issues: 0,
            pending_jobs: 0,
            processing_jobs: 0,
            failed_jobs: 0,
          },
          active_model: current.active_model_name,
          model_revision: current.active_model_id ? model.model_revision : null,
          active_workers: current.worker_ready ? 1 : 0,
          last_heartbeat_at: null,
          vector_store_ready: current.vector_store_ready,
        },
      })
    if (path === '/api/authorization/capabilities') return route.fulfill({ json: {} })
    return route.fulfill({ json: [] })
  })
  return {
    failPrepare(message) {
      prepareFailure = message
    },
    failStart(message) {
      startFailure = message
    },
    holdPrepare() {
      prepareGate = new Promise((resolve) => {
        releasePrepare = resolve
      })
    },
    releasePrepare() {
      releasePrepare?.()
    },
    prepareCalls: () => prepareCalls,
    ready() {
      current = { ...current, state: 'READY', worker_ready: true }
    },
  }
}

async function openSettings(page) {
  await page.goto('/#discover')
  await page.locator('summary[aria-label="alex\'s profile"]').click()
  await page.getByRole('link', { name: 'Settings', exact: true }).click()
  await page
    .getByRole('complementary', { name: 'Settings navigation' })
    .getByRole('button', { name: 'Semantic services' })
    .click()
  return page.getByRole('region', { name: 'Semantic services', exact: true })
}

async function openSetup(page, panel, name = 'Enable semantic indexing') {
  await panel.getByRole('button', { name, exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Enable semantic indexing', exact: true })
  await expect(dialog.getByRole('radio')).toBeChecked()
  return dialog
}

const directory = process.env.E2E_ARTIFACT_DIR ?? 'test-results/semantic-enable'
async function capture(page, name) {
  await mkdir(directory, { recursive: true })
  await page.screenshot({ path: `${directory}/${name}.png` })
}

test('compact prepare and start workflow preserves readiness, focus and page status', async ({
  page,
}) => {
  const control = await harness(page)
  const panel = await openSettings(page)
  const trigger = panel.getByRole('button', { name: 'Enable semantic indexing', exact: true })
  const refresh = panel.getByRole('button', { name: 'Refresh status' })
  await expect(trigger).toBeVisible()
  expect(await trigger.evaluate((element) => element.nextElementSibling?.textContent)).toContain(
    'Refresh status',
  )
  let dialog = await openSetup(page, panel)
  await expect(dialog).toContainText('Azure OpenAI')
  await expect(dialog).toContainText('text-embedding-3-small')
  await expect(dialog).toContainText('1,536')
  await expect(dialog.getByRole('radio')).toBeFocused()
  await expect(dialog.getByRole('button', { name: 'Start indexing', exact: true })).toBeDisabled()
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    for (const width of [1366, 768, 390]) {
      await page.setViewportSize({ width, height: 768 })
      const box = await dialog.boundingBox()
      expect(box.width).toBeLessThanOrEqual(Math.min(580, width - 32))
      if (width > 768) expect(box.width).toBeGreaterThanOrEqual(520)
      expect(box.y).toBeGreaterThanOrEqual(0)
      expect(box.y + box.height).toBeLessThanOrEqual(768)
      expect(await dialog.evaluate((element) => element.scrollWidth <= element.clientWidth)).toBe(
        true,
      )
      expect(await dialog.evaluate((element) => element.scrollHeight <= element.clientHeight)).toBe(
        true,
      )
      await capture(page, `initial-${theme}-${width}`)
    }
  }
  await page.setViewportSize({ width: 1366, height: 768 })
  await page.emulateMedia({ colorScheme: 'light' })
  // Closing a nested dialog leaves Settings open and returns to its initiating action.
  await page.keyboard.press('Escape')
  await expect(dialog).toHaveCount(0)
  await expect(trigger).toBeFocused()
  dialog = await openSetup(page, panel)
  await dialog.getByRole('button', { name: 'Close Enable semantic indexing' }).click()
  await expect(trigger).toBeFocused()
  dialog = await openSetup(page, panel)
  const start = dialog.getByRole('button', { name: 'Start indexing', exact: true })
  // Hold a real request lifecycle to capture loading and prevent double submission/dismissal.
  control.holdPrepare()
  await dialog.getByRole('button', { name: 'Prepare', exact: true }).focus()
  await page.keyboard.press('Enter')
  await expect(dialog.getByRole('button', { name: 'Preparing…' })).toBeDisabled()
  await expect(dialog.getByRole('button', { name: 'Cancel' })).toBeDisabled()
  await page.keyboard.press('Escape')
  await expect(dialog).toBeVisible()
  await capture(page, 'preparing')
  expect(control.prepareCalls()).toBe(1)
  control.releasePrepare()
  await expect(start).toBeEnabled()
  await expect(dialog.getByText('Model prepared', { exact: true }).first()).toBeVisible()
  await capture(page, 'prepared')
  await dialog.getByRole('button', { name: 'Cancel' }).click()
  dialog = await openSetup(page, panel, 'Start indexing')
  await expect(dialog.getByRole('button', { name: 'Start indexing', exact: true })).toBeEnabled()
  await dialog.getByRole('button', { name: 'Start indexing', exact: true }).focus()
  await page.keyboard.press('Enter')
  await expect(dialog.getByText('Indexing service ready', { exact: true })).toBeVisible()
  await capture(page, 'ready')
  await dialog.getByRole('button', { name: 'Done' }).click()
  await expect(panel.getByRole('button', { name: 'Indexing enabled' })).toBeEnabled()
  await expect(panel).toContainText('1 live worker')
  await refresh.click()
  await expect(panel.getByRole('button', { name: 'Indexing enabled' })).toBeEnabled()
  dialog = await openSetup(page, panel, 'Indexing enabled')
  await expect(dialog.getByText('Indexing service ready', { exact: true })).toBeVisible()
  await dialog.getByRole('button', { name: 'Done' }).click()
})

test('errors remain actionable, model switches require confirmation, and late readiness is recovered', async ({
  page,
}) => {
  await page.clock.install()
  const control = await harness(page, {
    state: {
      ...initial,
      active_model_id: 4,
      active_model_name: 'former-model',
      requires_model_switch: true,
    },
  })
  const panel = await openSettings(page)
  const dialog = await openSetup(page, panel)
  const prepare = dialog.getByRole('button', { name: 'Prepare', exact: true })
  await expect(prepare).toBeDisabled()
  await dialog.getByRole('checkbox', { name: 'Confirm switching the active model' }).check()
  control.failPrepare('Qdrant is unavailable. Check its connection and retry.')
  await prepare.click()
  await expect(dialog.getByRole('alert')).toContainText('Qdrant is unavailable')
  await capture(page, 'error')
  await expect(dialog.getByRole('button', { name: 'Start indexing', exact: true })).toBeDisabled()
  control.failPrepare('')
  await prepare.click()
  const start = dialog.getByRole('button', { name: 'Start indexing', exact: true })
  await expect(start).toBeEnabled()
  control.failStart('The worker is not ready yet. Check service status and retry.')
  await start.click()
  await expect(dialog.getByRole('alert')).toContainText('worker is not ready')
  await expect(dialog).toBeVisible()
  control.ready()
  await page.clock.fastForward(5000)
  await expect(dialog.getByText('Indexing service ready', { exact: true })).toBeVisible()
  await expect(dialog.getByRole('alert')).toHaveCount(0)
})

test('keyboard focus stays inside the compact modal', async ({ page }) => {
  await harness(page)
  const panel = await openSettings(page)
  const dialog = await openSetup(page, panel)
  await dialog.getByRole('button', { name: 'Prepare', exact: true }).focus()
  await page.keyboard.press('Tab')
  await expect(dialog.getByRole('button', { name: 'Close Enable semantic indexing' })).toBeFocused()
  await page.keyboard.press('Shift+Tab')
  await expect(dialog.getByRole('button', { name: 'Prepare', exact: true })).toBeFocused()
  await dialog.getByRole('radio').focus()
  await page.keyboard.press('Space')
  await expect(dialog.getByRole('radio')).toBeChecked()
})

test('non-administrators cannot access the settings activation action', async ({ page }) => {
  await harness(page, { role: 'guest' })
  await page.goto('/#discover')
  await page.locator('summary[aria-label="alex\'s profile"]').click()
  await expect(page.getByRole('link', { name: 'Settings', exact: true })).toHaveCount(0)
  await expect(
    page.getByRole('button', { name: 'Enable semantic indexing', exact: true }),
  ).toHaveCount(0)
})

test('prepare persists through the real setup API and browser reload', async ({
  page,
  request,
}) => {
  const backend = process.env.SEMANTIC_SETUP_API_URL
  test.skip(!backend, 'Requires the isolated MySQL setup API with test-double providers.')
  await harness(page, { backend })
  let panel = await openSettings(page)
  let dialog = await openSetup(page, panel)
  const preparation = page.waitForResponse('**/api/admin/semantic-services/prepare')
  await dialog.getByRole('button', { name: 'Prepare', exact: true }).click()
  expect((await preparation).status()).toBe(200)
  await expect(dialog.getByRole('button', { name: 'Start indexing', exact: true })).toBeEnabled()
  const persisted = await request.get(`${backend}/admin/semantic-services/setup`)
  expect(persisted.ok()).toBe(true)
  const prepared = await persisted.json()
  expect(prepared.state).toBe('PREPARED')
  expect(prepared.active_model_id).toBeGreaterThan(0)
  expect(prepared.available_models[0]).not.toHaveProperty('api_key')
  await page.reload()
  await page.locator('summary[aria-label="alex\'s profile"]').click()
  await page.getByRole('link', { name: 'Settings', exact: true }).click()
  await page
    .getByRole('complementary', { name: 'Settings navigation' })
    .getByRole('button', { name: 'Semantic services' })
    .click()
  panel = page.getByRole('region', { name: 'Semantic services', exact: true })
  dialog = await openSetup(page, panel, 'Start indexing')
  await dialog.getByRole('button', { name: 'Start indexing', exact: true }).click()
  await expect(dialog.getByText('Indexing service ready', { exact: true })).toBeVisible()
  expect((await (await request.get(`${backend}/admin/semantic-services/setup`)).json()).state).toBe(
    'READY',
  )
})
