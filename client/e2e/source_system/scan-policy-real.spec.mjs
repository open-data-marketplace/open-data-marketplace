import { test, expect } from '@playwright/test'
import { readFile, mkdir } from 'node:fs/promises'
import { continueSourceRegistration } from '../fixtures/source-settings.mjs'

// Opt in to explicitly authorized local-development writes. No fixtures replace API decisions.
test.skip(
  process.env.SCAN_POLICY_REAL !== '1',
  'Requires running local API, worker and Unity Catalog',
)
const evidence = process.env.E2E_ARTIFACT_DIR ?? '/tmp/scan-policy-ui'
test('configure, discover, map, review, publish and scan a real Unity Catalog source', async ({
  page,
}) => {
  test.setTimeout(240000)
  const credentials = JSON.parse(
    await readFile(process.env.SCAN_UI_ACCESS_FILE ?? '/tmp/scan-ui-access.json', 'utf8'),
  )
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  await mkdir(evidence, { recursive: true })
  expect(
    (
      await page.request.post('/api/auth/login', {
        headers: { 'X-Marketplace-CSRF': '1' },
        data: { username: credentials.username, password: credentials.password },
      })
    ).status(),
  ).toBe(200)
  const saveScreenshot = async (name) => {
    await page.evaluate(() => window.scrollTo(0, 0))
    await page.screenshot({
      path: `${evidence}/${name}.png`,
      fullPage: true,
      animations: 'disabled',
    })
  }
  await page.goto('/#admin/technical-metadata/source-systems')
  await page.getByRole('button', { name: 'New source system' }).first().click()
  await page.locator('#source-system-name').fill(`Local Unity Catalog · ${Date.now()}`)
  await page.locator('#source-system-code').fill(`unity_ui_${Date.now()}`)
  await page.locator('#source-system-type').click()
  await page.getByRole('option', { name: 'Unity Catalog (REST)', exact: true }).click()
  await page.locator('#source-system-environment').click()
  await page.getByRole('option', { name: 'Development', exact: true }).click()
  await continueSourceRegistration(page)
  await page.locator('#source-connection-host').fill('localhost')
  await page.locator('#source-connection-port').fill('8081')
  await page.locator('#source-option-protocol').click()
  await page.getByRole('option', { name: 'HTTP (local development)', exact: true }).click()
  await page.locator('#source-authentication').click()
  await page.getByRole('option', { name: 'None (local server)', exact: true }).click()
  await page.getByRole('checkbox', { name: /Enable automatic scans/ }).uncheck()
  await page.getByRole('button', { name: 'Test connection', exact: true }).click()
  await expect(page.getByText('Connection successful', { exact: true })).toBeVisible()
  await saveScreenshot('01-source-setup')
  await page.getByRole('button', { name: 'Next', exact: true }).click()
  await page.getByRole('button', { name: 'Create source system', exact: true }).click()
  await page.getByRole('button', { name: 'Settings', exact: true }).click()
  await page.getByRole('button', { name: 'Edit source system', exact: true }).click()
  await expect(
    page.getByRole('heading', { name: 'Resolve catalog scope', exact: true }),
  ).toBeVisible()
  await page.getByRole('button', { name: 'Refresh discovery' }).click()
  await expect(page.getByText(/Container discovery #\d+ · succeeded/)).toBeVisible({
    timeout: 90000,
  })
  await expect(
    page.getByRole('button', { name: 'Expand finance_ledger', exact: true }),
  ).toBeVisible()
  // A small explicit scope exercises inheritance while keeping live acceptance imports bounded.
  await page
    .getByRole('combobox', { name: 'Default scan action', exact: true })
    .selectOption('exclude')
  await page.getByRole('button', { name: 'Save draft', exact: true }).click()
  await page.getByLabel('Scan decision for finance_ledger', { exact: true }).selectOption('include')
  await expect(
    page
      .locator('tr')
      .filter({ has: page.getByLabel('Scan decision for finance_ledger', { exact: true }) }),
  ).toContainText('included')
  await page.getByRole('button', { name: 'Expand finance_ledger', exact: true }).click()
  // Exact exclusions and assignments persist immediately as draft rules.
  await page
    .getByLabel('Scan decision for archive_finance_2025', { exact: true })
    .selectOption('exclude')
  await expect(page.locator('.scan-version')).not.toContainText('Unsaved changes')
  // The rule editor tests the saved pattern against actual inventory.
  await page.getByLabel('Rule name', { exact: true }).fill('Finance catalogs')
  await page.getByLabel('Expression', { exact: true }).fill('finance*')
  const domain = page.getByRole('combobox', { name: 'Data domain', exact: true })
  await domain.selectOption({ label: 'Finance' })
  await page.getByRole('button', { name: 'Test rule', exact: true }).click()
  await expect(page.getByText(/actual matching containers/)).toBeVisible()
  await page.getByRole('button', { name: 'Expand finance_ledger', exact: true }).click()
  await saveScreenshot('02-container-mapping')
  await page.getByRole('button', { name: 'Review policy', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Review scan policy', exact: true })).toBeVisible()
  await expect(page.getByRole('tab', { name: 'New assets unknown', exact: true })).toBeVisible()
  await saveScreenshot('03-policy-review')
  await page.getByRole('tab', { name: 'New assets unknown', exact: true }).click()
  await expect(page.getByText(/The number of new assets is unknown/)).toBeVisible()
  await page.getByRole('tab', { name: /Domain changes\s+/ }).click()
  await page.getByRole('button', { name: 'Apply policy & start scan', exact: true }).click()
  await expect(page.getByText(/Version \d+ is published and immutable/)).toBeVisible()
  await expect(page.getByText(/Metadata scan #\d+ · (queued|running|succeeded)/)).toBeVisible()
  await saveScreenshot('04-published-scan-result')
  await expect(page.getByText(/Metadata scan #\d+ · succeeded/)).toBeVisible({ timeout: 180000 })
  await saveScreenshot('04-published-scan-result')
  // Keep narrow/tablet themes and page geometry in the same live flow.
  for (const [width, height, theme] of [
    [1920, 1080, 'light'],
    [768, 1024, 'light'],
    [390, 844, 'dark'],
    [1440, 900, 'dark'],
  ]) {
    await page.setViewportSize({ width, height })
    await page.evaluate((theme) => (document.documentElement.dataset.theme = theme), theme)
    await saveScreenshot(`published-${width}-${theme}`)
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
    ).toBeTruthy()
  }
  expect(errors).toEqual([])
  await page.getByRole('button', { name: 'Done · view source' }).click()
  await expect(page).toHaveURL(/source-systems\/\d+/)
})

// Editing exercises retained credentials, immutable versions and a real stale-preview rejection.
test('edit an existing source, review asset changes and refresh a stale preview', async ({
  page,
}) => {
  test.setTimeout(120000)
  const credentials = JSON.parse(
    await readFile(process.env.SCAN_UI_ACCESS_FILE ?? '/tmp/scan-ui-access.json', 'utf8'),
  )
  expect(
    (
      await page.request.post('/api/auth/login', {
        headers: { 'X-Marketplace-CSRF': '1' },
        data: { username: credentials.username, password: credentials.password },
      })
    ).status(),
  ).toBe(200)
  const sources = await (
    await page.request.get('/api/source-systems?managed=true&search=Local%20Unity&limit=100')
  ).json()
  const source = sources.items
    .filter((source) => source.code.startsWith('unity_ui_'))
    .sort((a, b) => b.id - a.id)[0]
  expect(source).toBeTruthy()
  const before = await (
    await page.request.get(`/api/source-systems/${source.id}/scan-policies`)
  ).json()
  const expectedVersion =
    before.find((policy) => policy.status === 'draft')?.version ||
    Math.max(...before.map((policy) => policy.version)) + 1
  const publishedCount = before.filter((policy) => policy.status === 'published').length

  await page.goto(`/#admin/technical-metadata/source-systems/${source.id}/settings`)
  await page.getByRole('button', { name: 'Edit source system', exact: true }).click()
  await page.locator('.source-test button').click()
  await expect(page.getByText('Connection successful', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Save setup & continue', exact: true }).click()
  await expect(page.locator('.scan-version')).toContainText(`Version ${expectedVersion}`)
  await page.getByRole('tab', { name: /^Rules\b/ }).click()
  await page
    .locator('.scan-rule-list li>button:first-child')
    .filter({ hasText: 'Finance catalogs' })
    .click()
  await page
    .getByRole('combobox', { name: 'Data domain', exact: true })
    .selectOption({ label: 'Human Resources' })
  await page.getByRole('button', { name: 'Save rule', exact: true }).click()
  await page.getByRole('button', { name: 'Review policy', exact: true }).click()
  await expect(page.getByRole('tab', { name: /Domain changes\s+[1-9]/ })).toBeVisible()
  await page.screenshot({
    path: `${evidence}/03-existing-assets-review.png`,
    fullPage: true,
    animations: 'disabled',
  })
  // A separate editor changes this exact draft after its review token was issued.
  const policies = await (
    await page.request.get(`/api/source-systems/${source.id}/scan-policies`)
  ).json()
  const current = policies.find((policy) => policy.status === 'draft')
  const clean = (rule) => Object.fromEntries(Object.entries(rule).filter(([key]) => key !== 'id'))
  const changed = {
    revision: current.revision,
    default_scan_action: current.default_scan_action,
    unmatched_domain_action: current.unmatched_domain_action,
    scope_rules: current.scope_rules.map(clean),
    domain_rules: current.domain_rules.map(clean),
  }
  changed.scope_rules[0].name += ' · concurrent edit'
  expect(
    (
      await page.request.put(`/api/source-systems/${source.id}/scan-policies/${current.id}`, {
        headers: { 'X-Marketplace-CSRF': '1' },
        data: changed,
      })
    ).status(),
  ).toBe(200)
  await page.getByRole('button', { name: 'Save policy', exact: true }).click()
  await expect(page.getByRole('alert').filter({ hasText: 'Preview is stale' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Apply policy & start scan' })).toHaveCount(0)
  await page.getByRole('button', { name: 'Refresh preview', exact: true }).click()
  await page.getByRole('button', { name: 'Save policy', exact: true }).click()
  await expect(
    page.getByText(`Version ${expectedVersion} is published and immutable.`, { exact: true }),
  ).toBeVisible()
  await page.screenshot({
    path: `${evidence}/04-persisted-policy-version.png`,
    fullPage: true,
    animations: 'disabled',
  })
  const final = await (
    await page.request.get(`/api/source-systems/${source.id}/scan-policies`)
  ).json()
  expect(final.filter((policy) => policy.status === 'published')).toHaveLength(publishedCount + 1)
})

test('setup and mappings remain usable across themes and protect unsaved rules', async ({
  page,
}) => {
  const credentials = JSON.parse(
    await readFile(process.env.SCAN_UI_ACCESS_FILE ?? '/tmp/scan-ui-access.json', 'utf8'),
  )
  expect(
    (
      await page.request.post('/api/auth/login', {
        headers: { 'X-Marketplace-CSRF': '1' },
        data: { username: credentials.username, password: credentials.password },
      })
    ).status(),
  ).toBe(200)
  const sources = await (
    await page.request.get('/api/source-systems?managed=true&search=Local%20Unity&limit=100')
  ).json()
  const source = sources.items
    .filter((source) => source.code.startsWith('unity_ui_'))
    .sort((a, b) => b.id - a.id)[0]
  await page.goto(`/#admin/technical-metadata/source-systems/${source.id}/settings`)
  await page.getByRole('button', { name: 'Edit source system', exact: true }).click()
  await page.locator('.source-test button').click()
  await expect(page.getByText('Connection successful', { exact: true })).toBeVisible()
  for (const [width, height, theme] of [
    [1440, 900, 'light'],
    [1920, 1080, 'light'],
    [768, 1024, 'dark'],
    [390, 844, 'dark'],
  ]) {
    await page.setViewportSize({ width, height })
    await page.evaluate((theme) => (document.documentElement.dataset.theme = theme), theme)
    await page.screenshot({
      path: `${evidence}/setup-${width}-${theme}.png`,
      fullPage: true,
      animations: 'disabled',
    })
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
    ).toBeTruthy()
  }
  await page.getByRole('button', { name: 'Save setup & continue', exact: true }).click()
  await expect(
    page.getByRole('heading', { name: 'Scan scope & data domains', exact: true }),
  ).toBeVisible()
  for (const [width, height, theme] of [
    [1440, 900, 'light'],
    [1920, 1080, 'light'],
    [768, 1024, 'light'],
    [390, 844, 'dark'],
    [1440, 900, 'dark'],
  ]) {
    await page.setViewportSize({ width, height })
    await page.evaluate((theme) => (document.documentElement.dataset.theme = theme), theme)
    await page.screenshot({
      path: `${evidence}/mapping-${width}-${theme}.png`,
      fullPage: true,
      animations: 'disabled',
    })
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
    ).toBeTruthy()
  }
  await page.getByRole('searchbox', { name: 'Search catalogs and schemas' }).fill('finance')
  await expect(page.locator('.scan-pagination')).toContainText('matching containers')
  await page
    .getByRole('combobox', { name: 'Container status', exact: true })
    .selectOption('conflicting')
  await expect(page.getByText('No containers match these filters.', { exact: true })).toBeVisible()
  await page.getByRole('combobox', { name: 'Container status', exact: true }).selectOption('')
  await page
    .getByRole('textbox', { name: 'Rule name', exact: true })
    .fill('Unsaved finance mapping')
  await page.getByRole('button', { name: 'Back to connection', exact: true }).click()
  await expect(page.getByRole('dialog')).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(page.getByRole('textbox', { name: 'Rule name', exact: true })).toHaveValue(
    'Unsaved finance mapping',
  )
  await page.getByRole('textbox', { name: 'Rule name', exact: true }).fill('')
})
