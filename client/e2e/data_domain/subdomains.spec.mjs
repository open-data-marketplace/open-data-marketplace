import { mkdir, readFile } from 'node:fs/promises'
import { test, expect } from '../fixtures/browser.mjs'
import brandingDefaults from '../../src/services/generated/branding_defaults.json' with { type: 'json' }

const recorded = JSON.parse(
  await readFile(new URL('../fixtures/page-header-responses.json', import.meta.url), 'utf8'),
)
const output = new URL('../../../test-results/domain-subdomains-management/', import.meta.url)
  .pathname
const countryNames = [
  'Belgium',
  'Czechia',
  'Greece',
  'Hungary',
  'Poland',
  'Romania',
  'Slovakia',
  'Spain',
]

async function replay(page, role) {
  // Isolated browser fixtures exercise real components without modifying the live catalogue.
  const actor = {
    id: role === 'reader' ? 63 : 61,
    role: role === 'admin' ? 'admin' : 'guest',
    username: 'demo.owner',
    firstname: 'Demo',
    lastname: 'Owner',
    email: 'demo.owner@example.test',
    is_disabled: false,
    roles_and_responsibilities: [],
  }
  const parent = {
    id: 10,
    name: 'International',
    description: 'Shared international scope',
    icon: 'globe',
    parent_domain_id: null,
    functional_owner_id: 61,
  }
  const state = {
    mode: 'ready',
    writes: [],
    unexpected: [],
    beforeRead: null,
    beforeTermsRead: null,
    termsMode: 'ready',
    glossaries: [
      { id: 100, name: 'International vocabulary', domain_id: 10, status: 'public' },
      { id: 101, name: 'Country vocabulary', domain_id: 10, status: 'public' },
      { id: 102, name: 'Finance vocabulary', domain_id: 40, status: 'public' },
    ],
    terms: [
      ...Array.from({ length: 45 }, (_, index) => ({
        id: 1000 + index,
        name: `Term ${String(45 - index).padStart(2, '0')}`,
        definition: `International definition ${45 - index}.`,
        glossary_id: index % 2 === 0 ? 100 : 101,
        kind: 'business_term',
        archived: false,
        status: 'published',
        version: 1,
      })),
      {
        id: 2000,
        name: 'Foreign finance term',
        definition: 'Outside the International Domain.',
        glossary_id: 102,
        kind: 'business_term',
        archived: false,
        status: 'published',
        version: 1,
      },
    ],
    domains: [
      parent,
      ...countryNames.map((name, index) => ({
        ...parent,
        id: 20 + index,
        name,
        description: `${name} operating scope`,
        parent_domain_id: parent.id,
        functional_owner_id: 62,
      })),
      { ...parent, id: 40, name: 'Finance', parent_domain_id: null },
      { ...parent, id: 41, name: 'Grandchild', parent_domain_id: 20 },
    ],
  }
  await page.route('**/api/**', async (route) => {
    const request = route.request(),
      url = new URL(request.url()),
      path = url.pathname
    const method = request.method()
    if (method === 'GET') {
      if (path === '/api/auth/me' || path === '/api/auth/session')
        return route.fulfill({ json: actor })
      if (path === '/api/branding/public')
        return route.fulfill({ json: { ...brandingDefaults, revision: 1 } })
      if (
        path === '/api/authorization/capabilities' &&
        url.searchParams.get('resource_type') === 'source_system'
      )
        return route.fulfill({
          json: {
            ...recorded['GET /api/authorization/capabilities?resource_type=data_product'].body,
            resource_type: 'source_system',
            create: false,
            edit: false,
            delete: false,
          },
        })
      if (path === '/api/domains') {
        await state.beforeRead?.()
        if (state.mode === 'error')
          return route.fulfill({ status: 503, json: { detail: 'Domain list unavailable' } })
        return route.fulfill({ json: state.mode === 'empty' ? [parent] : state.domains })
      }
      if (/^\/api\/domains\/\d+$/.test(path))
        return route.fulfill({
          json: state.domains.find((item) => item.id === Number(path.split('/').pop())),
        })
      if (path === '/api/users/identities')
        return route.fulfill({
          json: [actor, { ...actor, id: 62, firstname: 'Child', lastname: 'Owner' }],
        })
      if (/^\/api\/domains\/\d+\/stewards$/.test(path))
        return route.fulfill({
          json: {
            domain_owner: { id: 61, display_name: 'Demo Owner', email: actor.email },
            assignments: [],
            permissions: { can_manage_stewards: false },
          },
        })
      if (path === '/api/glossaries') return route.fulfill({ json: state.glossaries })
      if (path === '/api/business-terms') {
        await state.beforeTermsRead?.()
        if (state.termsMode === 'error')
          return route.fulfill({ status: 503, json: { detail: 'Term catalogue unavailable' } })
        const glossaryId = url.searchParams.get('glossary_id')
        const matches = state.terms.filter(
          (term) => !glossaryId || term.glossary_id === Number(glossaryId),
        )
        const offset = Number(url.searchParams.get('offset') ?? 0)
        const limit = Number(url.searchParams.get('limit') ?? 100)
        return route.fulfill({
          json: state.termsMode === 'empty' ? [] : matches.slice(offset, offset + limit),
        })
      }
      if (path === '/api/tags' || path === '/api/critical-data-elements')
        return route.fulfill({ json: { items: [], total: 0, offset: 0, limit: 100 } })
      if (path === '/api/marketplace-activities/recent') return route.fulfill({ json: [] })
      if (path === '/api/data-products/discovery') {
        const fixture = Object.entries(recorded).find(([key]) =>
          key.startsWith('GET /api/data-products/discovery?'),
        )[1].body
        return route.fulfill({ json: { ...fixture, items: [], total: 0 } })
      }
    } else if (path === '/api/domains' || /^\/api\/domains\/\d+$/.test(path)) {
      const id = Number(path.split('/').pop())
      const data = request.postDataJSON()
      state.writes.push({ method, id, data })
      if (method === 'DELETE') {
        state.domains = state.domains.filter((item) => item.id !== id)
        return route.fulfill({ status: 204 })
      }
      const saved = { ...data, id: method === 'POST' ? 100 : id }
      state.domains = [...state.domains.filter((item) => item.id !== saved.id), saved]
      return route.fulfill({ status: method === 'POST' ? 201 : 200, json: saved })
    }
    const fixture = recorded[`${method} ${path}${url.search}`]
    if (fixture) return route.fulfill({ status: fixture.status, json: fixture.body })
    state.unexpected.push(`${method} ${path}${url.search}`)
    return route.fulfill({ status: 501, json: { detail: 'Missing subdomain fixture' } })
  })
  await page.goto('/#domains/10')
  await page.getByRole('tab', { name: 'Sub domains', exact: true }).click()
  await expect(page.locator('#domain-panel-subdomains tbody tr')).toHaveCount(8)
  return state
}

for (const theme of ['light', 'dark']) {
  for (const width of [1440, 390]) {
    test(`Domain tab URLs restore on reload and history: ${theme} ${width}px`, async ({
      page,
    }, testInfo) => {
      const state = await replay(page, 'reader')
      await page.evaluate((value) => {
        document.documentElement.dataset.theme = value
      }, theme)
      await page.setViewportSize({ width, height: 900 })
      await expect(page).toHaveURL(/#domains\/10\?tab=subdomains$/)
      await page.getByRole('tab', { name: 'Business terms', exact: true }).click()
      await expect(page).toHaveURL(/#domains\/10\?tab=business-terms$/)
      await expect(page.locator('#domain-panel-business-terms')).toBeVisible()
      await page.reload()
      await expect(page.getByRole('tab', { name: 'Business terms', exact: true })).toHaveAttribute(
        'aria-selected',
        'true',
      )
      await expect(page.locator('#domain-panel-business-terms')).toBeVisible()
      await page.evaluate((value) => {
        document.documentElement.dataset.theme = value
      }, theme)
      await page.getByRole('tab', { name: 'Stewards', exact: true }).click()
      await expect(page).toHaveURL(/#domains\/10\?tab=stewards$/)
      await expect(page.locator('#domain-panel-stewards')).toBeVisible()
      await page.goBack()
      await expect(page).toHaveURL(/#domains\/10\?tab=business-terms$/)
      await expect(page.locator('#domain-panel-business-terms')).toBeVisible()
      await page.goForward()
      await expect(page).toHaveURL(/#domains\/10\?tab=stewards$/)
      await expect(page.locator('#domain-panel-stewards')).toBeVisible()
      await page.getByRole('tab', { name: 'Overview', exact: true }).click()
      await expect(page).toHaveURL(/#domains\/10$/)
      await page.goto('/#domains/10?tab=business-terms')
      await expect(page.locator('#domain-panel-business-terms')).toBeVisible()
      await page.getByRole('searchbox', { name: 'Search business terms' }).fill('unmatched')
      await expect(page.locator('#domain-panel-business-terms')).toContainText(
        'No business terms match your filters',
      )
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
      await page.screenshot({
        path: testInfo.outputPath(`business-terms-${theme}-${width}.png`),
        fullPage: true,
        animations: 'disabled',
      })
      await expect(page.locator('html')).toHaveAttribute('data-theme', theme)
      expect(state.unexpected).toEqual([])
      expect(state.writes).toEqual([])
    })
  }
}

for (const theme of ['light', 'dark']) {
  for (const width of [1440, 390]) {
    test(`Domain business terms reuse catalogue pagination: ${theme} ${width}px`, async ({
      page,
    }, testInfo) => {
      const state = await replay(page, 'reader')
      await page.setViewportSize({ width, height: 900 })
      await page.evaluate((value) => {
        document.documentElement.dataset.theme = value
      }, theme)
      await page.getByRole('tab', { name: 'Business terms', exact: true }).click()
      const panel = page.locator('#domain-panel-business-terms')
      const names = panel.locator('tbody .business-terms-card__term a')
      await expect(names).toHaveText(
        Array.from({ length: 20 }, (_, index) => `Term ${String(index + 1).padStart(2, '0')}`),
      )
      await expect(panel.getByRole('heading', { name: 'Business terms (45)' })).toBeVisible()
      await expect(panel.locator('#business-terms-domain-filter-trigger')).toHaveCount(0)
      await expect(page.getByRole('heading', { level: 1 })).toHaveText('International')
      await panel.getByRole('button', { name: 'Next', exact: true }).click()
      await expect(names).toHaveText(
        Array.from({ length: 20 }, (_, index) => `Term ${String(index + 21).padStart(2, '0')}`),
      )
      await panel.getByRole('button', { name: 'Next', exact: true }).click()
      await expect(names).toHaveText(['Term 41', 'Term 42', 'Term 43', 'Term 44', 'Term 45'])
      await expect(panel.getByRole('button', { name: 'Next', exact: true })).toBeDisabled()
      await page.evaluate(() => window.scrollTo(0, 0))
      await page.screenshot({
        path: testInfo.outputPath(`domain-terms-page-3-${theme}-${width}.png`),
        fullPage: true,
        animations: 'disabled',
      })
      await panel.getByRole('button', { name: 'Previous', exact: true }).click()
      await expect(names).toHaveCount(20)
      const search = panel.getByRole('searchbox', { name: 'Search business terms' })
      await search.fill('Term 45')
      await expect(names).toHaveText(['Term 45'])
      await expect(panel.getByRole('navigation', { name: 'Term pages' })).toHaveCount(0)
      await search.fill('')
      await expect(names).toHaveText(
        Array.from({ length: 20 }, (_, index) => `Term ${String(index + 1).padStart(2, '0')}`),
      )
      await expect(panel.getByText('Foreign finance term', { exact: true })).toHaveCount(0)
      await page.evaluate(() => window.scrollTo(0, 0))
      await page.screenshot({
        path: testInfo.outputPath(`domain-terms-page-1-${theme}-${width}.png`),
        fullPage: true,
        animations: 'disabled',
      })
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
      const appearance = () =>
        page.locator('.business-terms-card').evaluate((element) => {
          const style = getComputedStyle(element)
          return {
            padding: style.padding,
            background: style.backgroundColor,
            border: style.border,
            radius: style.borderRadius,
            color: style.color,
            font: style.font,
          }
        })
      const domainAppearance = await appearance()
      await page.goto('/#business-terms')
      await expect(page.locator('.business-terms-card tbody tr')).toHaveCount(20)
      await expect(page.getByRole('heading', { name: 'Business terms (46)' })).toBeVisible()
      expect(await appearance()).toEqual(domainAppearance)
      await page.evaluate(() => window.scrollTo(0, 0))
      await page.screenshot({
        path: testInfo.outputPath(`standalone-terms-reference-${theme}-${width}.png`),
        fullPage: true,
        animations: 'disabled',
      })
      expect(state.unexpected).toEqual([])
      expect(state.writes).toEqual([])
    })
  }
}

test('Domain term catalogue retains loading, retry and empty states', async ({ page }) => {
  const state = await replay(page, 'reader')
  await expect(page.getByRole('tab', { name: 'Business terms', exact: true })).toBeVisible()
  let release
  const pending = new Promise((resolve) => {
    release = resolve
  })
  state.beforeTermsRead = () => pending
  state.termsMode = 'error'
  await page.getByRole('tab', { name: 'Business terms', exact: true }).click()
  const panel = page.locator('#domain-panel-business-terms')
  await expect(panel.getByRole('status')).toHaveText('Loading business terms...')
  release()
  await expect(panel.getByRole('alert')).toContainText('Business terms could not be loaded')
  state.beforeTermsRead = null
  state.termsMode = 'ready'
  await panel.getByRole('button', { name: 'Retry', exact: true }).click()
  await expect(panel.locator('tbody tr')).toHaveCount(20)
  await page.getByRole('tab', { name: 'Overview', exact: true }).click()
  state.termsMode = 'empty'
  await page.getByRole('tab', { name: 'Business terms', exact: true }).click()
  await expect(panel.getByRole('heading', { name: 'No business terms available' })).toBeVisible()
  await expect(panel.locator('tbody tr')).toHaveCount(0)
  expect(state.unexpected).toEqual([])
})

test('Domain tab URL changes only after accepting unsaved subdomain edits', async ({ page }) => {
  const state = await replay(page, 'parent-owner')
  const panel = page.locator('#domain-panel-subdomains')
  await panel.getByRole('button', { name: 'Add new subdomain', exact: true }).click()
  await panel.getByRole('textbox', { name: 'Name', exact: false }).fill('Unsaved country')
  await page.getByRole('tab', { name: 'Business terms', exact: true }).click()
  await expect(page.getByRole('dialog')).toContainText('Discard unsaved changes?')
  await expect(page).toHaveURL(/#domains\/10\?tab=subdomains$/)
  await page.getByRole('button', { name: 'Continue editing', exact: true }).click()
  await expect(panel.getByRole('textbox', { name: 'Name', exact: false })).toHaveValue(
    'Unsaved country',
  )
  await page.getByRole('tab', { name: 'Business terms', exact: true }).click()
  await page.getByRole('button', { name: 'Discard changes', exact: true }).click()
  await expect(page).toHaveURL(/#domains\/10\?tab=business-terms$/)
  await expect(page.locator('#domain-panel-business-terms')).toBeVisible()
  await expect(page.getByRole('dialog')).toHaveCount(0)
  expect(state.writes).toEqual([])
  expect(state.unexpected).toEqual([])
})

for (const role of ['admin', 'parent-owner', 'reader']) {
  test(`${role} sees scoped subdomains and only permitted actions`, async ({ page }) => {
    const state = await replay(page, role)
    const panel = page.locator('#domain-panel-subdomains')
    await expect(panel.locator('tbody a.domain-identity__name')).toHaveText(countryNames)
    await expect(panel.getByText('Grandchild', { exact: true })).toHaveCount(0)
    await expect(panel.getByText('Finance', { exact: true })).toHaveCount(0)
    if (role === 'reader') {
      await expect(panel.getByRole('button', { name: 'Add new subdomain' })).toHaveCount(0)
      await expect(panel.locator('.row-actions')).toHaveCount(0)
      return
    }
    if (role === 'parent-owner') {
      await mkdir(output, { recursive: true })
      // Reuse the established Domain table and workspace theme at wide, tablet and narrow sizes.
      for (const theme of ['light', 'dark']) {
        await page.evaluate((value) => {
          document.documentElement.dataset.theme = value
        }, theme)
        for (const width of [1440, 768, 390]) {
          await page.setViewportSize({ width, height: 1000 })
          await expect(panel.getByRole('button', { name: 'Add new subdomain' })).toBeVisible()
          expect(
            await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
          ).toBe(true)
          await page.screenshot({
            path: `${output}/subdomains-${width}-${theme}.png`,
            fullPage: true,
            animations: 'disabled',
          })
        }
      }
      await page.setViewportSize({ width: 1440, height: 1000 })
    }
    await panel.getByRole('searchbox', { name: 'Search domains' }).fill('belg')
    await expect(panel.locator('tbody tr')).toHaveCount(1)
    await panel.getByRole('searchbox', { name: 'Search domains' }).fill('unmatched country')
    await expect(
      panel.getByRole('heading', { name: 'No domains match your filters' }),
    ).toBeVisible()
    await panel.getByRole('searchbox', { name: 'Search domains' }).fill('')
    await panel.getByRole('button', { name: 'Add new subdomain', exact: true }).click()
    await expect(
      panel.getByText('Create a subdomain of International.', { exact: false }),
    ).toBeVisible()
    await expect(panel.locator('#domain-parent')).toHaveCount(0)
    if (role === 'parent-owner') {
      for (const theme of ['light', 'dark']) {
        await page.evaluate((value) => {
          document.documentElement.dataset.theme = value
        }, theme)
        for (const width of [1440, 390]) {
          await page.setViewportSize({ width, height: 1000 })
          await page.screenshot({
            path: `${output}/create-subdomain-${width}-${theme}.png`,
            fullPage: true,
            animations: 'disabled',
          })
        }
      }
      await page.setViewportSize({ width: 1440, height: 1000 })
    }
    await panel.getByRole('textbox', { name: 'Name', exact: false }).fill('New country')
    await page.getByRole('tab', { name: 'Overview', exact: true }).click()
    await expect(page.getByRole('dialog')).toContainText('Discard unsaved changes?')
    await page.getByRole('button', { name: 'Continue editing', exact: true }).click()
    await expect(page).toHaveURL(/#domains\/10\?tab=subdomains$/)
    await expect(panel.getByRole('textbox', { name: 'Name', exact: false })).toHaveValue(
      'New country',
    )
    await panel.getByRole('button', { name: 'Create subdomain', exact: true }).click()
    await expect(panel.locator('tbody tr')).toHaveCount(9)
    expect(state.writes.at(-1).data.parent_domain_id).toBe(10)
    await panel.getByRole('button', { name: 'Edit New country', exact: true }).click()
    await expect(panel.locator('#domain-parent')).toHaveCount(0)
    await panel.getByRole('textbox', { name: 'Name', exact: false }).fill('Updated country')
    await panel.getByRole('button', { name: 'Save changes', exact: true }).click()
    await expect(panel.getByRole('link', { name: 'Updated country', exact: true })).toBeVisible()
    await panel.getByRole('button', { name: 'Delete Updated country', exact: true }).click()
    await expect(page.getByRole('dialog')).toBeVisible()
    await page.getByRole('button', { name: 'Cancel', exact: true }).click()
    expect(state.writes.filter((write) => write.method === 'DELETE')).toHaveLength(0)
    await panel.getByRole('button', { name: 'Delete Updated country', exact: true }).click()
    await page.getByRole('button', { name: 'Delete domain', exact: true }).click()
    await expect(panel.locator('tbody tr')).toHaveCount(8)
    expect(state.unexpected).toEqual([])
  })
}

test('subdomain loading, empty and retryable failure states', async ({ page }) => {
  const state = await replay(page, 'parent-owner')
  const panel = page.locator('#domain-panel-subdomains')
  for (const mode of ['empty', 'error', 'loading']) {
    await page.getByRole('tab', { name: 'Overview', exact: true }).click()
    state.mode = mode
    let release
    if (mode === 'loading')
      state.beforeRead = () =>
        new Promise((resolve) => {
          release = resolve
        })
    await page.getByRole('tab', { name: 'Sub domains', exact: true }).click()
    if (mode === 'empty') {
      await expect(
        panel.getByRole('heading', { name: 'No subdomains have been created' }),
      ).toBeVisible()
    } else if (mode === 'error') {
      await expect(panel.getByRole('alert')).toContainText('Domains could not be loaded')
      state.mode = 'ready'
      await panel.getByRole('button', { name: 'Retry loading domains', exact: true }).click()
      await expect(panel.locator('tbody tr')).toHaveCount(8)
    } else {
      await expect(panel.getByRole('status')).toContainText('Loading domains')
      await expect(panel.getByRole('button', { name: 'Add new subdomain' })).toBeDisabled()
      await expect.poll(() => typeof release).toBe('function')
      state.beforeRead = null
      release()
      await expect(panel.locator('tbody tr')).toHaveCount(8)
    }
  }
  expect(state.unexpected).toEqual([])
})
