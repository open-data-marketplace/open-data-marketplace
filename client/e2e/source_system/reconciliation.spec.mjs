import { test, expect } from '../fixtures/browser.mjs'
import { sourceScanHistoryFixture } from '../fixtures/sourceScanHistory.mjs'

const source = '/#admin/technical-metadata/source-systems/42'
const endpoint = '**/api/source-systems/42/reconciliation'
const findings = [
  {
    asset_id: 1,
    kind: 'view',
    path: ['finance_prod', 'reporting', 'monthly_totals'],
    status: 'not_seen',
    last_seen_at: '2026-11-29T09:14:00Z',
    scan_ids: [3, 2, 1],
  },
  {
    asset_id: 2,
    kind: 'table',
    path: ['finance_prod', 'core', 'legacy_rates'],
    status: 'confirmed_missing',
    last_seen_at: '2026-11-26T09:11:00Z',
    scan_ids: [],
  },
  {
    asset_id: 3,
    kind: 'catalog',
    path: ['risk_prod'],
    status: 'access_denied',
    last_seen_at: '2026-11-28T09:12:00Z',
    scan_ids: [3],
  },
]

// Exercise the real Source System route with deterministic scan findings.
for (const theme of ['light', 'dark']) {
  for (const width of [1440, 390]) {
    test(`reconciliation drill-down at ${width} in ${theme}`, async ({ page }, testInfo) => {
      await sourceScanHistoryFixture(page)
      await page.setViewportSize({ width, height: width === 390 ? 844 : 900 })
      await page.emulateMedia({ colorScheme: theme })
      await page.addInitScript(() => localStorage.removeItem('marketplace-appearance'))
      await page.route(endpoint, (route) =>
        route.fulfill({ json: { evidence_available: true, findings } }),
      )
      await page.goto(source)
      await page.getByRole('link', { name: 'Reconciliation' }).click()
      const workspace = page.getByRole('region', { name: 'Reconciliation', exact: true })
      await expect(page.locator('html')).toHaveAttribute('data-theme', theme)
      await expect(workspace.getByText('monthly_totals')).toBeVisible()
      await expect(workspace.getByText('Unseen in 3 comparable scans')).toBeVisible()
      await expect(workspace.getByText('Confirmed missing', { exact: true })).toBeVisible()
      await expect(workspace.getByRole('button', { name: /Scan metadata|Delete/ })).toHaveCount(0)
      expect(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth)).toBe(
        false,
      )
      await page.screenshot({ path: testInfo.outputPath('reconciliation.png'), fullPage: true })

      const schema = workspace.getByRole('button', { name: 'reporting' })
      await schema.focus()
      await expect(schema).toBeFocused()
      await schema.press('Enter')
      await expect(workspace.getByText('monthly_totals')).toHaveCount(0)
      await workspace.getByRole('searchbox').fill('risk')
      await expect(workspace.getByText('Schema listing denied')).toBeVisible()
      await workspace.getByRole('searchbox').fill('unmatched')
      await expect(workspace.getByText('No catalogs match your search.')).toBeVisible()
    })
  }
}

// Verify that unavailable evidence, an empty result and a failed GET have distinct explanations.
test('reconciliation loading, unavailable evidence and request failure', async ({ page }) => {
  await sourceScanHistoryFixture(page)
  let release
  const paused = new Promise((resolve) => {
    release = resolve
  })
  await page.route(endpoint, async (route) => {
    await paused
    await route.fulfill({ json: { evidence_available: false, findings: [] } })
  })
  await page.goto(`${source}/reconciliation`)
  await expect(page.getByText('Loading reconciliation findings…')).toBeVisible()
  release()
  await expect(page.getByText('No reconciliation findings to show.')).toBeVisible()
  await expect(page.getByText(/Recent scan evidence is unavailable/)).toBeVisible()
  await page.route(endpoint, (route) => route.fulfill({ status: 500, json: {} }))
  await page.reload()
  await expect(page.getByText('Could not load reconciliation findings.')).toBeVisible()
})

// The whole-Schema review shows affected releases before either decision can submit.
for (const mode of ['confirm_source_removal', 'retire_from_marketplace']) {
  for (const [width, theme] of [
    [1440, 'light'],
    [390, 'dark'],
  ]) {
    test(`reviews and records ${mode} for a Schema at ${width} in ${theme}`, async ({
      page,
    }, testInfo) => {
      await sourceScanHistoryFixture(page)
      await page.setViewportSize({
        width,
        height: 900,
      })
      await page.emulateMedia({ colorScheme: theme })
      let recorded
      const schema = {
        ...findings[0],
        asset_id: 4,
        kind: 'schema',
        path: ['finance_prod', 'reporting'],
      }
      await page.route(endpoint, (route) =>
        route.fulfill({ json: { evidence_available: true, findings: recorded ? [] : [schema] } }),
      )
      await page.route('**/reconciliation/4/impact', (route) =>
        route.fulfill({
          json: {
            path: schema.path,
            counts: { schema: 1, table: 12, view: 4, column: 29 },
            products: [
              { id: 8, name: 'Finance Reporting', version: '1.0.0', promised_output: true },
            ],
            can_confirm_removal: true,
            token: 'a'.repeat(64),
          },
        }),
      )
      await page.route('**/reconciliation/4/decision', (route) => {
        recorded = route.request().postDataJSON()
        return route.fulfill({ status: 204 })
      })
      await page.goto(`${source}/reconciliation`)
      const trigger = page.getByRole('button', { name: 'Review finding' })
      await trigger.click()
      const dialog = page.getByRole('dialog', { name: 'Review schema impact' })
      await expect(dialog.getByText('12 tables')).toBeVisible()
      await expect(dialog.getByText('Finance Reporting')).toBeVisible()
      await dialog.getByRole('button', { name: 'Cancel' }).click()
      await expect(trigger).toBeFocused()
      await trigger.press('Enter')
      const removal = mode === 'confirm_source_removal'
      const label = removal ? 'Confirm source removal' : 'Retire from Marketplace'
      await dialog.getByRole('radio', { name: label }).check()
      await expect(dialog.getByRole('button', { name: label })).toBeDisabled()
      if (removal)
        await dialog.getByRole('textbox').fill('Source owner confirmed deletion in CHG-01482.')
      else await dialog.getByRole('combobox').selectOption({ label: 'Access withdrawn' })
      await expect(
        dialog.getByText(removal ? 'Compatibility review' : 'Existing references retained'),
      ).toBeVisible()
      await page.screenshot({ path: testInfo.outputPath('schema-impact.png') })
      await dialog.getByRole('button', { name: label }).click()
      await expect(page.getByText('No reconciliation findings to show.')).toBeVisible()
      expect(recorded).toEqual({
        decision: mode,
        token: 'a'.repeat(64),
        evidence: removal ? 'Source owner confirmed deletion in CHG-01482.' : 'Access withdrawn',
      })
    })
  }
}

// A stale impact stays visible with its evidence while the administrator leaves to review again.
test('a stale Schema review cannot submit twice', async ({ page }) => {
  await sourceScanHistoryFixture(page)
  const schema = {
    ...findings[0],
    asset_id: 4,
    kind: 'schema',
    path: ['finance_prod', 'reporting'],
  }
  await page.route(endpoint, (route) =>
    route.fulfill({ json: { evidence_available: true, findings: [schema] } }),
  )
  let release
  const paused = new Promise((resolve) => {
    release = resolve
  })
  await page.route('**/reconciliation/4/impact', async (route) => {
    await paused
    await route.fulfill({
      json: {
        path: schema.path,
        counts: { schema: 1, table: 1 },
        products: [],
        can_confirm_removal: true,
        token: 'a'.repeat(64),
      },
    })
  })
  await page.route('**/reconciliation/4/decision', (route) =>
    route.fulfill({
      status: 409,
      json: { detail: 'The impact changed. Review the finding again' },
    }),
  )
  await page.goto(`${source}/reconciliation`)
  await page.getByRole('button', { name: 'Review finding' }).click()
  const dialog = page.getByRole('dialog', { name: 'Review schema impact' })
  await expect(dialog.getByRole('status')).toHaveText('Loading impact…')
  release()
  await expect(dialog.getByText('No published Data Products are affected.')).toBeVisible()
  await dialog.getByRole('radio', { name: 'Confirm source removal' }).check()
  const evidence = dialog.getByRole('textbox')
  await evidence.fill('Verified by the Source System owner')
  const confirm = dialog.getByRole('button', { name: 'Confirm source removal' })
  await confirm.click()
  await expect(dialog.getByRole('alert')).toHaveText('The impact changed. Review the finding again')
  await expect(evidence).toHaveValue('Verified by the Source System owner')
  await expect(confirm).toBeDisabled()
})
