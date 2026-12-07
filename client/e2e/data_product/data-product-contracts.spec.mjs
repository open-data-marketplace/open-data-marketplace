import { privateAccessMode } from '../fixtures/browser.mjs'
import { legacyProductPublicationDetail } from '../fixtures/data-products.mjs'
import { mkdir } from 'node:fs/promises'
import { test, expect } from '@playwright/test'
import brandingDefaults from '../../src/services/generated/branding_defaults.json' with { type: 'json' }

async function setup(page, options = {}) {
  const calls = []
  let failed = options.failed ?? false
  const product = {
    id: 7,
    name: 'Customer Master',
    definition: 'Trusted customer records.',
    type: 'subject-oriented',
    update_frequency: 'daily',
    data_product_owner_id: 7,
    domain_id: 2,
    certification_status: false,
    status: 'published',
    icon: 'database',
    last_updated: '2026-10-01T00:00:00Z',
    ...(options.published
      ? {
          current_published_version: '1.0.1',
          publication_method: 'steward_ui',
          creation_method_known: true,
        }
      : {}),
  }
  const user = {
    id: 7,
    username: 'alex',
    firstname: 'Alex',
    lastname: 'Example',
    email: 'alex@example.test',
    domain_id: null,
    role: 'guest',
    roles_and_responsibilities: [],
  }
  const rows = Array.from({ length: 6 }, (_, index) => ({
    id: 12 + index,
    reference: `DUC-${String(12 + index).padStart(4, '0')}`,
    purpose: 'Analyse customer retention and improve customer experience.',
    status: ['proposed', 'approved', 'rejected', 'implemented'][index % 4],
    use_case: { id: 42, name: 'Customer Churn Prediction', description: 'Predict churn' },
    data_products: [{ id: 7, name: product.name, domain: { id: 2, name: 'Customer' } }],
    submitted_by: { id: 8, display_name: 'Laura de Vries' },
    submitted_at: '2026-10-12T10:24:00Z',
    start_date: '2026-11-01',
    end_date: index % 2 ? '2027-11-01' : null,
    approval_summary: { total: 1, pending: 1, approved: 0, rejected: 0 },
    pending_reviews: [],
  }))
  await page.route('**/api/**', async (route) => {
    const url = new URL(route.request().url())
    const path = url.pathname.replace('/api', '')
    calls.push(url)
    let body = []
    if (path === '/auth/session') body = user
    else if (path === '/data-products/7') body = product
    else if (path === '/data-products/7/explorer')
      body = {
        root_id: 'product:7',
        root_kind: 'data_product',
        root_object_id: 7,
        nodes: [
          {
            id: 'product:7',
            object_id: 7,
            kind: 'data_product',
            lane: 'product',
            name: product.name,
          },
        ],
        edges: [],
        counts: { business: 0, logical: 0, physical: 0, product: 1, use_case: 0 },
        counts_by_kind: { data_product: 1 },
        complete: true,
        warnings: [],
      }
    else if (path === '/data-products/7/publication-detail') {
      body = legacyProductPublicationDetail(7)
      if (options.published) {
        body.creation_method_known = true
        body.current_release = { version: '1.0.1', channel: 'steward_ui' }
        body.siblings = [
          {
            id: 7,
            major_version: 1,
            current_published_version: '1.0.1',
            is_viewing: true,
            is_latest_major: true,
            status: 'published',
          },
        ]
      }
    } else if (path === '/data-products/7/release-summaries')
      body = { items: [], total: 0, offset: 0, limit: 20 }
    else if (path === '/domains/2')
      body = { id: 2, name: 'Customer', description: 'Customer data', functional_owner_id: 7 }
    else if (path === '/users') body = [user]
    else if (path === '/data-products/7/assets') body = { items: [], total: 0 }
    else if (path === '/data-use-contracts') {
      if (failed) return route.fulfill({ status: 503, json: { detail: 'Contracts unavailable.' } })
      const current = Number(url.searchParams.get('page'))
      const size = Number(url.searchParams.get('page_size'))
      const visible = options.empty || url.searchParams.get('data_product_id') !== '7' ? [] : rows
      body = {
        items: visible.slice((current - 1) * size, current * size),
        total: visible.length,
        page: current,
        page_size: size,
        total_pages: Math.ceil(visible.length / size),
      }
    }
    await route.fulfill({ json: body })
  })
  return {
    calls,
    recover: () => {
      failed = false
    },
  }
}

for (const preset of ['blue', 'teal']) {
  test(`contract modal dims the background in the ${preset} brand`, async ({ page }, testInfo) => {
    // Load the installation preset through the same endpoint as the Marketplace shell.
    await setup(page, { published: true })
    await privateAccessMode(page)
    await page.route('**/api/branding/public', (route) =>
      route.fulfill({ json: { ...brandingDefaults, preset, revision: 1 } }),
    )
    await page.route('**/api/data-products/7/releases/1.0.1/yaml', (route) =>
      route.fulfill({
        json: {
          release: { version: '1.0.1', published_at: '2026-10-01', channel: 'steward_ui' },
          yaml_text: 'kind: DataProduct\nname: Customer Master',
          filename: 'customer-master.yaml',
          sections: [],
        },
      }),
    )
    await page.goto('/#products/7')
    await expect(page.locator('html')).toHaveAttribute('data-brand', preset)
    const trigger = page.getByRole('button', { name: 'View contract', exact: true })
    const modal = page.getByRole('dialog', { name: 'Data product contract', exact: true })

    // Sample the browser's resolved backdrop color independently of its CSS serialization.
    for (const theme of ['light', 'dark']) {
      await page.emulateMedia({ colorScheme: theme })
      await expect(page.locator('html')).toHaveAttribute('data-theme', theme)
      for (const [width, height] of [
        [1440, 900],
        [390, 844],
      ]) {
        await page.setViewportSize({ width, height })
        await trigger.click()
        await expect(modal.getByLabel('Immutable declaration', { exact: true })).toBeVisible()
        const [red, green, blue, alpha] = await modal.evaluate((dialog) => {
          const sample = document.createElement('canvas').getContext('2d')
          sample.fillStyle = getComputedStyle(dialog, '::backdrop').backgroundColor
          sample.fillRect(0, 0, 1, 1)
          return [...sample.getImageData(0, 0, 1, 1).data]
        })
        expect(Math.min(green, blue)).toBeGreaterThan(red)
        expect(preset === 'blue' ? blue : green).toBeGreaterThan(preset === 'blue' ? green : blue)
        expect(alpha).toBeGreaterThan(0)
        expect(alpha).toBeLessThan(255)
        await page.screenshot({ path: testInfo.outputPath(`${theme}-${width}.png`) })
        await page.keyboard.press('Escape')
        await expect(modal).toBeHidden()
        await expect(trigger).toBeFocused()
      }
    }
  })
}

test('product summary keeps badges and major versions inline until the available width runs out', async ({
  page,
}) => {
  await setup(page, { published: true })
  await privateAccessMode(page)
  await page.goto('/#products/7')
  await expect(page.getByRole('heading', { name: 'Customer Master', exact: true })).toBeVisible({
    timeout: 30000,
  })
  const navigation = page.getByRole('navigation', { name: 'Major versions', exact: true })
  const currentMajor = navigation.getByRole('link', { name: 'v1 — Viewing · Latest major' })
  await expect(currentMajor).toHaveAttribute('aria-current', 'page')
  await expect(page.locator('.data-product-summary .product-channel-badge')).toHaveText('UI')
  await expect(page.getByRole('button', { name: 'View contract', exact: true })).toBeEnabled()
  const directory = process.env.E2E_ARTIFACT_DIR
  if (directory) await mkdir(directory, { recursive: true })

  // Publication context stays level on desktop and wraps without colliding with product actions.
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    await expect(page.locator('html')).toHaveAttribute('data-theme', theme)
    for (const width of [1920, 1440, 1200, 1100, 1024, 768, 390]) {
      await page.setViewportSize({ width, height: 900 })
      const badges = await page.locator('.data-product-publication-badges').boundingBox()
      const versions = await navigation.boundingBox()
      const summary = await page.locator('.data-product-summary').boundingBox()
      const actions = await page.locator('.data-product-actions').boundingBox()
      const gap = await page
        .locator('.data-product-summary')
        .evaluate((element) => parseFloat(getComputedStyle(element).columnGap))
      const fits = badges.width + versions.width + gap <= summary.width
      if (width >= 1440 || fits) {
        expect(
          Math.abs(badges.y + badges.height / 2 - versions.y - versions.height / 2),
        ).toBeLessThan(1)
      } else {
        expect(versions.y).toBeGreaterThanOrEqual(badges.y + badges.height)
      }
      expect(
        actions.x >= summary.x + summary.width || actions.y >= summary.y + summary.height,
      ).toBe(true)
      // Responsive navigation can settle on the next frame after a viewport change.
      await expect
        .poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
        .toBe(true)
      await currentMajor.focus()
      await expect(currentMajor).toBeFocused()
      if (directory)
        await page.screenshot({
          path: `${directory}/product-summary-${theme}-${width}.png`,
          fullPage: true,
          animations: 'disabled',
        })
    }
  }
})

test('product contract tab loads linked contracts on demand, paginates and works responsively', async ({
  page,
}) => {
  const { calls } = await setup(page)
  await privateAccessMode(page)
  await page.goto('/#products/7')
  const tab = page.getByRole('tab', { name: 'Data use contracts', exact: true })
  await expect(tab).toBeVisible()
  expect(calls.some((url) => url.pathname === '/api/data-use-contracts')).toBe(false)
  await tab.click()
  const panel = page.getByRole('tabpanel', { name: 'Data use contracts', exact: true })
  await expect(panel.locator('tbody tr')).toHaveCount(5)
  await expect(panel).toContainText('Customer Churn Prediction')
  await expect(panel).toContainText('Analyse customer retention')
  await expect(panel).toContainText('Laura de Vries')
  for (const status of ['Pending', 'Approved', 'Rejected', 'Implemented'])
    await expect(panel.getByRole('cell', { name: status, exact: true }).first()).toBeVisible()
  const call = calls.find((url) => url.pathname === '/api/data-use-contracts')
  expect(call.searchParams.get('data_product_id')).toBe('7')
  expect(call.searchParams.has('requested_by_me')).toBe(false)
  await panel.getByRole('button', { name: 'Next', exact: true }).click()
  await expect(panel.locator('tbody tr')).toHaveCount(1)
  await expect(panel).toContainText('DUC-0017')
  await panel.getByRole('button', { name: 'Previous', exact: true }).click()
  await expect(panel.locator('tbody tr')).toHaveCount(5)
  const directory = process.env.E2E_ARTIFACT_DIR
  if (directory) await mkdir(directory, { recursive: true })
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    await expect(page.locator('html')).toHaveAttribute('data-theme', theme)
    for (const width of [1440, 1024, 390]) {
      await page.setViewportSize({ width, height: 1000 })
      await tab.click()
      await page.getByRole('heading', { name: 'Data use contracts (6)', exact: true }).click()
      expect(
        await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
      ).toBeTruthy()
      if (directory)
        await page.screenshot({
          path: `${directory}/data-product-contracts-${theme}-${width}.png`,
          fullPage: true,
          animations: 'disabled',
        })
    }
  }
  await tab.focus()
  await page.keyboard.press('ArrowRight')
  // The new Explorer tab participates in the same automatic keyboard activation sequence.
  const explorer = page.getByRole('tab', { name: 'Data Explorer', exact: true })
  await expect(explorer).toBeFocused()
  await page.keyboard.press('ArrowRight')
  const releases = page.getByRole('tab', { name: 'Releases', exact: true })
  await expect(releases).toBeFocused()
  await page.keyboard.press('ArrowRight')
  await expect(page.getByRole('tab', { name: 'Overview', exact: true })).toBeFocused()
  await page.keyboard.press('ArrowLeft')
  await expect(releases).toBeFocused()
  await page.keyboard.press('ArrowLeft')
  await expect(explorer).toBeFocused()
  await page.keyboard.press('ArrowLeft')
  await expect(tab).toBeFocused()
  await expect(panel.locator('tbody tr')).toHaveCount(5)
})

test('product contract failure is retryable and an empty result is not an error', async ({
  page,
}) => {
  const fixture = await setup(page, { failed: true, empty: true })
  await privateAccessMode(page)
  await page.goto('/#products/7')
  await page.getByRole('tab', { name: 'Data use contracts', exact: true }).click()
  await expect(page.getByRole('alert')).toHaveText('Contracts unavailable.')
  await expect(page.getByRole('heading', { name: 'No data use contracts yet' })).toHaveCount(0)
  fixture.recover()
  await page.getByRole('button', { name: 'Retry contracts', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'No data use contracts yet' })).toBeVisible()
  await expect(page.locator('#product-panel-data-use-contracts table')).toHaveCount(0)
})
