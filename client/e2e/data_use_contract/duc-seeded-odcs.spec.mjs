import { expect, test } from '@playwright/test'
import { createHash } from 'node:crypto'
import { readFileSync } from 'node:fs'
import { readFile } from 'node:fs/promises'

// This suite reads the real seeded catalogue; it never intercepts API responses or manufactures contracts.
const manifestPath = process.env.ODCS_SEED_BROWSER_MANIFEST
const manifest = manifestPath ? JSON.parse(readFileSync(manifestPath, 'utf8')) : null
test.skip(
  !manifest,
  'Requires the isolated marketplace_test seed and its non-secret revision manifest.',
)
const headers = { 'X-Marketplace-CSRF': '1' }
const scenarios = [
  'single-standard-a',
  'exclude-table',
  'multi-independent',
  'multi-restricted',
  'multiple-addendums',
  'pending-owner',
  'pending-amendment',
  'owner-rejected',
]
const digest = (value) => createHash('sha256').update(value, 'utf8').digest('hex')

async function downloadYaml(page, viewer) {
  // Compare downloaded bytes with database-captured digests, independently of the API projection.
  const pending = page.waitForEvent('download')
  await viewer.getByRole('button', { name: 'Download .yaml', exact: true }).click()
  return readFile(await (await pending).path(), 'utf8')
}

for (const mode of [
  { name: 'desktop-light', viewport: { width: 1440, height: 900 }, theme: 'light' },
  { name: 'mobile-dark', viewport: { width: 390, height: 844 }, theme: 'dark' },
]) {
  for (const key of scenarios) {
    test(`${key}: stored lifecycle and YAML, ${mode.name}`, async ({ page }) => {
      await page.setViewportSize(mode.viewport)
      const seeded = manifest.scenarios.find((scenario) => scenario.key === key)
      expect(seeded).toBeTruthy()
      const errors = []
      page.on('pageerror', (error) => errors.push(error.message))
      page.on('console', (message) => {
        if (message.type() === 'error') errors.push(message.text())
      })
      page.on('response', (response) => {
        if (response.url().includes('/api/') && response.status() >= 400)
          errors.push(`${response.status()} ${new URL(response.url()).pathname}`)
      })
      // Existing development governance accounts are used; no generated Administrator credential is persisted.
      const login = await page.request.post('/api/auth/login', {
        headers,
        data: { username: seeded.requester_username, password: 'fixture-password' },
      })
      expect(login.status()).toBe(200)
      const path = `/api/data-use-contracts/${seeded.id}`
      const details = await (await page.request.get(path)).json()
      const currentResponse = await page.request.get(
        `${path}/revisions/current?include_document=true`,
      )
      expect(currentResponse.status()).toBe(200)
      const current = await currentResponse.json()
      expect(details.status).toBe(seeded.status)
      expect(details.current_revision_id).toBe(seeded.current_revision_id)
      expect(details.effective_revision_id).toBe(seeded.effective_revision_id)
      expect(details.implemented_revision_id).toBeNull()
      expect(current.validation_status).toBe('valid')
      expect(digest(current.odcs_yaml)).toBe(seeded.revisions.at(-1).yaml_sha256)

      await page.goto('/#data-use-contracts')
      await expect(
        page.getByRole('heading', { name: 'Data use contracts', exact: true }),
      ).toBeVisible()
      await page.goto(`/#data-use-contracts/${seeded.id}`)
      await expect(
        page.getByRole('heading', {
          name: `DUC-${String(seeded.id).padStart(4, '0')}`,
          exact: true,
        }),
      ).toBeVisible()
      await page.getByRole('link', { name: 'View contract scope', exact: true }).click()
      await page.evaluate((theme) => {
        document.documentElement.dataset.theme = theme
      }, mode.theme)
      await expect(page.getByLabel('Selected ODCS revision')).toHaveValue(String(current.id))
      await expect(page.locator('.product-schema-card')).toHaveCount(details.data_products.length)
      const projection = page.locator('.projection-summary')
      await expect(projection).toContainText(
        `${current.policies.columns.filter((c) => c.action === 'exclude').length} excluded`,
      )
      await expect(projection).toContainText(
        `${current.policies.columns.filter((c) => c.action === 'mask').length} masked`,
      )
      for (const table of current.bindings)
        await expect(
          page.locator('.table-source-uri').filter({ hasText: table.canonical_location }).first(),
        ).toBeVisible()
      if (current.policies.row_filters.length)
        await expect(page.getByText('Row filter active', { exact: false }).first()).toBeVisible()
      if (seeded.effective_revision_id)
        await expect(page.getByLabel('Approved contract specification')).toBeVisible()
      if (key === 'pending-amendment')
        await expect(
          page.getByText('Approved specification retained', { exact: true }),
        ).toBeVisible()
      await page.screenshot({
        path: `test-results/odcs-seed-${key}-${mode.name}-workspace.png`,
        fullPage: true,
      })

      await page.getByRole('button', { name: 'View as ODCS', exact: true }).click()
      const viewer = page.getByRole('dialog', { name: 'Open Data Contract · YAML', exact: true })
      await expect(viewer.getByLabel('Complete read-only ODCS YAML')).toContainText(
        'apiVersion: v3.2.0',
      )
      expect(digest(await downloadYaml(page, viewer))).toBe(seeded.revisions.at(-1).yaml_sha256)
      await page.screenshot({ path: `test-results/odcs-seed-${key}-${mode.name}-yaml.png` })
      // The original Include request remains independently downloadable after every owner decision.
      await viewer.getByLabel('YAML revision').selectOption(String(seeded.revisions[0].id))
      await expect(viewer.getByLabel('Complete read-only ODCS YAML')).toContainText(
        'status: proposed',
      )
      const originalYaml = await downloadYaml(page, viewer)
      expect(digest(originalYaml)).toBe(seeded.revisions[0].yaml_sha256)
      await page.keyboard.press('Escape')
      await expect(viewer).not.toBeVisible()
      await page.getByLabel('Selected ODCS revision').selectOption(String(seeded.revisions[0].id))
      await expect(page.getByText('Historical snapshot · read only', { exact: true })).toBeVisible()
      await expect(page.getByRole('button', { name: 'Save addendum', exact: true })).toHaveCount(0)

      await page.getByRole('link', { name: 'Revisions', exact: true }).click()
      await expect(
        page.getByRole('heading', { name: 'Immutable revision history', exact: true }),
      ).toBeVisible()
      await page.getByRole('button', { name: new RegExp(`^R${current.revision_number} ·`) }).click()
      await viewer.getByRole('button', { name: 'Changes', exact: true }).click()
      await viewer.getByLabel('Base revision').selectOption(String(seeded.revisions[0].id))
      await viewer.getByLabel('Target revision').selectOption(String(current.id))
      // Persisted artifacts can be identical for lifecycle-only revisions; do not invent a textual change.
      if (current.odcs_yaml.replace(/\r\n?/g, '\n') === originalYaml.replace(/\r\n?/g, '\n'))
        await expect(viewer).toContainText('No YAML changes between')
      else await expect(viewer.locator('.contract-change-summary')).toBeVisible()
      await page.screenshot({
        path: `test-results/odcs-seed-${key}-${mode.name}-revisions.png`,
        fullPage: true,
      })
      expect(
        await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1),
      ).toBeTruthy()
      expect(errors).toEqual([])
    })
  }
}
