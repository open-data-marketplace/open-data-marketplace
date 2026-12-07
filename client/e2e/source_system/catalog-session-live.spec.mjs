import { mkdir, writeFile, access } from 'node:fs/promises'
import { test, expect } from '../fixtures/browser.mjs'

// This opt-in workflow uses real Marketplace persistence and the live local Unity Catalog inventory.
test.skip(process.env.CATALOG_SESSION_LIVE !== '1', 'Explicit local catalog-session verification')
const sourceId = Number(process.env.CATALOG_SESSION_SOURCE_ID)
const evidence = '/tmp/marketplace-catalog-session'
const headers = { 'X-Marketplace-CSRF': '1' }

test('durable rules, unfinished editor, conflicts and safe lost-response retry', async ({
  page,
  context,
}) => {
  test.setTimeout(420000)
  page.setDefaultTimeout(20000)
  await mkdir(evidence, { recursive: true })
  await page.setViewportSize({ width: 1440, height: 1000 })
  await page.goto('/')
  const login = await page.request.post('/api/auth/login', {
    headers,
    data: {
      username: process.env.MARKETPLACE_E2E_USERNAME,
      password: process.env.MARKETPLACE_E2E_PASSWORD,
    },
  })
  expect(login.ok()).toBe(true)
  await page.reload()
  const get = async (path) => {
    const response = await page.request.get(`/api${path}`)
    expect(response.ok(), `${path}: ${response.status()}`).toBe(true)
    return response.json()
  }
  const base = `/source-systems/${sourceId}`
  const baseline = await get(base)
  const created = await page.request.post(`/api${base}/scan-policies`, {
    headers,
    data: {
      catalog_review_enabled: true,
      default_scan_action: 'exclude',
      unmatched_domain_action: 'unassigned',
      scope_rules: [],
      domain_rules: [],
    },
  })
  expect(created.ok()).toBe(true)
  const draft = await created.json()
  await writeFile(
    `${evidence}/current-policy.json`,
    JSON.stringify({
      source_id: sourceId,
      policy_id: draft.id,
      original_active: baseline.active_scan_policy_id,
    }),
  )
  const endpoint = `${base}/scan-policies/${draft.id}`
  const worklist = () => get(`${endpoint}/catalog-review?category=all&limit=100`)
  const editorSaved = (current) => current.getByText('Editor work: Saved', { exact: true })
  const open = async (current, resume = false) => {
    await current.goto(`/#admin/technical-metadata/source-systems/${sourceId}/settings`)
    await current.getByRole('button', { name: 'Edit source system', exact: true }).click()
    // A persisted connection resumes its existing rule draft without resaving setup.
    await expect(
      current.getByRole('heading', { name: 'Resolve catalog scope', exact: true }),
    ).toBeVisible()
    if (!resume)
      await current.getByRole('button', { name: 'Refresh discovery', exact: true }).click()
  }
  await open(page)
  const initial = await worklist()
  expect(initial.counts.all).toBe(19)
  const finance = initial.domains.find((domain) => domain.name === 'Finance')
  const risk = initial.domains.find((domain) => domain.name === 'Risk')
  expect(finance && risk).toBeTruthy()
  const panel = page.locator('.rule-editor-panel')
  const fill = async (name, action, expression, domain) => {
    await panel.getByRole('button', { name: 'New rule', exact: true }).click()
    await panel.getByRole('textbox', { name: 'Rule name', exact: true }).fill(name)
    await panel.getByRole('radio', { name: action, exact: true }).check()
    await panel.getByRole('combobox', { name: 'Match type', exact: true }).selectOption('glob')
    await panel
      .getByRole('textbox', { name: 'Catalog name/expression', exact: true })
      .fill(expression)
    if (action === 'Include')
      await panel
        .getByRole('combobox', { name: 'Data domain', exact: true })
        .selectOption(String(domain))
    await expect(editorSaved(page)).toBeVisible()
  }
  const save = async () => {
    const before = (await worklist()).policy.revision
    await expect(panel.getByRole('button', { name: 'Save rule', exact: true })).toBeEnabled()
    await panel.getByRole('button', { name: 'Save rule', exact: true }).click()
    await expect.poll(async () => (await worklist()).policy.revision).toBeGreaterThan(before)
    await expect(panel.getByRole('textbox', { name: 'Rule name', exact: true })).toHaveValue('')
    await expect(editorSaved(page)).toBeVisible()
  }
  await fill('E2E session test exclusions', 'Exclude', '*test*')
  await save()
  await fill('E2E session Customer scope to Finance', 'Include', 'customer_*', finance.id)
  await save()
  for (const name of [
    'archive_finance_2025',
    'dev_integration',
    'qa_regression',
    'sandbox_analytics',
    'tmp_migration_20261107',
  ]) {
    await page.getByRole('checkbox', { name: `Select catalog ${name}`, exact: true }).check()
  }
  await page.locator('.bulk-toolbar').getByRole('button', { name: 'Exclude', exact: true }).click()
  await expect.poll(async () => (await worklist()).rules.length).toBe(3)
  await expect(editorSaved(page)).toBeVisible()
  const persisted = await worklist()
  expect(persisted.counts).toMatchObject({ included: 1, excluded: 8, needs_review: 10 })
  await page.goto('/#products')
  await open(page, true)
  await page.getByRole('tab', { name: /^Rules\s+3$/, exact: true }).click()
  expect((await worklist()).rules).toEqual(persisted.rules)
  await page
    .getByRole('region', { name: 'Catalog resolution workspace' })
    .screenshot({ path: `${evidence}/01-persisted-rules.png` })
  await panel
    .getByRole('textbox', { name: 'Rule name', exact: true })
    .fill('E2E unfinished editor work')
  await expect(editorSaved(page)).toBeVisible()
  expect((await get(`${endpoint}/catalog-editor`)).content.name).toBe('E2E unfinished editor work')
  await page.goto('/#products')
  await open(page, true)
  await expect(panel.getByRole('textbox', { name: 'Rule name', exact: true })).toHaveValue(
    'E2E unfinished editor work',
  )
  await expect(panel.getByRole('button', { name: 'Save rule', exact: true })).toBeDisabled()
  await panel.screenshot({ path: `${evidence}/02-restored-unfinished.png` })

  // Deliberately fail one application editor PUT; no successful provider response is mocked.
  let failEditor = true
  await page.route('**/catalog-editor', async (route) => {
    if (route.request().method() === 'PUT' && failEditor) {
      failEditor = false
      return route.abort('failed')
    }
    return route.continue()
  })
  await panel
    .getByRole('textbox', { name: 'Catalog name/expression', exact: true })
    .fill('customer_data*')
  await panel
    .getByRole('combobox', { name: 'Data domain', exact: true })
    .selectOption(String(risk.id))
  await expect(page.getByText('Editor work: Save failed', { exact: true })).toBeVisible()
  await expect(editorSaved(page)).not.toBeVisible()
  expect((await worklist()).counts).toEqual(persisted.counts)
  await page.getByRole('button', { name: 'Retry editor save', exact: true }).click()
  await expect(editorSaved(page)).toBeVisible()
  await expect(panel.getByRole('region', { name: 'Rule compatibility' })).toContainText(
    'incompatible domains',
  )
  await expect(panel.getByRole('region', { name: 'Rule compatibility' })).toContainText(
    'customer_data',
  )
  await expect(panel.getByRole('button', { name: 'Save rule', exact: true })).toBeDisabled()
  const rejected = await page.request.post(`/api${endpoint}/catalog-review`, {
    headers,
    data: {
      revision: persisted.policy.revision,
      operation: 'upsert',
      rule: {
        name: 'E2E rejected direct conflict',
        action: 'include',
        match: 'glob',
        expression: 'customer_data*',
        domain_kind: 'domain',
        domain_id: risk.id,
      },
    },
  })
  expect(rejected.status()).toBe(409)
  expect((await rejected.json()).detail.code).toBe('catalog_rule_conflict')
  expect((await worklist()).rules).toEqual(persisted.rules)
  await panel.screenshot({ path: `${evidence}/03-conflict-feedback.png` })

  // A second real authenticated page shares this user's buffer but cannot silently overwrite its revision.
  const other = await context.newPage()
  await open(other, true)
  await other
    .locator('.rule-editor-panel')
    .getByRole('textbox', { name: 'Rule name', exact: true })
    .fill('E2E second tab newer text')
  await expect(editorSaved(other)).toBeVisible()
  await panel
    .getByRole('textbox', { name: 'Rule name', exact: true })
    .fill('E2E first tab retained text')
  await expect(page.getByText(/This editor draft changed in another tab/)).toBeVisible()
  expect((await get(`${endpoint}/catalog-editor`)).content.name).toBe('E2E second tab newer text')
  await page.getByRole('button', { name: 'Keep this editor text', exact: true }).click()
  await expect(editorSaved(page)).toBeVisible()
  await other.close()
  await panel
    .getByRole('textbox', { name: 'Rule name', exact: true })
    .fill('E2E corrected Risk inclusion')
  await panel.getByRole('textbox', { name: 'Catalog name/expression', exact: true }).fill('risk_*')
  await expect(editorSaved(page)).toBeVisible()
  await save()
  await page.getByRole('tab', { name: 'Catalogs', exact: true }).click()
  await expect.poll(async () => (await worklist()).counts.included).toBe(2)
  await page
    .getByRole('region', { name: 'Catalog resolution workspace' })
    .screenshot({ path: `${evidence}/04-corrected-progress.png` })

  // Commit a real mutation, discard only its HTTP response, then replay the same request identifier.
  await fill('E2E lost-response Unity exclusion', 'Exclude', 'unity')
  await panel.getByRole('combobox', { name: 'Match type', exact: true }).selectOption('exact')
  await expect(editorSaved(page)).toBeVisible()
  let loseResponse = true
  let committedResponseLost = false
  await page.route('**/catalog-review', async (route) => {
    if (route.request().method() === 'POST' && loseResponse) {
      loseResponse = false
      try {
        const response = await route.fetch()
        committedResponseLost = response.ok()
        return await route.abort('failed')
      } catch {
        committedResponseLost = false
        return route.abort('failed').catch(() => {})
      }
    }
    return route.continue()
  })
  await expect(panel.getByRole('button', { name: 'Save rule', exact: true })).toBeEnabled()
  await panel.getByRole('button', { name: 'Save rule', exact: true }).click()
  await expect(page.getByRole('button', { name: 'Retry rule save', exact: true })).toBeEnabled()
  expect(committedResponseLost).toBe(true)
  const committed = await worklist()
  expect(
    committed.rules.filter((rule) => rule.name === 'E2E lost-response Unity exclusion'),
  ).toHaveLength(1)
  await page.getByRole('button', { name: 'Retry rule save', exact: true }).click()
  await expect(panel.getByRole('textbox', { name: 'Rule name', exact: true })).toHaveValue('')
  expect((await worklist()).rules).toEqual(committed.rules)
  await expect(editorSaved(page)).toBeVisible()
  await panel
    .getByRole('textbox', { name: 'Rule name', exact: true })
    .fill('E2E unfinished work after application restart')
  await expect(editorSaved(page)).toBeVisible()
  const ledger = {
    source_id: sourceId,
    policy_id: draft.id,
    active_policy: baseline.active_scan_policy_id,
    before_restart: await worklist(),
    restarted: false,
  }
  if (process.env.CATALOG_SESSION_RESTART === '1') {
    await writeFile(`${evidence}/restart-ready.json`, JSON.stringify({ policy_id: draft.id }))
    await expect
      .poll(
        async () => {
          try {
            await access(`${evidence}/restart-complete.json`)
            return true
          } catch {
            return false
          }
        },
        { timeout: 120000, intervals: [1000] },
      )
      .toBe(true)
    await page.reload()
    await open(page, true)
    await expect(panel.getByRole('textbox', { name: 'Rule name', exact: true })).toHaveValue(
      'E2E unfinished work after application restart',
    )
    expect((await worklist()).rules).toEqual(committed.rules)
    ledger.restarted = true
    await panel.screenshot({ path: `${evidence}/02-restored-unfinished.png` })
  }
  expect((await get(base)).active_scan_policy_id).toBe(baseline.active_scan_policy_id)
  expect((await get(base)).asset_count).toBe(baseline.asset_count)
  ledger.final = await worklist()
  await writeFile(`${evidence}/ledger.json`, JSON.stringify(ledger, null, 2))
})
