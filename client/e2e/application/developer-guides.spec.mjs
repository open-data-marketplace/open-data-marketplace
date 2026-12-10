import { mkdir } from 'node:fs/promises'
import { test, expect } from '@playwright/test'
import { privateAccessMode } from '../fixtures/browser.mjs'
import { developerWalkthroughs } from '../../src/services/developerGuides.ts'

const directory = process.env.E2E_ARTIFACT_DIR ?? '../test-results/developer-guides/browser'

for (const [guide, title, step, expectedRequest, expectedExplanation] of [
  [
    'asset-ownership',
    'Update Asset ownership',
    'Assign the explicit Data Owner',
    '/assets/$ASSET_ID/ownership',
    'data_owner_since',
  ],
  [
    'create-glossary-term',
    'Create a Glossary and draft Term',
    'Create the first draft Term',
    '"glossary_id": 123',
    'working_revision_id',
  ],
  [
    'relationships-lineage',
    'Read relationships and lineage',
    'Read downstream technical lineage',
    'direction=downstream',
    'scope_limited',
  ],
  [
    'edit-publish-term',
    'Edit and publish Term content',
    'Publish the exact draft',
    'If-Match: $ETAG',
    'published_revision_id',
  ],
  [
    'issue-progress',
    'Report an Issue and submit progress',
    'Submit for human verification',
    '/issues/$ISSUE_ID/submit-for-verification',
    'VERIFICATION',
  ],
  [
    'asset-description',
    'Update an Asset description',
    'Set or clear the description',
    '/assets/$ASSET_ID/description',
    'updated_at',
  ],
  [
    'catalog-scanning',
    'Scan an authorized catalog',
    'Submit one catalog with a retained retry key',
    'Idempotency-Key: $IDEMPOTENCY_KEY',
    'status_url',
  ],
  [
    'manual-assets',
    'Maintain Manual Source Assets',
    'Apply a version-guarded metadata edit',
    'REPLACE_WITH_CURRENT_VERSION',
    'new version',
  ],
]) {
  test(`walks through ${guide} with deployed requests and accessible navigation`, async ({
    page,
  }) => {
    // Load the real contract while keeping guide reading and copying independent of catalogue mutations.
    await mkdir(directory, { recursive: true })
    const schema = await (await page.request.get('/api/openapi.json')).json()
    const ids = new Set(
      Object.values(schema.paths).flatMap((methods) =>
        Object.values(methods)
          .map((operation) => operation['x-application-reference']?.id)
          .filter(Boolean),
      ),
    )
    const errors = []
    const applicationRequests = []
    page.on('pageerror', (error) => errors.push(error.message))
    await page.addInitScript(() => {
      // Capture browser clipboard writes without changing the user's operating-system clipboard.
      Object.defineProperty(navigator, 'clipboard', {
        configurable: true,
        value: {
          writeText: async (text) => {
            globalThis.__guideCopied = text
          },
        },
      })
    })
    await page.route('**/api/**', (route) => {
      const path = new URL(route.request().url()).pathname
      if (path.startsWith('/api/application/') || path.startsWith('/api/manual-sources/'))
        applicationRequests.push(path)
      if (path === '/api/openapi.json') return route.fulfill({ json: schema })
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
      return route.fulfill({ json: [] })
    })
    await privateAccessMode(page)
    for (const [width, height] of [
      [1600, 1000],
      [1024, 768],
      [768, 1024],
      [390, 844],
    ]) {
      await page.setViewportSize({ width, height })
      for (const theme of ['light', 'dark']) {
        await page.goto(`/#developer-portal?section=guides&guide=${guide}`)
        await page.evaluate((value) => {
          document.documentElement.dataset.theme = value
        }, theme)
        const article = page.getByRole('article', { name: title, exact: true })
        await expect(article).toBeVisible()
        const request = page.getByRole('code').filter({ hasText: 'curl -X' }).first()
        await expect(request).toContainText('APPLICATION_TOKEN')
        const selector = page.getByRole('combobox', { name: 'Request step', exact: true })
        await selector.click()
        await page.getByRole('option', { name: step, exact: true }).click()
        await expect(request).toContainText(expectedRequest)
        await expect(page.getByRole('group', { name: 'Example response' })).toContainText(
          expectedExplanation,
        )
        await page.getByRole('button', { name: 'Copy cURL request', exact: true }).click()
        await expect(page.getByRole('status')).toContainText('Request copied.')
        expect(await page.evaluate(() => globalThis.__guideCopied)).toBe(
          await request.textContent(),
        )
        const links = await article
          .locator('a')
          .evaluateAll((elements) =>
            elements.map((element) =>
              new URLSearchParams(element.hash.split('?')[1]).get('operation'),
            ),
          )
        for (const id of links) expect(ids.has(id)).toBe(true)
        expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
          true,
        )
        // Capture from the page origin so offscreen fixed skip links do not appear in stitched screenshots.
        await page.evaluate(() => window.scrollTo({ top: 0, behavior: 'instant' }))
        await page.screenshot({
          path: `${directory}/${guide}-${width}-${theme}.png`,
          fullPage: true,
        })
      }
    }
    // Keyboard activation keeps guide destinations shareable and moves focus to the replacement heading.
    const link = page
      .getByRole('navigation', { name: 'Guides', exact: true })
      .getByRole('link', { name: 'Quickstart', exact: true })
    await link.focus()
    await page.keyboard.press('Enter')
    await expect(
      page.getByRole('heading', { name: 'Make your first API call', exact: true }),
    ).toBeFocused()
    await page.goBack()
    await expect(page.getByRole('heading', { name: title, exact: true })).toBeVisible()
    expect(applicationRequests).toEqual([])
    expect(errors).toEqual([])
  })
}

test('every walkthrough operation and filter exists in the deployed contract', async ({
  request,
}) => {
  // Guide-specific examples may narrow supported queries, never invent a second API contract.
  const schema = await (await request.get('/api/openapi.json')).json()
  const operations = new Map(
    Object.values(schema.paths).flatMap((methods) =>
      Object.values(methods)
        .filter((operation) => operation['x-application-reference'])
        .map((operation) => [operation['x-application-reference'].id, operation]),
    ),
  )
  for (const guide of developerWalkthroughs) {
    for (const step of guide.steps) {
      if (!step.operation) continue
      const operation = operations.get(step.operation)
      expect(operation, `${guide.id}: ${step.operation}`).toBeDefined()
      for (const name of Object.keys(step.query ?? {})) {
        expect(
          operation.parameters?.some(
            (parameter) => parameter.in === 'query' && parameter.name === name,
          ),
          `${step.operation}: ${name}`,
        ).toBe(true)
      }
    }
  }
})

test('recovers from a failed guide contract and explains an unavailable operation', async ({
  page,
}) => {
  // Loading failures cannot leave an enabled copy action or a fabricated fallback request.
  const schema = await (await page.request.get('/api/openapi.json')).json()
  let release
  const paused = new Promise((resolve) => {
    release = resolve
  })
  let first = true
  await page.route('**/api/**', async (route) => {
    const path = new URL(route.request().url()).pathname
    if (path === '/api/openapi.json') {
      if (first) {
        first = false
        await paused
        return route.fulfill({ status: 503 })
      }
      return route.fulfill({ json: schema })
    }
    if (path === '/api/auth/session')
      return route.fulfill({
        json: { id: 7, username: 'alex', role: 'admin', roles_and_responsibilities: [] },
      })
    return route.fulfill({ json: [] })
  })
  await privateAccessMode(page)
  await page.goto('/#developer-portal?section=guides&guide=asset-ownership')
  await expect(page.getByRole('status')).toContainText('Loading the API contract')
  await expect(page.getByRole('button', { name: 'Copy cURL request' })).toBeDisabled()
  release()
  await expect(page.getByRole('alert')).toContainText('could not be loaded')
  await page.screenshot({ path: `${directory}/contract-error.png`, fullPage: true })
  await page.getByRole('button', { name: 'Retry', exact: true }).click()
  await expect(page.getByRole('button', { name: 'Copy cURL request' })).toBeEnabled()
  delete schema.paths['/application/assets']
  await page.reload()
  await expect(page.getByRole('status')).toContainText('unavailable in this deployment')
  await expect(page.getByRole('button', { name: 'Copy cURL request' })).toBeDisabled()
})
