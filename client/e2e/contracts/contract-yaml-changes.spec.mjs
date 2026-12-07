import { expect, test } from '../fixtures/browser.mjs'
import { mkdir, readFile } from 'node:fs/promises'
import { setupOdcs } from '../fixtures/duc-odcs.mjs'
import { uxCatalogue } from '../fixtures/ux-regression.mjs'
import { odcsYaml } from '../../src/services/odcsPresentation.ts'
import {
  publicationDetails,
  publicationProduct,
  currentSummary,
  yamlReceipt,
} from '../../src/components/data_product/publicationFixtures.ts'

const evidence = 'test-results/contract-yaml-changes'
async function capture(page, name) {
  // Deterministic evidence is kept apart from the supplied design references.
  await mkdir(evidence, { recursive: true })
  await page.screenshot({ path: `${evidence}/${name}.png`, animations: 'disabled' })
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  const dialog = await page.getByRole('dialog').boundingBox()
  expect(dialog.x).toBeGreaterThanOrEqual(0)
  expect(dialog.x + dialog.width).toBeLessThanOrEqual(page.viewportSize().width)
}
for (const [name, width, height, theme] of [
  ['desktop-light', 1536, 1024, 'light'],
  ['desktop-dark', 1440, 900, 'dark'],
  ['wide-light', 1920, 1080, 'light'],
  ['tablet-light', 900, 1100, 'light'],
  ['mobile-light', 390, 844, 'light'],
  ['mobile-dark', 390, 844, 'dark'],
]) {
  test(`DUC modal-only comparison ${name}`, async ({ page, context }) => {
    const errors = []
    page.on('pageerror', (error) => errors.push(error.message))
    const state = await setupOdcs(page)
    const initial = state.snapshots[0]
    const secondYaml = initial.odcs_yaml.replace(
      'Customer Profile and Claims Analytics',
      'Customer Data and Claims Analytics',
    )
    state.snapshots.push({
      ...structuredClone(initial),
      id: 2,
      revision_number: 2,
      parent_revision_id: 1,
      odcs_yaml: secondYaml,
      is_current: false,
    })
    const target = secondYaml
      .replace(
        'description: "Customer master data"',
        'description: "Governed customer master data"',
      )
      .replace('name: "gender"', 'name: "reported_gender"')
    state.snapshots.push({
      ...structuredClone(initial),
      id: 3,
      revision_number: 3,
      parent_revision_id: 2,
      odcs_yaml: target,
    })
    await page.setViewportSize({ width, height })
    await page.emulateMedia({ colorScheme: theme, reducedMotion: 'reduce' })
    await page.goto('/#data-use-contracts/42?section=data-contract')
    const route = page.url()
    const opener = page.getByRole('button', { name: 'View as ODCS', exact: true })
    await opener.click()
    const modal = page.getByRole('dialog', { name: 'Open Data Contract · YAML' })
    await expect(modal.getByLabel('Complete read-only ODCS YAML')).toBeVisible()
    await expect(modal.getByRole('button', { name: 'YAML', exact: true })).toHaveAttribute(
      'aria-pressed',
      'true',
    )
    await capture(page, `duc-${name}-yaml`)
    await modal.getByRole('button', { name: 'Changes', exact: true }).click()
    await expect(modal.getByLabel('Base revision')).toHaveValue('2')
    await expect(modal.getByLabel('Target revision')).toHaveValue('3')
    await expect(modal.locator('.contract-change-summary')).toContainText('2 changes')
    await expect(modal.locator('.contract-diff-token').first()).toBeVisible()
    await capture(page, `duc-${name}-changes`)
    await modal.getByRole('button', { name: 'Next change', exact: true }).click()
    await expect(modal.locator('.contract-change-navigation')).toContainText('2 of 2')
    await modal.getByRole('button', { name: 'Previous change', exact: true }).click()
    await modal
      .getByRole('button', { name: /Show \d+ unchanged lines/ })
      .first()
      .click()
    await modal.getByLabel('Search in changes').fill('reported_gender')
    await expect(modal.locator('.yaml-match')).toHaveCount(1)
    await modal.getByRole('button', { name: 'Next match', exact: true }).click()
    await context.grantPermissions(['clipboard-read', 'clipboard-write'])
    await modal.getByRole('button', { name: 'Copy YAML', exact: true }).click()
    expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(target)
    const pending = page.waitForEvent('download')
    await modal.getByRole('button', { name: 'Download .yaml', exact: true }).click()
    const file = await pending
    expect(await readFile(await file.path(), 'utf8')).toBe(target)
    expect(file.suggestedFilename()).toBe('DUC-0042-R3.yaml')
    await modal.getByLabel('Base revision').selectOption('1')
    await expect(modal.locator('.contract-change-summary')).toContainText('3 changes')
    await modal.getByRole('button', { name: 'YAML', exact: true }).click()
    await expect(modal.getByLabel('YAML revision')).toHaveValue('3')
    await expect(modal.getByLabel('Search within YAML')).toHaveValue('reported_gender')
    expect(page.url()).toBe(route)
    await modal.getByRole('button', { name: 'Close', exact: true }).click()
    await expect(opener).toBeFocused()
    await expect(page.locator('.approved-banner, .full-comparison')).toHaveCount(0)
    expect(page.url()).toBe(route)
    expect(errors).toEqual([])
  })
  test(`Data Product release comparison ${name}`, async ({ page }) => {
    await uxCatalogue(page)
    await page.emulateMedia({ colorScheme: theme, reducedMotion: 'reduce' })
    await page.setViewportSize({ width, height })
    await page.route('**/api/data-products/1', (route) =>
      route.fulfill({ json: { ...publicationProduct, id: 1 } }),
    )
    await page.route('**/api/data-products/1/publication-detail', (route) =>
      route.fulfill({ json: { ...publicationDetails, data_product_id: 1 } }),
    )
    await page.route('**/api/data-products/1/release-summaries?*', (route) =>
      route.fulfill({
        json: {
          items: [currentSummary, { ...currentSummary, id: 11, version: '1.0.0' }],
          total: 2,
          offset: 0,
          limit: 20,
        },
      }),
    )
    const common = Array.from({ length: 25 }, (_, index) => `  property_${index}: retained`).join(
      '\n',
    )
    await page.route('**/api/data-products/1/releases/*/yaml', (route) => {
      const version = route.request().url().includes('/1.1.0/') ? '1.1.0' : '1.0.0'
      const value = version === '1.1.0' ? 'new' : 'old'
      return route.fulfill({
        json: yamlReceipt(version, `name: ${value}\n${common}\nowner: ${value}\n`),
      })
    })
    await page.goto('/#products/1')
    await page.getByRole('button', { name: 'View contract', exact: true }).click()
    const modal = page.getByRole('dialog', { name: 'Data product contract', exact: true })
    await expect(modal.getByLabel('Complete read-only ODPS YAML')).toBeVisible()
    await modal.getByRole('button', { name: 'Changes', exact: true }).click()
    await expect(modal.getByLabel('Base release')).toHaveValue('1.0.0')
    await expect(modal.locator('.contract-change-summary')).toContainText('2 changes')
    await capture(page, `product-${name}-changes`)
    await modal.getByRole('button', { name: 'Expand contract viewer' }).click()
    await expect(modal.getByRole('button', { name: 'Restore contract viewer' })).toHaveAttribute(
      'aria-pressed',
      'true',
    )
    await modal.getByRole('button', { name: 'Next change' }).click()
    await expect(modal.locator('.contract-change-navigation')).toContainText('2 of 2')
    await page.keyboard.press('Escape')
    await expect(page.getByRole('button', { name: 'View contract', exact: true })).toBeFocused()
  })
}

for (const width of [1536, 390]) {
  for (const theme of ['light', 'dark']) {
    test(`DUC legacy access derived comparison ${width} ${theme}`, async ({ page, context }) => {
      // Legacy policy evidence supplies the missing baseline; exact artifacts remain available for audit and export.
      const state = await setupOdcs(page)
      const initial = state.snapshots[0]
      const target = structuredClone(initial)
      target.id = 2
      target.revision_number = 2
      target.parent_revision_id = 1
      target.odcs_document.version = '2'
      for (const column of target.policies.columns.slice(0, 2)) {
        column.action = 'exclude'
        column.reason = 'Sensitive data. Not needed'
      }
      const scope = target.odcs_document.customProperties[0].value
      scope.policies = target.policies
      scope.effective_access = target.bindings.map((table) => ({
        data_product_id: table.data_product_id,
        table_asset_id: table.table_asset_id,
        column_asset_ids: target.policies.columns
          .filter(
            (column) =>
              column.data_product_id === table.data_product_id &&
              column.table_asset_id === table.table_asset_id &&
              column.action !== 'exclude',
          )
          .map((column) => column.column_asset_id),
      }))
      target.odcs_yaml = odcsYaml(target.odcs_document)
      state.snapshots.push(target)
      await page.setViewportSize({ width, height: width === 390 ? 844 : 1024 })
      await page.emulateMedia({ colorScheme: theme, reducedMotion: 'reduce' })
      await page.goto('/#data-use-contracts/42?section=data-contract')
      await page.getByRole('button', { name: 'View as ODCS', exact: true }).click()
      const modal = page.getByRole('dialog', { name: 'Open Data Contract · YAML' })
      await modal.getByRole('button', { name: 'Changes', exact: true }).click()
      await expect(modal.getByText('Derived comparison:', { exact: false })).toBeVisible()
      const summary = modal.locator('.contract-change-summary')
      await expect(summary).toContainText('+5 additions')
      await expect(summary).toContainText('−7 removals')
      await capture(page, `duc-derived-${width}-${theme}`)
      await modal.getByRole('button', { name: 'Compare exact stored YAML', exact: true }).click()
      await expect(summary).toContainText('+64 additions')
      await expect(summary).toContainText('−5 removals')
      await modal.getByRole('button', { name: 'Use derived comparison', exact: true }).click()
      await expect(summary).toContainText('−7 removals')
      await context.grantPermissions(['clipboard-read', 'clipboard-write'])
      await modal.getByRole('button', { name: 'Copy YAML', exact: true }).click()
      expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(target.odcs_yaml)
      const pending = page.waitForEvent('download')
      await modal.getByRole('button', { name: 'Download .yaml', exact: true }).click()
      const file = await pending
      expect(await readFile(await file.path(), 'utf8')).toBe(target.odcs_yaml)
      await modal.getByRole('button', { name: 'YAML', exact: true }).click()
      await expect(modal.getByText('Derived comparison:', { exact: false })).toHaveCount(0)
      await expect(modal.getByLabel('Complete read-only ODCS YAML')).toBeVisible()
    })
    test(`DUC sparse changes in a large contract ${width} ${theme}`, async ({ page }) => {
      // Distant policy and revision edits must not present the retained Asset schema as a wholesale rewrite.
      const state = await setupOdcs(page)
      const initial = state.snapshots[0]
      const policies = [1630, 1636]
        .map(
          (id) =>
            `      - action: include\n        column_asset_id: ${id}\n        reason: Requested by the consumer`,
        )
        .join('\n')
      const schema = Array.from(
        { length: 1000 },
        (_, index) => `  - id: column-${index}\n    name: column_${index}\n    logicalType: string`,
      ).join('\n')
      const before = `customProperties:\n- property: contractScope\n  value:\n    policies:\n      columns:\n${policies}\nschema:\n${schema}\nversion: '1'\n`
      const access = Array.from({ length: 90 }, (_, index) => `    - ${index}`).join('\n')
      const after = before
        .replace('    policies:', `    effective_access:\n${access}\n    policies:`)
        .replaceAll('action: include', 'action: exclude')
        .replaceAll('Requested by the consumer', 'Sensitive data. Not needed')
        .replace("version: '1'", "version: '2'")
      initial.odcs_yaml = before
      state.snapshots.push({
        ...structuredClone(initial),
        id: 2,
        revision_number: 2,
        parent_revision_id: 1,
        odcs_yaml: after,
      })
      await page.setViewportSize({ width, height: width === 390 ? 844 : 1024 })
      await page.emulateMedia({ colorScheme: theme, reducedMotion: 'reduce' })
      await page.goto('/#data-use-contracts/42?section=data-contract')
      await page.getByRole('button', { name: 'View as ODCS', exact: true }).click()
      const modal = page.getByRole('dialog', { name: 'Open Data Contract · YAML' })
      await modal.getByRole('button', { name: 'Changes', exact: true }).click()
      const summary = modal.locator('.contract-change-summary')
      await expect(summary).toContainText('+96 additions')
      await expect(summary).toContainText('−5 removals')
      await expect(modal.getByText('Large rewrite:', { exact: false })).toHaveCount(0)
      await capture(page, `duc-sparse-${width}-${theme}`)
      await modal.getByRole('button', { name: 'Next change', exact: true }).click()
      await modal.getByLabel('Search in changes').fill("version: '2'")
      await expect(modal.locator('.yaml-match')).toHaveCount(1)
      await modal.getByRole('button', { name: 'Next match', exact: true }).click()
      await expect(modal.locator('.contract-diff-added').last()).toContainText("version: '2'")
    })
  }
}

for (const width of [1536, 390]) {
  test(`DUC comparison empty, loading, denied and identical states ${width}`, async ({ page }) => {
    // The same modal keeps the target export available while its independent base request fails and retries.
    const state = await setupOdcs(page)
    await page.setViewportSize({ width, height: width === 390 ? 844 : 1024 })
    await page.goto('/#data-use-contracts/42?section=data-contract')
    const opener = page.getByRole('button', { name: 'View as ODCS', exact: true })
    await opener.click()
    const modal = page.getByRole('dialog', { name: 'Open Data Contract · YAML' })
    await modal.getByRole('button', { name: 'Changes', exact: true }).click()
    await expect(modal).toContainText('No earlier persisted revision')
    await capture(page, `duc-${width}-single-revision`)
    await modal.getByRole('button', { name: 'Close', exact: true }).click()
    state.snapshots.push({
      ...structuredClone(state.snapshots[0]),
      id: 2,
      revision_number: 2,
      parent_revision_id: 1,
    })
    await page.reload()
    await opener.click()
    let release
    let denied = true
    await page.route('**/api/data-use-contracts/42/revisions/1?*', async (route) => {
      if (!denied) return route.fulfill({ json: state.snapshots[0] })
      await new Promise((resolve) => {
        release = resolve
      })
      await route.fulfill({ status: 403, json: { detail: 'Forbidden' } })
    })
    await modal.getByRole('button', { name: 'Changes', exact: true }).click()
    await expect(modal).toContainText('Loading comparison revisions')
    await capture(page, `duc-${width}-loading-base`)
    release()
    await expect(modal).toContainText('permission to read the base revision')
    await expect(modal.getByRole('button', { name: 'Copy YAML', exact: true })).toBeEnabled()
    await capture(page, `duc-${width}-denied-base`)
    denied = false
    await modal.getByRole('button', { name: 'Retry base revision', exact: true }).click()
    await expect(modal).toContainText('No YAML changes between Revision 1 and Revision 2')
    await capture(page, `duc-${width}-identical`)
  })
}
