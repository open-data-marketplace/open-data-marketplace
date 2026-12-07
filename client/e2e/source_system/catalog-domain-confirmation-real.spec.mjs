import { readFileSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { test, expect } from '../fixtures/browser.mjs'
// Opt-in source fixtures own their catalogs, assets and policies; unrelated registrations are never edited.
const path = process.env.CATALOG_DOMAIN_CONFIRMATION_FIXTURE
const f = path ? JSON.parse(readFileSync(path, 'utf8')) : null
test.skip(!f, 'Requires dedicated live domain confirmation fixtures.')
test.setTimeout(180000)
let diagnostics = []
const headers = { 'X-Marketplace-CSRF': '1' }
function save(name, value) {
  writeFileSync(
    join(f.root, name),
    typeof value === 'string' ? value : JSON.stringify(value, null, 2),
  )
}
async function get(page, path) {
  // Independently verify persisted state rather than accepting UI notifications as proof.
  const r = await page.request.get('/api' + path)
  expect(r.ok(), path).toBe(true)
  return r.json()
}
async function shot(page, name) {
  await page.screenshot({ path: join(f.root, 'screenshots', name + '.png'), fullPage: true })
}
async function editSource(page, fixture) {
  const policies = await get(page, `/source-systems/${fixture.source_id}/scan-policies`)
  for (const draft of policies.filter((p) => p.status === 'draft')) {
    expect(
      (
        await page.request.delete(
          `/api/source-systems/${fixture.source_id}/scan-policies/${draft.id}?revision=${draft.revision}`,
          { headers },
        )
      ).ok(),
    ).toBe(true)
  }
  // Both source editor entry points lead to this real publication workflow.
  await page.goto(`/#admin/technical-metadata/source-systems/${fixture.source_id}/settings`)
  await page.getByRole('button', { name: 'Edit source system', exact: true }).click()
  await expect(page.getByRole('button', { name: 'Review & publish', exact: true })).toBeVisible()
  await page.getByRole('tab', { name: /^Rules\b/ }).click()
}
async function verifyAssets(page, fixture, domain, filter = () => true) {
  // Explicit domain and named-person assignments survive the publication as ownership exceptions.
  const evidence = []
  for (const asset of fixture.assets.filter(filter)) {
    const row = await get(page, '/assets/' + asset.id)
    evidence.push(row)
    expect(row.effective_data_domain_id, `${asset.name} domain`).toBe(
      asset.id === fixture.explicit_id ? 7 : domain,
    )
  }
  expect((await get(page, '/data-assets/' + fixture.owned_id + '/edit')).owner?.id).toBe(99)
  save('api/' + fixture.source_id + '-verified-' + domain + '.json', evidence)
}
async function reviewPublish(page) {
  // Preview the entire final draft so bulk and legacy changes cannot bypass the gate.
  await page.getByRole('button', { name: 'Review & publish', exact: true }).click()
  await expect(page.getByRole('button', { name: 'Save policy', exact: true })).toBeEnabled()
}
test.beforeAll(async ({ playwright }) => {
  const api = await playwright.request.newContext({
    baseURL: 'http://localhost:8080',
    extraHTTPHeaders: headers,
  })
  expect(
    (
      await api.post('/api/auth/login', {
        data: { username: process.env.E2E_USERNAME, password: process.env.E2E_PASSWORD },
      })
    ).status(),
  ).toBe(200)
  const base = `/api/source-systems/${f.platform.source_id}`
  const policies = await (await api.get(base + '/scan-policies')).json()
  const initial = policies.find((p) => p.id === f.platform.policy_id)
  for (const p of policies.filter((p) => p.status === 'draft'))
    expect((await api.delete(`${base}/scan-policies/${p.id}?revision=${p.revision}`)).ok()).toBe(
      true,
    )
  const target = (rule) => ({
    name: rule.name,
    kind: rule.kind,
    match: rule.match,
    pattern: rule.pattern,
    parent_identity: rule.parent_identity,
    action: rule.action,
    enabled: rule.enabled,
    logical_key: rule.logical_key,
    ...('domain_id' in rule ? { domain_id: rule.domain_id } : {}),
  })
  const created = await api.post(base + '/scan-policies', {
    data: {
      catalog_review_enabled: true,
      default_scan_action: initial.default_scan_action,
      unmatched_domain_action: initial.unmatched_domain_action,
      scope_rules: initial.scope_rules.map(target),
      domain_rules: initial.domain_rules.map(target),
    },
  })
  expect(created.ok()).toBe(true)
  const draft = await created.json()
  const review = await (await api.post(`${base}/scan-policies/${draft.id}/preview`)).json()
  expect(
    (
      await api.post(`${base}/scan-policies/${draft.id}/publish`, {
        data: { preview_token: review.token, launch_scan: false },
      })
    ).ok(),
  ).toBe(true)
  const gp = `/api/source-systems/${f.group.source_id}/filter-groups/${f.group.group_id}`
  const groupPolicies = await (await api.get(gp + '/policies')).json()
  const first = [...groupPolicies].sort((a, b) => a.version - b.version)[0]
  for (const p of groupPolicies.filter((p) => p.status === 'draft'))
    await api.delete(`${gp}/policies/${p.id}?revision=${p.revision}`)
  const groupDraft = await (
    await api.post(gp + '/policies', { data: { settings: first.settings } })
  ).json()
  const groupReview = await (await api.post(`${gp}/policies/${groupDraft.id}/preview`)).json()
  expect(
    (
      await api.post(`${gp}/policies/${groupDraft.id}/publish`, {
        data: { preview_token: groupReview.token },
      })
    ).ok(),
  ).toBe(true)
  await api.dispose()
})
test.beforeEach(async ({ page, context }) => {
  page.setDefaultTimeout(20000)
  diagnostics = []
  page.on('pageerror', (e) => diagnostics.push({ type: 'pageerror', message: e.message }))
  page.on('console', (m) => {
    if (m.type() === 'error') diagnostics.push({ type: 'console', message: m.text() })
  })
  page.on('requestfailed', (request) => {
    // Retain request paths and transport failures without session headers or request bodies.
    diagnostics.push({
      type: 'network',
      path: new URL(request.url()).pathname,
      error: request.failure()?.errorText,
    })
  })
  page.on('response', (response) => {
    if (response.status() >= 400)
      diagnostics.push({
        type: 'http',
        path: new URL(response.url()).pathname,
        status: response.status(),
      })
  })
  await page.goto('/')
  await page.getByRole('button', { name: 'Sign in / Register' }).click()
  await page.getByLabel('Username', { exact: true }).fill(process.env.E2E_USERNAME)
  await page.getByLabel('Password', { exact: true }).fill(process.env.E2E_PASSWORD)
  await page.getByRole('button', { name: 'Sign in', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Discover trusted data' })).toBeVisible()
  // Begin tracing after sign-in; no credentials or application tokens enter preserved traces.
  await context.tracing.start({ screenshots: true, snapshots: true, sources: true })
})
test.afterEach(async ({ page, context }, info) => {
  await shot(page, info.title.slice(0, 2) + '-final').catch(() => {})
  await context.tracing.stop({ path: join(f.root, 'traces', info.title.slice(0, 2) + '.zip') })
  save('logs/' + info.title.slice(0, 2) + '-browser.json', diagnostics)
  save('logs/' + info.title.slice(0, 2) + '-result.json', {
    status: info.status,
    errors: info.errors.map((e) => e.message),
  })
})
test('01 platform bulk reassignment requires an accessible, fail-closed confirmation', async ({
  page,
}) => {
  const fixture = f.platform,
    before = await get(page, '/source-systems/' + fixture.source_id)
  await editSource(page, fixture)
  await page.getByRole('button', { name: 'Edit rule ' + fixture.rule_name, exact: true }).click()
  const editor = page.locator('.simplified-rule-form')
  await editor.getByRole('combobox', { name: 'Data domain', exact: true }).click()
  await page.getByRole('radio', { name: 'Finance', exact: true }).click()
  await expect(editor.getByRole('button', { name: 'Save rule', exact: true })).toBeEnabled()
  const saved = page.waitForResponse(
    (r) => r.url().includes('/catalog-review') && r.request().method() === 'POST',
  )
  await editor.getByRole('button', { name: 'Save rule', exact: true }).click()
  expect((await saved).ok()).toBe(true)
  await reviewPublish(page)
  await page.getByRole('button', { name: 'Save policy', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Confirm Data Domain changes', exact: true })
  await expect(dialog).toBeVisible()
  await expect(dialog.getByText('15 affected assets', { exact: true })).toBeVisible()
  await expect(dialog.getByRole('cell', { name: 'Banking', exact: true }).first()).toBeVisible()
  await expect(dialog.getByRole('cell', { name: 'Finance', exact: true }).first()).toBeVisible()
  await dialog.getByRole('button', { name: 'Next assets', exact: true }).click()
  await expect(dialog.getByText('11–15 of 15', { exact: true })).toBeVisible()
  await dialog.getByRole('button', { name: 'Previous assets', exact: true }).click()
  await expect(dialog.getByText('1–10 of 15', { exact: true })).toBeVisible()
  await dialog.getByRole('button', { name: 'Ownership exceptions (2)', exact: true }).click()
  await expect(dialog.getByText(/Explicit Data Domain assignment is preserved/)).toBeVisible()
  await expect(dialog.getByText(/Owner: Giulia Romano/)).toBeVisible()
  for (const [width, height, theme] of [
    [1440, 1000, 'light'],
    [1440, 1000, 'dark'],
    [390, 844, 'light'],
    [390, 844, 'dark'],
  ]) {
    await page.setViewportSize({ width, height })
    await page.evaluate((t) => (document.documentElement.dataset.theme = t), theme)
    expect(
      await dialog.evaluate((el) => el.getBoundingClientRect().width <= window.innerWidth),
    ).toBe(true)
    expect(
      await dialog
        .locator('.domain-change-review')
        .evaluate((el) =>
          [...el.querySelectorAll('p')].every(
            (paragraph) => paragraph.scrollWidth <= el.clientWidth,
          ),
        ),
    ).toBe(true)
    await dialog.getByRole('region', { name: 'Domain ownership impact' }).focus()
    await expect(dialog.getByRole('row').nth(1)).toBeInViewport()
    await shot(page, `01-${width}-${theme}`)
    await dialog.screenshot({
      path: join(f.root, 'screenshots', `01-${width}-${theme}-dialog.png`),
    })
  }
  await page.setViewportSize({ width: 1440, height: 1000 })
  await page.evaluate(() => (document.documentElement.dataset.theme = 'light'))
  await dialog.getByRole('button', { name: 'Cancel', exact: true }).click()
  await expect(dialog).toBeHidden()
  expect((await get(page, '/source-systems/' + fixture.source_id)).active_scan_policy_id).toBe(
    before.active_scan_policy_id,
  )
  await verifyAssets(page, fixture, 7)
  await expect(page.getByRole('button', { name: 'Save policy', exact: true })).toBeFocused()
  // A failed ownership-exception request must never enable publication or misreport zero exceptions.
  const failure = new RegExp(
    `/api/source-systems/${fixture.source_id}/scan-policies/[0-9]+/impacts[?].*ownership_exceptions`,
  )
  await page.route(failure, (r) =>
    r.fulfill({ status: 503, json: { detail: 'Injected unavailable ownership impact' } }),
  )
  await page.getByRole('button', { name: 'Save policy', exact: true }).click()
  await expect(dialog.getByRole('alert')).toContainText('Injected unavailable ownership impact')
  await expect(
    dialog.getByRole('button', { name: 'Confirm & publish', exact: true }),
  ).toBeDisabled()
  await shot(page, '01-impact-error')
  await page.unroute(failure)
  await dialog.getByRole('button', { name: 'Retry impact review', exact: true }).click()
  await expect(dialog.getByRole('button', { name: 'Confirm & publish', exact: true })).toBeEnabled()
  await page.keyboard.press('Escape')
  await expect(dialog).toBeHidden()
  expect((await get(page, '/source-systems/' + fixture.source_id)).active_scan_policy_id).toBe(
    before.active_scan_policy_id,
  )
  await page.getByRole('button', { name: 'Save policy', exact: true }).click()
  await expect(dialog.getByRole('button', { name: 'Confirm & publish', exact: true })).toBeEnabled()
  let publishes = 0
  page.on('request', (r) => {
    if (r.method() === 'POST' && r.url().endsWith('/publish')) publishes++
  })
  const publication = page.waitForResponse(
    (r) =>
      r.url().includes('/scan-policies/') &&
      r.url().endsWith('/publish') &&
      r.request().method() === 'POST',
  )
  await dialog.getByRole('button', { name: 'Confirm & publish', exact: true }).click()
  const response = await publication
  expect(response.ok()).toBe(true)
  expect(response.request().postDataJSON().launch_scan).toBe(false)
  await expect(
    page.getByRole('heading', { name: 'Scan policy published', exact: true }),
  ).toBeVisible()
  expect(publishes).toBe(1)
  await verifyAssets(page, fixture, 2)
  save('api/01-publication.json', await response.json())
})
test('02 delegated group publication confirms reassignment and preserves owners', async ({
  page,
}) => {
  const fixture = f.group,
    base = `/source-systems/${fixture.source_id}/filter-groups/${fixture.group_id}`
  const before = await get(page, base)
  await page.goto(
    `/#admin/technical-metadata/source-systems/${fixture.source_id}/filter-groups?group=${fixture.group_id}&groupTab=rules`,
  )
  await page.getByRole('button', { name: /^Catalog accountability/ }).click()
  await page
    .getByRole('form', { name: 'Group rule editor' })
    .getByRole('combobox', { name: 'Permitted domain', exact: true })
    .selectOption('domain:2')
  await page.getByRole('button', { name: 'Save rule to draft', exact: true }).click()
  await page.getByRole('button', { name: 'Preview changes', exact: true }).click()
  await expect(
    page.getByRole('button', { name: 'Publish group policy', exact: true }),
  ).toBeEnabled()
  await page.getByRole('button', { name: 'Publish group policy', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Confirm Data Domain changes', exact: true })
  await expect(dialog.getByText('7 affected assets', { exact: true })).toBeVisible()
  await dialog.getByRole('button', { name: 'Ownership exceptions (2)', exact: true }).click()
  await expect(dialog.getByText(/Giulia Romano/)).toBeVisible()
  await shot(page, '02-group-ownership-review')
  await dialog.getByRole('button', { name: 'Cancel', exact: true }).click()
  expect((await get(page, base)).active_policy_id).toBe(before.active_policy_id)
  await verifyAssets(page, fixture, 7)
  await page.getByRole('button', { name: 'Publish group policy', exact: true }).click()
  await expect(
    dialog.getByRole('button', { name: 'Confirm & publish group policy', exact: true }),
  ).toBeEnabled()
  const published = page.waitForResponse(
    (r) =>
      r.url().includes('/filter-groups/') &&
      r.url().endsWith('/publish') &&
      r.request().method() === 'POST',
  )
  await dialog.getByRole('button', { name: 'Confirm & publish group policy', exact: true }).click()
  const response = await published
  expect(response.ok()).toBe(true)
  await expect(dialog).toBeHidden()
  await verifyAssets(page, fixture, 2)
  save('api/02-publication.json', await response.json())
})
test('03 retired advanced catalog rules are rejected', async ({ page }) => {
  // Retired rules cannot be recreated through an old client or API request.
  const fixture = f.platform
  const response = await page.request.post(
    `/api/source-systems/${fixture.source_id}/scan-policies`,
    {
      headers,
      data: {
        scope_rules: [
          {
            name: 'Retired rule',
            kind: 'catalog',
            match: 'exact',
            pattern: 'retired',
            action: 'exclude',
          },
        ],
      },
    },
  )
  expect(response.status()).toBe(422)
})
