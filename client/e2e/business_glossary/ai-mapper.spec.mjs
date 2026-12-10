import { mkdir, readFile } from 'node:fs/promises'
import path from 'node:path'
import { test, expect } from '../fixtures/browser.mjs'
import { businessTermsResponse } from '../fixtures/collection-members.mjs'

const brandingDefaults = JSON.parse(
  await readFile(
    new URL('../../src/services/generated/branding_defaults.json', import.meta.url),
    'utf8',
  ),
)
const user = {
  id: 1,
  username: 'felix',
  firstname: 'Felix',
  lastname: 'Weber',
  email: 'felix@example.test',
  role: 'admin',
  is_disabled: false,
  roles_and_responsibilities: [],
}
const glossary = {
  id: 20,
  name: 'Applications & Services',
  description: 'Applications, their capabilities and the services delivered to business consumers.',
  domain_id: 10,
  glossary_owner_id: 1,
  status: 'public',
}
const kinds = [
  { id: 1, code: 'database', name: 'Database' },
  { id: 2, code: 'table', name: 'Table' },
]
const table = {
  id: 40,
  name: 'application_registry',
  display_name: null,
  external_qualified_name: 'CMDB.application_registry',
  source_system_id: 2,
  asset_type_id: 2,
  status: 'active',
}
const database = {
  ...table,
  id: 41,
  name: 'CMDB',
  external_qualified_name: 'CMDB',
  asset_type_id: 1,
}
const names = [
  'application_name',
  'owner_email',
  'component_name',
  'service_name',
  'capability_code',
]
const terms = [
  'Application',
  'Application Owner',
  'Application Component',
  'IT Service',
  'Business Capability',
]
const reasons = [
  'Column name and description match the term definition.',
  'Identifies the person accountable for the application.',
  'Describes a component belonging to an application.',
  'Application context suggests a delivered IT service.',
  'References the business capability supported.',
]
function result(asset = table, id = 7) {
  // The browser sees deterministic persisted proposals; no paid provider or database is involved.
  return {
    id,
    requester_id: 1,
    glossary_id: 20,
    asset_id: asset.id,
    status: 'completed',
    scope_context: {
      id: asset.id,
      name: asset.name,
      qualified_name: asset.external_qualified_name,
      type: asset.id === 41 ? 'database' : 'table',
    },
    prompt_version: 'v1',
    model_identifier: 'mock',
    provider: 'openai',
    term_count: 7,
    asset_count: 18,
    total_batches: 1,
    completed_batches: 1,
    failed_batches: 0,
    failure_code: null,
    created_at: '2026-11-05T12:00:00',
    updated_at: '2026-11-05T12:00:00',
    completed_at: '2026-11-05T12:00:05',
    suggestions: names.map((name, index) => ({
      id: index + 1,
      business_term_id: 100 + index,
      asset_id: 200 + index,
      reason: reasons[index],
      term_context: { name: terms[index], definition: reasons[index] },
      asset_context: { name, qualified_name: `CMDB.application_registry.${name}`, type: 'column' },
      status: 'pending',
      reviewer_id: null,
      decided_at: null,
    })),
  }
}
function collectionResult(id = 7) {
  const common = result()
  delete common.asset_id
  delete common.asset_count
  return {
    ...common,
    id,
    logical_model_id: 40,
    concept_count: 12,
    scope_context: { id: 40, name: 'Customer logical model', code: 'CUSTOMER' },
    suggestions: [
      ['Customer', 'Customer entity', 'logical_entity'],
      ['Customer name', 'Full name', 'logical_attribute'],
    ].map(([businessName, logicalName, kind], index) => ({
      id: index + 1,
      business_term_id: 100 + index,
      logical_entity_id: kind === 'logical_entity' ? 50 : null,
      logical_attribute_id: kind === 'logical_attribute' ? 50 : null,
      reason: 'Definitions describe the same customer concept in the Retail domain.',
      term_context: { name: businessName },
      logical_context: {
        name: logicalName,
        kind,
        model_name: 'Customer logical model',
        parent: kind === 'logical_attribute' ? { name: 'Customer entity' } : null,
      },
      status: 'pending',
      reviewer_id: null,
      decided_at: null,
    })),
  }
}
function physicalResult(asset = table, id = 7) {
  const common = result(asset, id)
  delete common.glossary_id
  delete common.term_count
  return {
    ...common,
    logical_model_id: 20,
    concept_count: 2,
    suggestions: ['logical_entity', 'logical_attribute'].map((kind, index) => ({
      id: index + 1,
      asset_id: 200 + index,
      logical_entity_id: index === 0 ? 50 : null,
      logical_attribute_id: index === 1 ? 50 : null,
      reason: 'Model definition and physical description identify the same customer concept.',
      logical_context: {
        name: index ? 'Customer name' : 'Customer entity',
        kind,
        definition: 'Customer business meaning',
        parent: index ? { name: 'Customer entity' } : null,
      },
      asset_context: {
        name: index ? 'customer_name' : 'customers',
        type: index ? 'column' : 'table',
        qualified_name: index ? 'CMDB.customers.customer_name' : 'CMDB.customers',
      },
      status: 'pending',
      reviewer_id: null,
      decided_at: null,
    })),
  }
}
async function fixture(page, options = {}) {
  // Model the durable server across reloads while observing bounded picker and canonical review requests.
  const state = {
    run: options.physical ? physicalResult() : options.collection ? collectionResult() : result(),
    starts: 0,
    cleared: false,
    failClear: false,
    clearCalls: 0,
    polls: 0,
    failDecision: true,
    failSearch: false,
    decisionDelay: 0,
    decisionStatus: 0,
    unexpected: [],
    errors: [],
    failModel: false,
  }
  const mappingRoot = options.physical
    ? '/logical-data-models/20/ai-mapping-analyses'
    : options.collection
      ? '/collections/20/ai-mapping-analyses'
      : '/glossaries/20/ai-mapping-analyses'
  page.on('pageerror', (error) => state.errors.push(error.message))
  await page.route('**/api/**', async (route) => {
    const request = route.request()
    const url = new URL(request.url())
    const pathname = url.pathname.replace('/api', '')
    let body
    if (pathname === '/config/public')
      body = { access_mode: 'private', authentication_enabled: true, registration_enabled: true }
    else if (pathname === '/branding/public')
      body = {
        ...brandingDefaults,
        schema_version: 1,
        revision: 1,
        preset: options.preset ?? 'orange',
      }
    else if (pathname === '/auth/providers' && route.request().method() === 'GET')
      body = { local: true, microsoft: false, google: false }
    else if (pathname === '/auth/session') body = user
    else if (pathname === '/agent/readiness') body = { ready: true }
    else if (pathname === '/data-products/ownership-tasks/me/summary')
      body = { open: 0, completed: 0 }
    else if (pathname === '/data-use-contracts/reviews/me/summary')
      body = { pending: 0, approved: 0, rejected: 0, completed_by_me: 0 }
    else if (pathname === '/logical-data-models/20/entities') {
      if (state.failModel)
        return route.fulfill({ status: 503, json: { detail: 'Model unavailable' } })
      body = {
        model: {
          id: 20,
          name: 'Customer logical model',
          code: 'CUSTOMER',
          status: 'published',
          entity_count: 1,
          attribute_count: 1,
        },
        items: [],
        total: 0,
        offset: 0,
        limit: 1,
      }
    } else if (pathname === `${mappingRoot}/access`) body = { can_manage: options.denied !== true }
    else if (pathname === '/glossaries/20')
      body = { ...glossary, is_collection: !!options.collection }
    else if (pathname === '/domains')
      body = [
        {
          id: 10,
          name: 'Information Technology',
          description: 'Technology services',
          functional_owner_id: 1,
        },
      ]
    else if (pathname === '/users/identities') body = [user]
    else if (pathname === '/authorization/capabilities')
      body = {
        resource_type: url.searchParams.get('resource_type'),
        edit: options.denied !== true,
        create: true,
        manage_relationships: false,
      }
    else if (pathname === '/business-terms') body = businessTermsResponse(url, [])
    else if (pathname === '/tags/entities/glossary/20') body = { items: [], total: 0 }
    else if (pathname === '/tags/entities/glossary/20/permissions')
      body = { can_assign: false, contexts: [] }
    else if (pathname === '/asset-types') body = { items: kinds, total: 2 }
    else if (pathname === `${mappingRoot}/available-models`) {
      body = [
        {
          id: 40,
          name: 'Customer logical model',
          context: 'CUSTOMER',
          kind: 'logical_data_model',
          model_id: 40,
        },
      ]
    } else if (pathname === `${mappingRoot}/available-assets`) {
      expect(url.searchParams.get('limit')).toBe('20')
      if (state.failSearch)
        return route.fulfill({ status: 503, json: { detail: 'Search unavailable' } })
      const query = (url.searchParams.get('search') ?? '').toLowerCase()
      body = {
        items: [table, database].filter((a) => a.name.toLowerCase().includes(query)),
        total: 2,
      }
    } else if (pathname === mappingRoot && request.method() === 'POST') {
      state.starts++
      state.polls = 0
      state.cleared = false
      if (options.collection) {
        expect(request.postDataJSON()).toEqual({ logical_model_id: 40 })
        state.run = collectionResult(6 + state.starts)
      } else if (options.physical) {
        expect(Object.keys(request.postDataJSON())).toEqual(['asset_id'])
        state.run = physicalResult(
          request.postDataJSON().asset_id === 41 ? database : table,
          6 + state.starts,
        )
      } else
        state.run = result(
          JSON.parse(request.postData()).asset_id === 41 ? database : table,
          6 + state.starts,
        )
      if (options.status) state.run.status = options.status
      if (options.empty) state.run.suggestions = []
      body = { ...state.run, status: 'queued', suggestions: [] }
    } else if (new RegExp(`^${mappingRoot}/\\d+$`).test(pathname)) {
      if (request.method() === 'DELETE') {
        state.clearCalls++
        if (state.failClear)
          return route.fulfill({
            status: 503,
            json: { detail: 'Cleanup temporarily unavailable. Please retry.' },
          })
        state.cleared = true
        return route.fulfill({ status: 204, body: '' })
      }
      if (state.cleared)
        return route.fulfill({ status: 404, json: { detail: 'AI mapping analysis not found' } })
      state.polls++
      body =
        state.polls === 1 && state.starts
          ? { ...state.run, status: 'running', suggestions: [] }
          : state.run
    } else if (/\/suggestions\/\d+\/(accept|decline)$/.test(pathname)) {
      const id = Number(pathname.split('/').at(-2))
      if (state.decisionStatus)
        return route.fulfill({
          status: state.decisionStatus,
          json: {
            detail:
              state.decisionStatus === 403
                ? 'Mapping permission denied'
                : 'The proposed mapping is no longer eligible',
          },
        })
      if (id === 3 && state.failDecision) {
        state.failDecision = false
        return route.fulfill({
          status: 503,
          json: { detail: 'Temporary decision failure. Please retry.' },
        })
      }
      if (state.decisionDelay)
        await new Promise((resolve) => setTimeout(resolve, state.decisionDelay))
      const row = state.run.suggestions.find((item) => item.id === id)
      row.status = pathname.endsWith('/accept') ? 'accepted' : 'declined'
      row.reviewer_id = 1
      row.decided_at = '2026-11-05T12:01:00'
      body = row
    } else {
      state.unexpected.push(`${request.method()} ${pathname}`)
      return route.fulfill({ status: 404, json: { detail: 'Missing browser fixture' } })
    }
    return route.fulfill({ json: body })
  })
  return state
}
async function choose(page, name) {
  // Exercise the shared selector's keyboard-operated search and result selection.
  await page.getByRole('combobox', { name: 'Select asset database or table' }).click()
  const search = page.getByRole('searchbox', { name: 'Search assets…' })
  await search.fill(name)
  await expect(page.getByRole('option').filter({ hasText: name }).first()).toBeVisible()
  await search.press('ArrowDown')
  await search.press('Enter')
}
async function capture(page, name, width = 1536, height = 1024) {
  // Preserve reference images; store fresh evidence separately for visual inspection.
  const directory = process.env.E2E_ARTIFACT_DIR
  if (!directory) return
  await mkdir(directory, { recursive: true })
  if (!(await page.locator('dialog[open]').count()))
    await page.locator('.ai-mapper__header').click()
  await page.screenshot({
    path: path.join(directory, `${name}-${width}x${height}.png`),
    fullPage: true,
  })
}

for (const [kind, options, route] of [
  ['terms', {}, '/#glossary/20/ai-mapper?analysis=7'],
  ['collection', { collection: true }, '/#business-layer/collections/20/ai-mapper?analysis=7'],
  ['physical', { physical: true }, '/#logical-data-models/20/ai-mapper?analysis=7'],
]) {
  for (const [code, message] of [
    ['queue_timeout', '1-minute limit'],
    ['execution_timeout', '20-second execution limit'],
  ]) {
    test(`${kind} mapper shows ${code}, keeps proposals and stops polling`, async ({ page }) => {
      const state = await fixture(page, options)
      state.run.status = code === 'queue_timeout' ? 'failed' : 'incomplete'
      state.run.failure_code = code
      if (code === 'queue_timeout') state.run.suggestions = []
      await page.goto(route)
      const notice = page.locator('.ai-mapper__warning')
      await expect(notice).toContainText('Analysis timed out')
      await expect(notice).toContainText(message)
      await expect(page.getByRole('button', { name: 'Analyze', exact: true })).toBeEnabled()
      await expect(page.locator('.ai-mapper tbody tr')).toHaveCount(state.run.suggestions.length)
      const polls = state.polls
      await page.waitForTimeout(1800)
      expect(state.polls).toBe(polls)
      for (const [width, height] of [
        [1440, 900],
        [390, 844],
      ]) {
        await page.setViewportSize({ width, height })
        for (const theme of ['light', 'dark']) {
          await page.evaluate((value) => {
            document.documentElement.dataset.theme = value
          }, theme)
          await expect(notice).toBeVisible()
          expect(
            await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
          ).toBe(true)
          await capture(page, `timeout-${kind}-${code}-${theme}`, width, height)
        }
      }
      if (state.run.suggestions.length) {
        await page
          .locator('[data-suggestion-id="1"]')
          .getByRole('button', { name: /^Accept mapping/ })
          .click()
        await expect(page.locator('[data-suggestion-id="1"]')).toContainText('Accepted')
      }
      expect(state.unexpected).toEqual([])
      expect(state.errors).toEqual([])
    })
  }
}

test('Logical model mapper selects physical scope, reviews independently and restores decisions', async ({
  page,
}) => {
  const state = await fixture(page, { physical: true })
  await page.goto('/#logical-data-models/20/explorer')
  const navigation = page.getByRole('navigation', { name: 'Logical Data Model views' })
  await expect(navigation.getByRole('link')).toHaveText([
    'Entities',
    'Entity relationship diagram',
    'Attributes',
    'Data Explorer',
    'AI Mapper',
  ])
  await navigation.getByRole('link', { name: 'AI Mapper', exact: true }).click()
  await expect(
    page.getByRole('heading', { name: 'Map logical concepts to physical data assets' }),
  ).toBeVisible()
  await expect(page.getByRole('button', { name: 'Analyze', exact: true })).toBeDisabled()
  expect(state.starts).toBe(0)
  await capture(page, 'physical-setup')
  await choose(page, 'CMDB')
  await page.getByRole('button', { name: 'Analyze', exact: true }).click()
  await expect(page.getByText('Analyzing logical model and selected assets…')).toBeVisible()
  await expect(page.locator('.ai-mapper tbody tr')).toHaveCount(2)
  await expect(page.locator('.ai-mapper__scope')).toContainText('CMDB')
  await expect(page.locator('[data-suggestion-id="1"] a')).toHaveAttribute(
    'href',
    '#logical-data-models/20/entities/50',
  )
  await expect(page.locator('[data-suggestion-id="2"] a')).toHaveAttribute(
    'href',
    '#logical-data-models/20/attributes/50',
  )
  await page
    .locator('[data-suggestion-id="1"]')
    .getByRole('button', { name: /^Accept mapping/ })
    .click()
  await page
    .locator('[data-suggestion-id="2"]')
    .getByRole('button', { name: /^Decline mapping/ })
    .click()
  await expect(page.locator('[data-suggestion-id="1"]')).toContainText('Accepted')
  await expect(page.locator('[data-suggestion-id="2"]')).toContainText('Declined')
  await page.reload()
  await expect(page.locator('[data-suggestion-id="1"]')).toContainText('Accepted')
  await expect(page.locator('[data-suggestion-id="2"]')).toContainText('Declined')
  expect(state.starts).toBe(1)
  for (const [width, height] of [
    [1440, 900],
    [768, 1024],
    [390, 844],
  ]) {
    await page.setViewportSize({ width, height })
    for (const theme of ['light', 'dark']) {
      await page.evaluate((value) => {
        document.documentElement.dataset.theme = value
      }, theme)
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
      await expect(
        navigation.getByRole('link', { name: 'AI Mapper', exact: true }),
      ).toBeInViewport()
      await capture(page, `physical-review-${theme}`, width, height)
    }
  }
  await page.getByRole('button', { name: 'Clear analysis', exact: true }).click()
  await expect(page.getByRole('dialog')).toContainText(
    'Accepted logical–physical implementation links',
  )
  await capture(page, 'physical-clear-dialog', 390, 844)
  await page
    .getByRole('dialog')
    .getByRole('button', { name: 'Clear analysis', exact: true })
    .click()
  await expect(page.locator('.ai-mapper tbody tr')).toHaveCount(0)
  await choose(page, 'application_registry')
  await page.getByRole('button', { name: 'Analyze', exact: true }).click()
  await expect(page.locator('.ai-mapper tbody tr')).toHaveCount(2)
  expect(state.starts).toBe(2)
  expect(state.errors).toEqual([])
  expect(state.unexpected).toEqual([])
})

for (const status of ['completed', 'incomplete', 'failed', 'queued']) {
  test(`Logical model mapper displays ${status} state without starting generation on entry`, async ({
    page,
  }) => {
    const state = await fixture(page, { physical: true })
    state.run.status = status
    state.run.suggestions = []
    await page.goto('/#logical-data-models/20/ai-mapper?analysis=7')
    await expect(page.locator('.ai-mapper')).toContainText(
      status === 'completed'
        ? 'No mappings were proposed'
        : status === 'incomplete'
          ? 'Analysis incomplete'
          : status === 'queued'
            ? 'Waiting for the analysis worker'
            : 'Analysis failed',
    )
    expect(state.starts).toBe(0)
    await capture(page, `physical-${status}`)
  })
}

test('Logical model mapper handles permission loss, stale proposals and model loading errors', async ({
  page,
}) => {
  const state = await fixture(page, { physical: true })
  state.failModel = true
  await page.goto('/#logical-data-models/20/ai-mapper?analysis=7')
  await expect(page.getByRole('alert')).toContainText('Model unavailable')
  state.failModel = false
  await page.getByRole('button', { name: 'Retry', exact: true }).click()
  await expect(page.locator('.ai-mapper tbody tr')).toHaveCount(2)
  state.decisionStatus = 409
  await page
    .locator('[data-suggestion-id="1"]')
    .getByRole('button', { name: /^Accept mapping/ })
    .click()
  await expect(page.locator('[data-suggestion-id="1"]').getByRole('alert')).toContainText(
    'no longer eligible',
  )
  await capture(page, 'physical-review-error')
  await page.unroute('**/api/**')
  const denied = await fixture(page, { physical: true, denied: true })
  await page.reload()
  await expect(page.locator('.ai-mapper').getByRole('alert')).toContainText(
    'Logical Data Model. Your access',
  )
  await expect(page.getByRole('button', { name: 'Analyze', exact: true })).toHaveCount(0)
  expect(denied.polls).toBe(0)
  await capture(page, 'physical-denied')
})

test('Collection mapper selects a model and preserves reviewed logical proposals', async ({
  page,
}) => {
  const state = await fixture(page, { collection: true })
  await page.goto('/#business-layer/collections/20')
  await page.getByRole('tab', { name: 'AI mapper' }).click()
  await expect(page).toHaveURL(/business-layer\/collections\/20\/ai-mapper$/)
  await expect(
    page.getByRole('heading', { name: 'Map business concepts to a logical data model' }),
  ).toBeVisible()
  await expect(page.getByRole('button', { name: 'Analyze', exact: true })).toBeDisabled()
  expect(state.starts).toBe(0)
  await capture(page, 'collection-setup')
  await page.getByRole('combobox', { name: 'Select logical data model' }).click()
  await page.getByRole('searchbox', { name: 'Search models…' }).fill('Customer')
  await page.getByRole('option').filter({ hasText: 'Customer logical model' }).click()
  await page.getByRole('button', { name: 'Analyze', exact: true }).click()
  await expect(page.getByText('Analyzing Collection and selected logical model…')).toBeVisible()
  await expect(page.locator('.ai-mapper tbody tr')).toHaveCount(2)
  await expect(page.locator('.ai-mapper')).toContainText('Logical entity')
  await expect(page.locator('.ai-mapper')).toContainText('Logical attribute')
  await expect(page.locator('.ai-mapper__scope')).toContainText('Customer logical model')
  await expect(page.locator('[data-suggestion-id="1"] a')).toHaveAttribute(
    'href',
    '#business-terms/100',
  )
  await page
    .locator('[data-suggestion-id="1"]')
    .getByRole('button', { name: /^Accept mapping/ })
    .click()
  await page
    .locator('[data-suggestion-id="2"]')
    .getByRole('button', { name: /^Decline mapping/ })
    .click()
  await expect(page.locator('[data-suggestion-id="1"]')).toContainText('Accepted')
  await expect(page.locator('[data-suggestion-id="2"]')).toContainText('Declined')
  await page.reload()
  await expect(page.locator('.ai-mapper tbody tr')).toHaveCount(2)
  await expect(page.locator('[data-suggestion-id="1"]')).toContainText('Accepted')
  expect(state.starts).toBe(1)
  for (const [width, height] of [
    [1440, 900],
    [768, 1024],
    [390, 844],
  ]) {
    await page.setViewportSize({ width, height })
    for (const theme of ['light', 'dark']) {
      await page.evaluate((value) => {
        document.documentElement.dataset.theme = value
      }, theme)
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
      await capture(page, `collection-review-${theme}`, width, height)
    }
  }
  await page.getByRole('button', { name: 'Clear analysis', exact: true }).click()
  await expect(page.getByRole('dialog')).toContainText(
    'Accepted business–logical representation links',
  )
  await page
    .getByRole('dialog')
    .getByRole('button', { name: 'Clear analysis', exact: true })
    .click()
  await expect(page.locator('.ai-mapper tbody tr')).toHaveCount(0)
  await expect(page).not.toHaveURL(/analysis=/)
  expect(state.unexpected).toEqual([])
  expect(state.errors).toEqual([])
})

for (const status of ['completed', 'incomplete', 'failed']) {
  test(`Collection mapper renders ${status} without misleading empty success`, async ({ page }) => {
    const state = await fixture(page, { collection: true })
    state.run.status = status
    state.run.suggestions = []
    await page.goto('/#business-layer/collections/20/ai-mapper?analysis=7')
    await expect(page.locator('.ai-mapper')).toContainText(
      status === 'completed'
        ? 'No mappings were proposed'
        : status === 'incomplete'
          ? 'Analysis incomplete'
          : 'Analysis failed',
    )
    expect(state.starts).toBe(0)
    await capture(page, `collection-${status}`)
  })
}

test('Collection mapper exposes review errors and blocks unauthorized readers', async ({
  page,
}) => {
  const state = await fixture(page, { collection: true })
  await page.goto('/#business-layer/collections/20/ai-mapper?analysis=7')
  state.decisionStatus = 409
  await page
    .locator('[data-suggestion-id="1"]')
    .getByRole('button', { name: /^Accept mapping/ })
    .click()
  await expect(page.locator('[data-suggestion-id="1"]').getByRole('alert')).toContainText(
    'no longer eligible',
  )
  await capture(page, 'collection-review-error')
  await page.unroute('**/api/**')
  await fixture(page, { collection: true, denied: true })
  await page.reload()
  await expect(page.locator('.ai-mapper').getByRole('alert')).toContainText(
    'do not have permission',
  )
  await expect(page.getByRole('button', { name: 'Analyze', exact: true })).toHaveCount(0)
})

test('AI mapper keeps independent decisions and restores the saved run', async ({ page }) => {
  const state = await fixture(page)
  await page.setViewportSize({ width: 1536, height: 1024 })
  await page.goto('/#glossary/20')
  await page.getByRole('tab', { name: 'AI mapper' }).click()
  await expect(
    page.getByRole('heading', { name: 'Map business terms to data assets' }),
  ).toBeVisible()
  await expect(page.locator('.ai-mapper table')).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Analyze', exact: true })).toBeDisabled()
  await capture(page, 'initial')
  await choose(page, 'application_registry')
  await page.getByRole('button', { name: 'Analyze', exact: true }).click()
  await expect(page.getByText('Analyzing glossary and selected assets…')).toBeVisible()
  await expect(page.locator('.ai-mapper tbody tr')).toHaveCount(5)
  await expect(page).toHaveURL(/analysis=7/)
  const first = page.locator('[data-suggestion-id="1"]')
  state.decisionDelay = 500
  await first.getByRole('button', { name: /^Accept mapping/ }).click()
  await expect(first.getByRole('button', { name: /^Accept mapping/ })).toBeDisabled()
  await expect(
    page.locator('[data-suggestion-id="2"]').getByRole('button', { name: /^Accept mapping/ }),
  ).toBeEnabled()
  await expect(first.getByText('Accepted', { exact: true })).toBeVisible()
  await page
    .locator('[data-suggestion-id="5"]')
    .getByRole('button', { name: /^Decline mapping/ })
    .click()
  await expect(
    page.locator('[data-suggestion-id="5"]').getByText('Declined', { exact: true }),
  ).toBeVisible()
  const failed = page.locator('[data-suggestion-id="3"]')
  await failed.getByRole('button', { name: /^Accept mapping/ }).click()
  await expect(failed.getByRole('alert')).toContainText('Temporary decision failure')
  await failed.getByRole('button', { name: /^Accept mapping/ }).click()
  await expect(failed.getByText('Accepted', { exact: true })).toBeVisible()
  expect(
    await page
      .locator('.ai-mapper tbody tr')
      .evaluateAll((rows) => rows.map((row) => row.dataset.suggestionId)),
  ).toEqual(['1', '2', '3', '4', '5'])
  await capture(page, 'review-light')
  // A selector change must never relabel the scope attached to existing proposals.
  await choose(page, 'CMDB')
  await expect(page.locator('.ai-mapper__scope')).toContainText('application_registry')
  await page.reload()
  await expect(
    page.locator('[data-suggestion-id="1"]').getByText('Accepted', { exact: true }),
  ).toBeVisible()
  await expect(
    page.locator('[data-suggestion-id="5"]').getByText('Declined', { exact: true }),
  ).toBeVisible()
  expect(state.starts).toBe(1)
  for (const [width, height] of [
    [1440, 900],
    [1920, 1080],
    [768, 1024],
    [1024, 768],
    [390, 844],
  ]) {
    await page.setViewportSize({ width, height })
    for (const theme of ['light', 'dark']) {
      await page.evaluate((value) => {
        document.documentElement.dataset.theme = value
      }, theme)
      await expect(page.locator('.ai-mapper tbody tr')).toHaveCount(5)
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
      const card = await page.locator('.ai-mapper').boundingBox()
      const panel = await page.locator('#glossary-ai-mapper-panel').boundingBox()
      expect(Math.abs(card.width - panel.width)).toBeLessThan(1)
      await capture(page, `review-${theme}`, width, height)
    }
  }
  await page.setViewportSize({ width: 1536, height: 1024 })
  await page.evaluate(() => {
    document.documentElement.dataset.theme = 'light'
  })
  await page
    .locator('[data-suggestion-id="2"]')
    .getByRole('button', { name: /^Accept mapping/ })
    .click()
  await page
    .locator('[data-suggestion-id="4"]')
    .getByRole('button', { name: /^Decline mapping/ })
    .click()
  await expect(page.locator('.ai-mapper tbody button')).toHaveCount(0)
  await expect(page.locator('.ai-mapper tbody tr')).toHaveCount(5)
  await capture(page, 'all-reviewed')
  await choose(page, 'CMDB')
  // Select the database result explicitly when the shared qualified path matches both results.
  await page.getByRole('combobox', { name: 'Select asset database or table' }).click()
  await page
    .getByRole('option')
    .filter({ hasText: /Database/ })
    .click()
  await page.getByRole('button', { name: 'Analyze', exact: true }).click()
  await expect(page.locator('.ai-mapper__scope')).toContainText('CMDB')
  await expect(page.getByRole('button', { name: 'Analyze', exact: true })).toBeEnabled()
  await expect.poll(() => state.starts).toBe(2)
  expect(state.run.asset_id).toBe(41)
  await page.getByRole('tab', { name: 'About', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'About this glossary' })).toBeVisible()
  expect(state.errors).toEqual([])
  expect(state.unexpected).toEqual([])
})

for (const [name, options, text] of [
  ['empty', { empty: true }, 'No mappings were proposed'],
  ['incomplete', { status: 'incomplete' }, 'Analysis incomplete'],
  ['failed', { empty: true, status: 'failed' }, 'Analysis failed'],
])
  test(`AI mapper ${name} state is explicit`, async ({ page }) => {
    await fixture(page, options)
    await page.goto('/#glossary/20/ai-mapper')
    await choose(page, 'application_registry')
    await page.getByRole('button', { name: 'Analyze', exact: true }).click()
    await expect(page.locator('.ai-mapper')).toContainText(text)
    if (options.empty) await expect(page.locator('.ai-mapper table')).toHaveCount(0)
    await capture(page, name)
  })

test('AI mapper exposes search recovery and permission denial', async ({ page }) => {
  const state = await fixture(page)
  state.failSearch = true
  await page.goto('/#glossary/20/ai-mapper')
  await page.getByRole('combobox', { name: 'Select asset database or table' }).click()
  await expect(page.getByText('Options could not be loaded. Your search is kept.')).toBeVisible()
  state.failSearch = false
  await page.getByRole('button', { name: /Retry/ }).click()
  await expect(page.getByRole('option')).toHaveCount(2)
  await page.getByRole('searchbox').fill('no matching names')
  await expect(page.getByText('No matching databases or tables.')).toBeVisible()
  await page.keyboard.press('Escape')
  await capture(page, 'search-empty')
})

test('AI mapper denies unauthorized entry without generating a run', async ({ page }) => {
  // Client permissions explain unavailable controls; the server remains authoritative on every operation.
  const state = await fixture(page, { denied: true })
  await page.goto('/#glossary/20/ai-mapper')
  await expect(page.locator('.ai-mapper').getByRole('alert')).toContainText(
    'do not have permission',
  )
  await expect(page.getByRole('button', { name: 'Analyze', exact: true })).toHaveCount(0)
  expect(state.starts).toBe(0)
  await capture(page, 'permission-denied')
})

for (const status of [403, 409])
  test(`AI mapper respects decision error ${status}`, async ({ page }) => {
    // Current ownership and eligibility can change after a saved proposal was generated.
    const state = await fixture(page)
    state.decisionStatus = status
    await page.goto('/#glossary/20/ai-mapper?analysis=7')
    const row = page.locator('[data-suggestion-id="1"]')
    await row.getByRole('button', { name: /^Accept mapping/ }).click()
    await expect(row.getByRole('alert')).toContainText(
      status === 403 ? 'permission denied' : 'no longer eligible',
    )
    await expect(page.locator('.ai-mapper tbody tr')).toHaveCount(5)
    if (status === 403)
      await expect(page.locator('[data-suggestion-id="2"] button').first()).toBeDisabled()
    else {
      state.decisionStatus = 0
      await row.getByRole('button', { name: /^Accept mapping/ }).click()
      await expect(row.getByText('Accepted', { exact: true })).toBeVisible()
    }
    expect(state.starts).toBe(0)
  })

test('AI mapper primary action follows the configured brand', async ({ page }) => {
  // Deployment branding owns the Analyze color in both supported themes.
  await fixture(page, { preset: 'blue' })
  await page.goto('/#glossary/20/ai-mapper')
  await expect(page.locator('html')).toHaveAttribute('data-brand', 'blue')
  await choose(page, 'application_registry')
  for (const theme of ['light', 'dark']) {
    await page.evaluate((value) => {
      document.documentElement.dataset.theme = value
    }, theme)
    const colors = await page
      .getByRole('button', { name: 'Analyze', exact: true })
      .evaluate((button) => {
        const expected = document.createElement('span')
        expected.style.backgroundColor = 'var(--action-bg)'
        button.append(expected)
        const result = [
          getComputedStyle(button).backgroundColor,
          getComputedStyle(expected).backgroundColor,
        ]
        expected.remove()
        return result
      })
    expect(colors[0]).toBe(colors[1])
    await capture(page, `blue-brand-${theme}`)
  }
})

test('Clear analysis confirms permanent cleanup, preserves review on failure and resets refresh state', async ({
  page,
}) => {
  // Cleanup is explicit and server-confirmed; review decisions are never discarded on a failed DELETE.
  const state = await fixture(page)
  await page.setViewportSize({ width: 1536, height: 1024 })
  await page.goto('/#glossary/20/ai-mapper?analysis=7')
  await expect(page.locator('.ai-mapper tbody tr')).toHaveCount(5)
  await page
    .locator('[data-suggestion-id="1"]')
    .getByRole('button', { name: /^Accept mapping/ })
    .click()
  await expect(
    page.locator('[data-suggestion-id="1"]').getByText('Accepted', { exact: true }),
  ).toBeVisible()
  await page.getByRole('button', { name: 'Clear analysis', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Clear this analysis?' })
  await expect(dialog).toContainText(
    'Accepted business term–asset links and audit history will be kept',
  )
  await expect(dialog.getByRole('button', { name: 'Cancel' })).toBeFocused()
  await dialog.getByRole('button', { name: 'Cancel' }).click()
  expect(state.clearCalls).toBe(0)
  await expect(page.locator('.ai-mapper tbody tr')).toHaveCount(5)
  state.failClear = true
  await page.getByRole('button', { name: 'Clear analysis', exact: true }).click()
  for (const [width, height] of [
    [1536, 1024],
    [390, 844],
  ]) {
    await page.setViewportSize({ width, height })
    for (const theme of ['light', 'dark']) {
      await page.evaluate((value) => {
        document.documentElement.dataset.theme = value
      }, theme)
      await expect(dialog).toBeVisible()
      const box = await dialog.boundingBox()
      expect(box.x).toBeGreaterThanOrEqual(0)
      expect(box.x + box.width).toBeLessThanOrEqual(width)
      await capture(page, `clear-confirmation-${theme}`, width, height)
    }
  }
  await dialog.getByRole('button', { name: 'Clear analysis', exact: true }).click()
  await expect(page.locator('.ai-mapper').getByRole('alert')).toContainText(
    'Cleanup temporarily unavailable',
  )
  await expect(page.locator('.ai-mapper tbody tr')).toHaveCount(5)
  await expect(page).toHaveURL(/analysis=7/)
  state.failClear = false
  await page.getByRole('button', { name: 'Clear analysis', exact: true }).click()
  await dialog.getByRole('button', { name: 'Clear analysis', exact: true }).click()
  await expect(page.locator('.ai-mapper table')).toHaveCount(0)
  await expect(page).not.toHaveURL(/analysis=/)
  await expect(page.getByRole('button', { name: 'Analyze', exact: true })).toBeDisabled()
  await page.reload()
  await expect(
    page.getByRole('heading', { name: 'Map business terms to data assets' }),
  ).toBeVisible()
  await expect(page.locator('.ai-mapper table')).toHaveCount(0)
  expect(state.clearCalls).toBe(2)
  expect(state.starts).toBe(0)
  expect(state.errors).toEqual([])
})

for (const status of ['queued', 'running']) {
  test(`AI mapper can reset ${status} work without waiting for the worker`, async ({ page }) => {
    // Stuck jobs remain recoverable with the same confirmation and server-owned cleanup.
    const state = await fixture(page, { status })
    await page.goto('/#glossary/20/ai-mapper')
    await choose(page, 'application_registry')
    await page.getByRole('button', { name: 'Analyze', exact: true }).click()
    await expect(page).toHaveURL(/analysis=7/)
    if (status === 'queued')
      await expect(page.getByText(/Waiting for the analysis worker/)).toBeVisible()
    else await expect(page.getByText(/Analyzing glossary and selected assets/)).toBeVisible()
    await page.getByRole('button', { name: 'Clear analysis', exact: true }).click()
    const dialog = page.getByRole('dialog', { name: 'Clear this analysis?' })
    await expect(dialog).toContainText('stops any queued or running analysis')
    await capture(page, `reset-${status}`)
    await dialog.getByRole('button', { name: 'Clear analysis', exact: true }).click()
    await expect(page).not.toHaveURL(/analysis=/)
    await choose(page, 'application_registry')
    await expect(page.getByRole('button', { name: 'Analyze', exact: true })).toBeEnabled()
    expect(state.clearCalls).toBe(1)
    expect(state.errors).toEqual([])
  })
}
