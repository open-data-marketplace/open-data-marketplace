import { expect, test } from '@playwright/test'
import { mkdir, readFile } from 'node:fs/promises'
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'

const manifestPath = process.env.DATA_PRODUCT_PUBLICATION_FIXTURES
const fixtures = manifestPath ? JSON.parse(readFileSync(manifestPath, 'utf8')) : null
const screenshots = fileURLToPath(
  new URL('../../test-results/product-publication/', import.meta.url),
)
test.skip(!manifestPath, 'Requires a separately seeded isolated real-API application database.')

test.beforeEach(async ({ page, baseURL }) => {
  expect(baseURL).toBe('http://127.0.0.1:8074')
  expect(fixtures.schema).toMatch(/_test$/)
  const response = await page.request.post('/api/auth/login', {
    data: fixtures.users.publisher,
    headers: { 'X-Marketplace-CSRF': '1' },
  })
  expect(response.status()).toBe(200)
})

async function openProduct(page, id) {
  await page.goto(`/#products/${id}`)
  await expect(page.locator('.publication-card dl')).toBeVisible()
}
async function capture(page, name) {
  await mkdir(screenshots, { recursive: true })
  await page.screenshot({ path: `${screenshots}/${name}.png`, fullPage: false })
}

for (const [name, width, height, theme] of [
  ['desktop-light', 1536, 1024, 'light'],
  ['desktop-wide-light', 1920, 1080, 'light'],
  ['desktop-dark', 1440, 900, 'dark'],
  ['tablet-light', 900, 1100, 'light'],
  ['mobile-dark', 390, 844, 'dark'],
]) {
  test(`real publication detail and viewer: ${name}`, async ({ page }) => {
    const errors = []
    page.on('pageerror', (error) => errors.push(error.message))
    await page.setViewportSize({ width, height })
    await openProduct(page, fixtures.products.steward_v2)
    await page.evaluate((value) => {
      document.documentElement.dataset.theme = value
    }, theme)
    const detail = await (
      await page.request.get(
        `/api/data-products/${fixtures.products.steward_v2}/publication-detail`,
      )
    ).json()
    await expect(page.locator('.product-version-badge')).toHaveText(
      `v${detail.current_release.version}`,
    )
    await expect(page.locator('.data-product-publication-badges')).toContainText(
      'Steward-published',
    )
    await expect(page.locator('.data-assets-table__shared').first()).toContainText('Shared with v1')
    await expect(page.getByRole('navigation', { name: 'Major versions' })).toContainText('Viewing')
    await expect(page.getByRole('navigation', { name: 'Major versions' })).toContainText(
      'Latest major',
    )
    const geometry = await page.evaluate(() => {
      const hero = document.querySelector('.data-product-hero').getBoundingClientRect()
      const main = document.querySelector('.data-product-main').getBoundingClientRect()
      const sidebar = document.querySelector('.data-product-sidebar').getBoundingClientRect()
      return {
        overflow: document.documentElement.scrollWidth > innerWidth + 1,
        heroHeight: hero.height,
        ratio: main.width / sidebar.width,
      }
    })
    expect(geometry.overflow).toBe(false)
    if (width > 1100) {
      expect(geometry.ratio).toBeGreaterThan(2)
      expect(geometry.heroHeight).toBeLessThan(250)
    }
    await capture(page, `detail-${name}`)
    const trigger = page.getByRole('button', { name: 'View contract', exact: true })
    await trigger.click()
    const dialog = page.getByRole('dialog', { name: 'Data product contract', exact: true })
    await expect(dialog.getByLabel('Complete read-only ODPS YAML')).toBeVisible()
    await expect(dialog).toContainText('Generated from the published release')
    await expect(dialog).toContainText('New major release')
    const modal = await dialog.boundingBox()
    expect(modal.x).toBeGreaterThanOrEqual(0)
    expect(modal.width).toBeLessThanOrEqual(width)
    await capture(page, `viewer-${name}`)
    await dialog.getByRole('button', { name: 'Expand contract viewer' }).click()
    await expect(dialog.getByRole('button', { name: 'Restore contract viewer' })).toHaveAttribute(
      'aria-pressed',
      'true',
    )
    await page.keyboard.press('Escape')
    await expect(dialog).toHaveCount(0)
    await expect(trigger).toBeFocused()
    expect(errors).toEqual([])
  })
}

test('original YAML bytes, selected history, section locations and keyboard containment', async ({
  page,
  context,
}) => {
  await context.grantPermissions(['clipboard-read', 'clipboard-write'])
  await openProduct(page, fixtures.products.engineering)
  await expect(page.locator('.data-product-publication-badges')).toContainText(
    'Engineering-published',
  )
  await page.getByRole('button', { name: 'View contract', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Data product contract', exact: true })
  await expect(dialog.getByRole('button', { name: 'Copy YAML' })).toBeEnabled()
  const api = await (
    await page.request.get(
      `/api/data-products/${fixtures.products.engineering}/releases/1.0.0/yaml`,
    )
  ).json()
  expect(api.yaml_text).toBe(fixtures.original_yaml)
  await dialog.getByRole('button', { name: 'Copy YAML' }).click()
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(fixtures.original_yaml)
  const downloadPromise = page.waitForEvent('download')
  await dialog.getByRole('button', { name: 'Download .yaml' }).click()
  const download = await downloadPromise
  expect(download.suggestedFilename()).toBe(api.filename)
  expect(
    (await readFile(await download.path())).equals(Buffer.from(fixtures.original_yaml, 'utf8')),
  ).toBe(true)
  for (const section of api.sections) {
    await dialog
      .getByRole('navigation', { name: 'Declaration contents' })
      .getByRole('button', { name: section.label, exact: true })
      .click()
    const bounds = await dialog.locator(`[data-line="${section.line}"]`).boundingBox()
    const editor = await dialog.getByLabel('Complete read-only ODPS YAML').boundingBox()
    expect(bounds.y + bounds.height).toBeGreaterThanOrEqual(editor.y)
    expect(bounds.y).toBeLessThan(editor.y + editor.height)
  }
  await capture(page, 'viewer-original-yaml')
  const close = dialog.getByRole('button', { name: 'Close', exact: true })
  await close.focus()
  await page.keyboard.press('Tab')
  expect(await dialog.evaluate((element) => element.contains(document.activeElement))).toBe(true)
  await page.keyboard.press('Escape')
  await openProduct(page, fixtures.products.steward_v1)
  const current = await page.locator('.product-version-badge').textContent()
  await page.getByRole('tab', { name: 'Releases', exact: true }).click()
  await expect(page.locator('.product-release-history tbody tr')).toHaveCount(3)
  const versions = await page.locator('.product-release-history tbody strong').allTextContents()
  expect(versions).toEqual(['v1.1.0', 'v1.0.1', 'v1.0.0'])
  await page.getByRole('button', { name: 'View contract', exact: true }).click()
  await page.getByLabel('Published release').selectOption('1.0.0')
  await expect(page.getByRole('button', { name: 'Copy YAML' })).toBeEnabled()
  const older = await (
    await page.request.get(`/api/data-products/${fixtures.products.steward_v1}/releases/1.0.0/yaml`)
  ).json()
  await page.getByRole('button', { name: 'Copy YAML' }).click()
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(older.yaml_text)
  await page.keyboard.press('Escape')
  await expect(page.locator('.product-version-badge')).toHaveText(current)
  await page.getByRole('tab', { name: 'Data use contracts', exact: true }).click()
  await expect(page.locator('#product-panel-data-use-contracts')).toContainText('Contract')
})

test('family boundaries, target-only exposure and fresh-approval major proposal preserve contracts', async ({
  page,
}) => {
  const v1 = fixtures.products.steward_v1
  const v2 = fixtures.products.steward_v2
  const contractBefore = await (
    await page.request.get(`/api/data-use-contracts/${fixtures.contract_id}`)
  ).json()
  const v1Assets = await (
    await page.request.get(`/api/data-products/${v1}/assets?limit=100`)
  ).json()
  const v2Assets = await (
    await page.request.get(`/api/data-products/${v2}/assets?limit=100`)
  ).json()
  expect(v1Assets.items.some((item) => item.asset.id === fixtures.assets.v1_only_table)).toBe(true)
  expect(v2Assets.items.some((item) => item.asset.id === fixtures.assets.v1_only_table)).toBe(false)
  const conflict = await page.request.post(
    `/api/data-products/${fixtures.products.unpublished}/assets`,
    {
      data: { asset_id: fixtures.assets.shared_table },
      headers: { 'X-Marketplace-CSRF': '1' },
    },
  )
  expect(conflict.status()).toBe(409)
  expect(JSON.stringify(await conflict.json())).toMatch(/famil/i)
  const blockedUnlink = await page.request.delete(
    `/api/data-products/${v2}/assets/${fixtures.assets.shared_table}`,
    { headers: { 'X-Marketplace-CSRF': '1' } },
  )
  expect(blockedUnlink.status()).toBe(409)
  await openProduct(page, v2)
  await page.getByRole('button', { name: 'Actions', exact: true }).click()
  await page.getByRole('menuitem', { name: 'Create new major version' }).click()
  const proposalDialog = page.getByRole('dialog', { name: 'Create new major version', exact: true })
  await expect(proposalDialog.getByRole('button', { name: 'Validate publication' })).toBeEnabled()
  await proposalDialog.getByRole('button', { name: 'Validate publication' }).click()
  await expect(proposalDialog.getByRole('heading', { name: 'Publication preview' })).toBeVisible()
  await proposalDialog.getByRole('checkbox').check()
  await proposalDialog.getByRole('button', { name: 'Prepare major proposal' }).click()
  await expect(proposalDialog).toHaveCount(0)
  await expect(page.locator('.publication-card dl')).toBeVisible()
  const proposedId = Number(page.url().split('/').at(-1))
  const proposed = await (await page.request.get(`/api/data-products/${proposedId}`)).json()
  const predecessor = await (await page.request.get(`/api/data-products/${v2}`)).json()
  expect(proposed.family_id).toBe(predecessor.family_id)
  expect(proposed.predecessor_id).toBe(v2)
  expect(proposed.ownership_acknowledged).toBe(false)
  expect(proposed.certification_status).toBe(false)
  expect(proposed.current_published_version).toBeNull()
  expect(proposed.status).toBe('build')
  await expect(page.getByRole('button', { name: 'View contract', exact: true })).toBeDisabled()
  expect(
    (await (await page.request.get(`/api/data-products/${v1}/assets?limit=100`)).json()).items.map(
      (item) => item.asset.id,
    ),
  ).toEqual(v1Assets.items.map((item) => item.asset.id))
  expect(
    await (await page.request.get(`/api/data-use-contracts/${fixtures.contract_id}`)).json(),
  ).toEqual(contractBefore)
  await page.goto(`/#assets/${fixtures.assets.shared_table}`)
  await expect(page.getByRole('heading', { name: 'Data products', exact: true })).toBeVisible()
  await expect(page.locator('.asset-detail-product-card')).toContainText('v1')
  await expect(page.locator('.asset-detail-product-card')).toContainText('v2')
})

test('unpublished, retryable unavailable and read-only publisher permission states', async ({
  page,
}) => {
  await openProduct(page, fixtures.products.unpublished)
  await expect(page.locator('.publication-method-badge').first()).toHaveText('Created via UI')
  const working = await (
    await page.request.get(`/api/data-products/${fixtures.products.unpublished}`)
  ).json()
  expect(working.status).toBe('build')
  expect(working.current_published_version).toBeNull()
  await expect(page.locator('.product-version-badge')).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'View contract', exact: true })).toBeDisabled()
  await capture(page, 'detail-unpublished')
  let requests = 0
  await page.route(
    `**/api/data-products/${fixtures.products.steward_v2}/publication-detail`,
    async (route) => {
      if (++requests === 1)
        return route.fulfill({
          status: 503,
          json: { detail: 'Synthetic publication read failure.' },
        })
      return route.continue()
    },
  )
  await page.goto(`/#products/${fixtures.products.steward_v2}`)
  await expect(page.getByRole('button', { name: 'Retry publication details' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'View contract', exact: true })).toBeDisabled()
  await page.getByRole('button', { name: 'Retry publication details' }).click()
  await expect(page.getByRole('button', { name: 'View contract', exact: true })).toBeEnabled()
  await page.request.post('/api/auth/login', {
    data: fixtures.users.reader,
    headers: { 'X-Marketplace-CSRF': '1' },
  })
  await page.reload()
  await openProduct(page, fixtures.products.steward_v2)
  await page.getByRole('button', { name: 'Actions', exact: true }).click()
  await expect(page.getByRole('menuitem', { name: 'Publish a release' })).toHaveCount(0)
  const denied = await page.request.post(
    `/api/data-products/${fixtures.products.steward_v2}/ui-publications/validate`,
    { data: { version: '2.0.1' }, headers: { 'X-Marketplace-CSRF': '1' } },
  )
  expect(denied.status()).toBe(403)
})

test('existing discussion, quality, favorites, ownership and issue actions remain usable', async ({
  page,
}) => {
  await openProduct(page, fixtures.products.steward_v2)
  await page
    .getByRole('navigation', { name: 'Major versions' })
    .getByRole('link', { name: 'v1', exact: true })
    .click()
  await expect(page).toHaveURL(new RegExp(`#products/${fixtures.products.steward_v1}$`))
  await expect(page.locator('.product-version-badge')).toHaveText('v1.1.0')
  await page
    .getByRole('navigation', { name: 'Major versions' })
    .getByRole('link', { name: /^v2/ })
    .click()
  await expect(page.locator('.publication-card dl')).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Ownership', exact: true })).toBeVisible()
  await mkdir(screenshots, { recursive: true })
  await page
    .locator('.publication-card')
    .screenshot({ path: `${screenshots}/publication-card.png` })

  const comments = page.getByRole('region', { name: 'Comments', exact: true })
  await comments.getByRole('button', { name: 'Add comment' }).click()
  const draft = comments.locator('textarea')
  await draft.fill('Keep this unsaved publication question.')
  await comments.getByRole('button', { name: 'Cancel', exact: true }).click()
  const discard = page.getByRole('dialog', { name: 'Discard unsaved changes?' })
  await expect(discard).toBeVisible()
  await discard.getByRole('button', { name: 'Continue editing' }).click()
  await expect(draft).toHaveValue('Keep this unsaved publication question.')
  await comments.getByRole('button', { name: 'Cancel', exact: true }).click()
  await discard.getByRole('button', { name: 'Discard changes' }).click()
  await expect(comments.locator('textarea')).toHaveCount(0)
  await comments.getByRole('button', { name: 'Add comment' }).click()
  await comments.locator('textarea').fill('Publication detail preserves the discussion workflow.')
  await comments.locator('button[type="submit"]').click()
  await expect(comments).toContainText('Publication detail preserves the discussion workflow.')
  await expect(comments.locator('textarea')).toHaveCount(0)

  await page.getByRole('button', { name: 'View quality details' }).click()
  const quality = page.getByRole('dialog', { name: 'Data quality details', exact: true })
  await expect(quality).toBeVisible()
  await expect(quality).toContainText('Not assessed')
  await quality.getByRole('button', { name: 'Close quality details' }).click()
  await page.getByRole('button', { name: 'Actions', exact: true }).click()
  const favorite = page.locator('.favorite-button')
  const original = await favorite.getAttribute('aria-checked')
  await favorite.click()
  if (!(await favorite.isVisible()))
    await page.getByRole('button', { name: 'Actions', exact: true }).click()
  await expect(favorite).toHaveAttribute('aria-checked', original === 'true' ? 'false' : 'true')
  await favorite.click()
  if (!(await favorite.isVisible()))
    await page.getByRole('button', { name: 'Actions', exact: true }).click()
  await expect(favorite).toHaveAttribute('aria-checked', original)
  await page.getByRole('menuitem', { name: 'Report an issue' }).click()
  const issue = page
    .getByRole('dialog')
    .filter({ has: page.getByRole('heading', { name: /Report/i }) })
  await expect(issue).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(issue).not.toBeVisible()
})
