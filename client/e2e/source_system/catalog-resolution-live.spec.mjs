import { mkdir, writeFile } from 'node:fs/promises'
import { test, expect } from '../fixtures/browser.mjs'

test.skip(
  process.env.CATALOG_REVIEW_LIVE !== '1',
  'Explicit opt-in against the existing local Unity registration',
)
const evidence = new URL('../../../test-results/catalog-review-live/', import.meta.url).pathname
const sourceId = Number(process.env.CATALOG_REVIEW_SOURCE_ID)
const headers = { 'X-Marketplace-CSRF': '1' }

test('live catalog review, publication and idempotent scan', async ({ page }) => {
  test.setTimeout(600000)
  page.setDefaultTimeout(20000)
  const diagnostic = setInterval(async () => {
    try {
      await page.screenshot({ path: `${evidence}/debug-current.png` })
      await writeFile(
        `${evidence}/debug-current.txt`,
        (await page.locator('body').innerText()).slice(0, 14000),
      )
    } catch {
      /* Browser teardown can end diagnostic capture. */
    }
  }, 10000)
  await mkdir(evidence, { recursive: true })
  await page.setViewportSize({ width: 1440, height: 1050 })
  await page.goto('/')
  const login = await page.request.post('/api/auth/login', {
    headers,
    data: {
      username: process.env.MARKETPLACE_E2E_USERNAME,
      password: process.env.MARKETPLACE_E2E_PASSWORD,
    },
  })
  expect(login.status()).toBe(200)
  await page.reload()
  const get = async (path) => {
    const response = await page.request.get(`/api${path}`)
    expect(response.ok(), `${path}: ${response.status()}`).toBe(true)
    return response.json()
  }
  const post = async (path, data) => {
    const response = await page.request.post(`/api${path}`, { headers, data })
    expect(response.ok(), `${path}: ${response.status()} ${await response.text()}`).toBe(true)
    return response.json()
  }
  const base = `/source-systems/${sourceId}`
  const baseline = await get(base)
  const policies = await get(`${base}/scan-policies`)
  const active = policies.find((policy) => policy.id === baseline.active_scan_policy_id)
  const input = (policy) => ({
    catalog_review_enabled: policy.catalog_review_enabled ?? false,
    default_scan_action: policy.default_scan_action,
    unmatched_domain_action: policy.unmatched_domain_action,
    scope_rules: policy.scope_rules.map(({ id: _id, ...rule }) => rule),
    domain_rules: policy.domain_rules.map(({ id: _id, ...rule }) => rule),
  })
  for (const old of policies.filter(
    (policy) =>
      policy.status === 'draft' &&
      policy.scope_rules.some((rule) => rule.name === 'E2E preserved advanced schema rule'),
  )) {
    expect(
      (
        await page.request.delete(`/api${base}/scan-policies/${old.id}?revision=${old.revision}`, {
          headers,
        })
      ).ok(),
    ).toBe(true)
  }
  const seed = input(active)
  const draft = await post(`${base}/scan-policies`, seed)
  const ledger = {
    source_id: sourceId,
    baseline_policy: active.id,
    policy: draft.id,
    runs: [],
    snapshots: {},
  }
  await writeFile(`${evidence}/baseline.json`, JSON.stringify({ baseline, policies }, null, 2))
  let published = false
  try {
    await page.goto(`/#admin/technical-metadata/source-systems/${sourceId}/settings`)
    await page.getByRole('button', { name: 'Edit source system', exact: true }).click()
    await page
      .locator('.source-test')
      .getByRole('button', { name: 'Test connection', exact: true })
      .click()
    await expect(page.getByRole('button', { name: 'Save setup & continue' })).toBeEnabled()
    await page.getByRole('button', { name: 'Save setup & continue' }).click()
    await expect(
      page.getByRole('heading', { name: 'Resolve catalog scope', exact: true }),
    ).toBeVisible()
    await expect(page.getByRole('button', { name: 'Preview worklist conversion' })).toBeVisible()
    expect((await get(base)).active_scan_policy_id).toBe(active.id)
    await page.getByRole('button', { name: 'Preview worklist conversion' }).click()
    await expect(
      page.getByRole('button', { name: 'Convert draft to catalog review' }),
    ).toBeVisible()
    expect((await get(base)).active_scan_policy_id).toBe(active.id)
    await page.getByRole('button', { name: 'Convert draft to catalog review' }).click()
    const worklist = async () =>
      get(`${base}/scan-policies/${draft.id}/catalog-review?category=all&limit=100`)
    await expect.poll(async () => (await worklist()).enabled).toBe(true)
    const initial = await worklist()
    ledger.inventory = initial.counts.all
    expect(initial.counts.needs_review).toBe(initial.counts.all)
    await expect(page.getByRole('button', { name: /Manage legacy advanced rules/ })).toHaveCount(0)
    await page
      .getByRole('region', { name: 'Catalog resolution workspace' })
      .screenshot({ path: `${evidence}/01-needs-review.png` })
    for (const name of ['archive_finance_2025', 'customer_data_test'])
      await page.getByRole('checkbox', { name: `Select catalog ${name}`, exact: true }).check()
    await page
      .getByRole('button', { name: 'Exclude', exact: true })
      .filter({ hasNot: page.locator('input') })
      .click()
    await expect.poll(async () => (await worklist()).counts.excluded).toBe(2)
    const editor = page.locator('.rule-editor-panel')
    const saveRule = async (name, action, match, expression, domain) => {
      await editor.getByRole('button', { name: 'New rule', exact: true }).click()
      await editor.getByRole('textbox', { name: 'Rule name', exact: true }).fill(name)
      await editor.getByRole('radio', { name: action, exact: true }).check()
      await editor.getByRole('combobox', { name: 'Match type', exact: true }).selectOption(match)
      await editor
        .getByRole('textbox', { name: 'Catalog name/expression', exact: true })
        .fill(expression)
      if (action === 'Include')
        await editor
          .getByRole('combobox', { name: 'Data domain', exact: true })
          .selectOption(domain)
      const before = await worklist()
      await editor.getByRole('button', { name: 'Preview matches', exact: true }).click()
      await expect(editor.locator('.match-preview')).toBeVisible()
      expect((await worklist()).counts).toEqual(before.counts)
      if (expression === '*test*')
        await editor.screenshot({ path: `${evidence}/02-match-preview.png` })
      await editor.getByRole('button', { name: 'Save rule', exact: true }).click()
      await expect
        .poll(async () => (await worklist()).policy.revision)
        .toBeGreaterThan(before.policy.revision)
      await expect(editor.getByRole('textbox', { name: 'Rule name', exact: true })).toHaveValue('')
    }
    await saveRule('E2E test catalogs', 'Exclude', 'glob', '*test*')
    await saveRule('E2E development catalogs', 'Exclude', 'glob', 'dev_*')
    await saveRule('E2E QA catalogs', 'Exclude', 'glob', 'qa_*')
    await saveRule('E2E sandboxes', 'Exclude', 'glob', 'sandbox_*')
    await saveRule('E2E temporary catalogs', 'Exclude', 'glob', 'tmp_*')
    const customer = initial.domains.find((domain) => domain.name === 'Customer')
    expect(customer).toBeTruthy()
    await saveRule(
      'E2E Customer inclusion',
      'Include',
      'exact',
      'customer_data',
      String(customer.id),
    )
    const selected = await worklist()
    expect(selected.counts.included).toBe(1)
    expect(selected.counts.excluded).toBe(8)
    expect(selected.items.find((item) => item.name === 'unity').state).toBe('needs_review')
    expect((await get(base)).active_scan_policy_id).toBe(active.id)
    await page
      .getByRole('region', { name: 'Catalog resolution workspace' })
      .screenshot({ path: `${evidence}/03-reduced-worklist.png` })
    await page.getByRole('tab', { name: /^Rules\b/ }).click()
    await page
      .getByRole('region', { name: 'Catalog resolution workspace' })
      .screenshot({ path: `${evidence}/04-rules.png` })
    // Exercise edit/delete and explicit Unassigned using a temporary rule before the final scan.
    await saveRule(
      'E2E temporary explicit Unassigned',
      'Include',
      'exact',
      'risk_analytics',
      'unassigned',
    )
    await page
      .getByRole('button', { name: 'Edit rule E2E temporary explicit Unassigned', exact: true })
      .click()
    await editor
      .getByRole('textbox', { name: 'Rule name', exact: true })
      .fill('E2E renamed explicit Unassigned')
    await editor.getByRole('button', { name: 'Save rule', exact: true }).click()
    await expect(
      page.getByRole('button', { name: 'Delete rule E2E renamed explicit Unassigned' }),
    ).toBeVisible()
    await page.getByRole('button', { name: 'Delete rule E2E renamed explicit Unassigned' }).click()
    await page
      .getByRole('dialog')
      .getByRole('button', { name: 'Delete catalog rule', exact: true })
      .click()
    await expect.poll(async () => (await worklist()).counts.included).toBe(1)
    await page.reload()
    await page.getByRole('button', { name: 'Edit source system', exact: true }).click()
    await page
      .locator('.source-test')
      .getByRole('button', { name: 'Test connection', exact: true })
      .click()
    await page.getByRole('button', { name: 'Save setup & continue' }).click()
    await expect(page.getByRole('tab', { name: /^Rules\s+7$/ })).toBeVisible()
    await page.getByRole('button', { name: 'Review & publish', exact: true }).click()
    await expect(page.getByRole('heading', { name: 'Domain assignment preview' })).toBeVisible()
    await page.locator('.scan-review').screenshot({ path: `${evidence}/05-publication-review.png` })
    await page.getByRole('button', { name: 'Apply policy & start scan', exact: true }).click()
    await expect(page.getByText(/is published and immutable/)).toBeVisible()
    published = true
    const waitRun = async () => {
      await expect
        .poll(
          async () => {
            const runs = await get(`${base}/sync-runs?limit=1`)
            return runs.items[0]?.status
          },
          { timeout: 180000, intervals: [1000, 2000] },
        )
        .toMatch(/succeeded|failed|cancelled/)
      const run = (await get(`${base}/sync-runs?limit=1`)).items[0]
      expect(run.status).toBe('succeeded')
      ledger.runs.push(run.id)
      return run
    }
    ledger.first_run = await waitRun()
    await page.getByRole('button', { name: 'Done · view source' }).click()
    await page.goto(`/#admin/technical-metadata/source-systems/${sourceId}/history`)
    await expect(page.getByRole('heading', { name: 'Scan history', exact: true })).toBeVisible()
    await expect(page.getByRole('cell', { name: 'succeeded', exact: true }).first()).toBeVisible()
    await page.screenshot({ path: `${evidence}/06-scan-result.png`, fullPage: true })
    // Corroborate domain assignment and scope before the original policy is restored.
    const assets = []
    for (let offset = 0; ; offset += 100) {
      const chunk = await get(`/assets?source_system_ids=${sourceId}&limit=100&offset=${offset}`)
      assets.push(...chunk.items)
      if (assets.length >= chunk.total) break
    }
    expect(assets.length).toBeGreaterThan(0)
    for (const asset of assets) {
      expect(asset.external_qualified_name).toContain('/customer_data')
      expect(asset.effective_data_domain_id).toBe(customer.id)
      expect(asset.assignment_policy_id).toBe(draft.id)
      expect(asset.scan_eligible).toBe(true)
    }
    ledger.assets_before_repeat = assets.map((asset) => ({
      id: asset.id,
      external_id: asset.external_id,
      name: asset.external_qualified_name,
      domain: asset.effective_data_domain_id,
      policy: asset.assignment_policy_id,
    }))
    const beforeRepeat = await get(base)
    await page.getByRole('button', { name: 'Scan metadata', exact: true }).click()
    const dialog = page.getByRole('dialog', { name: 'Metadata scan progress' })
    await expect(dialog).toBeVisible()
    await expect(dialog.getByText('Completed successfully', { exact: true })).toBeVisible({
      timeout: 180000,
    })
    ledger.second_run = await waitRun()
    expect(ledger.second_run.assets_created).toBe(0)
    expect(ledger.second_run.relationships_created).toBe(0)
    expect((await get(base)).asset_counts).toEqual(beforeRepeat.asset_counts)
    ledger.final_worklist = await worklist()
    await page.screenshot({ path: `${evidence}/07-repeat-scan.png`, fullPage: false })
  } finally {
    clearInterval(diagnostic)
    if (published) {
      const restoration = await post(`${base}/scan-policies`, input(active))
      const preview = await post(`${base}/scan-policies/${restoration.id}/preview`)
      await post(`${base}/scan-policies/${restoration.id}/publish`, {
        preview_token: preview.token,
        launch_scan: false,
      })
      ledger.restored_policy = restoration.id
    } else {
      const latest = (await get(`${base}/scan-policies`)).find((policy) => policy.id === draft.id)
      if (latest?.status === 'draft')
        await page.request.delete(
          `/api${base}/scan-policies/${draft.id}?revision=${latest.revision}`,
          { headers },
        )
    }
    await writeFile(`${evidence}/ledger.json`, JSON.stringify(ledger, null, 2))
  }
})
