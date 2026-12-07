import { readFile, mkdir } from 'node:fs/promises'
import { test, expect } from '../fixtures/browser.mjs'
import brandingDefaults from '../../src/services/generated/branding_defaults.json' with { type: 'json' }

const responses = JSON.parse(
  await readFile(new URL('../fixtures/page-header-responses.json', import.meta.url), 'utf8'),
)
// Bootstrap identity and the explicit default version scope share the recorded catalogue contract.
responses['GET /api/branding/public'] = {
  status: 200,
  body: { ...brandingDefaults, revision: 1 },
}
responses[
  'GET /api/data-products/discovery?search=&sort=name-asc&offset=0&limit=20&version_scope=all'
] = responses['GET /api/data-products/discovery?search=&sort=name-asc&offset=0&limit=20']
// Published Product headers request the current review summary without starting a review.
responses['GET /api/data-products/1/reviews?limit=10&summary_only=true'] = {
  status: 200,
  body: { items: [], latest_completed: null, active: null },
}

const contractPage =
  responses[
    'GET /api/data-use-contracts?search=&page=1&page_size=5&sort_by=submitted_at&sort_direction=desc&use_case_id=2'
  ]
const contractSummary = {
  status: 200,
  body: {
    total: 2,
    proposed: 2,
    approved: 0,
    implemented: 0,
    rejected: 0,
    my_reviews: 1,
    my_requests: 1,
  },
}
async function replay(page, overrides = {}) {
  // Reuse the curated demo bodies; unmatched requests never reach a database.
  const unexpected = []
  await page.route('**/api/**', async (route) => {
    const request = route.request(),
      url = new URL(request.url())
    const body = request.method() === 'POST' ? ` ${request.postData()}` : ''
    const key = `${request.method()} ${url.pathname}${url.search}${body}`
    // Prefer the recorded and explicit capability responses over the read-only fallback.
    const response =
      url.pathname === '/api/authorization/capabilities'
        ? (responses[key] ?? overrides[url.pathname])
        : (overrides[url.pathname] ?? responses[key])
    if (!response && url.pathname === '/api/authorization/capabilities')
      return route.fulfill({
        json: { resource_type: url.searchParams.get('resource_type'), read: true },
      })
    if (!response) {
      unexpected.push(key)
      return route.fulfill({ status: 501, json: { detail: 'Missing fixture' } })
    }
    if (response.delay) await new Promise((resolve) => setTimeout(resolve, response.delay))
    return route.fulfill({ status: response.status, json: response.body })
  })
  return unexpected
}
async function open(page, route) {
  // A fresh document avoids accepting content from the preceding hash while a lazy page loads.
  await page.goto(`/?breadcrumb-test=${encodeURIComponent(route)}#${route}`)
  await page.waitForLoadState('networkidle')
  await expect(page.getByRole('navigation', { name: 'Breadcrumb', exact: true })).toHaveCount(1)
}

test('static ancestors, Home, direct loading, refresh and hash history work', async ({ page }) => {
  const unexpected = await replay(page)
  await open(page, 'products/1')
  const nav = page.getByRole('navigation', { name: 'Breadcrumb', exact: true })
  await expect(nav.locator('[aria-current=page]')).toHaveText('Customer Profile Data Product')
  await expect(nav.locator('a[aria-current=page]')).toHaveCount(0)
  await nav.getByRole('link', { name: 'Data products', exact: true }).click()
  await expect(page).toHaveURL(/#products$/)
  await expect(page.locator('#data-products-title')).toBeVisible()
  await page.goBack()
  await expect(page).toHaveURL(/#products\/1$/)
  await expect(nav.locator('[aria-current=page]')).toHaveText('Customer Profile Data Product')
  await page.goForward()
  await expect(page).toHaveURL(/#products$/)
  await page.reload()
  await expect(page.locator('#data-products-title')).toBeVisible()
  await nav.getByRole('link', { name: 'Home', exact: true }).focus()
  await expect(nav.getByRole('link', { name: 'Home', exact: true })).toBeFocused()
  expect(
    await nav
      .getByRole('link', { name: 'Home', exact: true })
      .evaluate((e) => getComputedStyle(e).outlineStyle),
  ).toBe('solid')
  // The destination has its own discovery requests, validated natively; no fabricated Home page is used.
  expect(unexpected).toEqual([])
})

test('vocabulary and Home breadcrumbs match catalogue overview positioning', async ({ page }) => {
  test.setTimeout(120000)
  await replay(page)
  // Catalogue overviews share the same breadcrumb inset at every supported viewport and theme.
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    for (const viewport of [
      { width: 390, height: 844 },
      { width: 768, height: 1024 },
      { width: 1440, height: 900 },
      { width: 1920, height: 1080 },
    ]) {
      await page.setViewportSize(viewport)
      const insets = []
      const positions = []
      for (const route of ['products', 'use-cases', 'glossary', 'business-terms', 'discover']) {
        await open(page, route)
        await page.evaluate((theme) => {
          document.documentElement.dataset.theme = theme
        }, theme)
        const position = await page.locator('.app-breadcrumb').evaluate((breadcrumb) => {
          const hero = breadcrumb.closest('.entity-hero, .hero')
          const rect = breadcrumb.getBoundingClientRect()
          return {
            inset: rect.top - hero.getBoundingClientRect().top,
            left: rect.left,
            height: rect.height,
          }
        })
        positions.push(position)
        insets.push(position.inset)
      }
      expect(insets[2]).toBe(insets[0])
      expect(insets[2]).toBe(insets[1])
      expect(insets[3]).toBe(insets[0])
      expect(insets[3]).toBe(insets[1])
      expect(positions[4]).toEqual(positions[0])
    }
  }
})

test('Business Term and Data Asset details share the standardized full-width hero', async ({
  page,
}) => {
  test.setTimeout(120000)
  const term = responses['GET /api/business-terms/242'].body
  const glossary = responses['GET /api/glossaries/32'].body
  await replay(page, {
    '/api/business-terms/242/graph': {
      status: 200,
      body: {
        mode: 'term_neighborhood',
        root_id: term.id,
        nodes: [
          {
            id: term.id,
            name: term.name,
            definition_preview: term.definition,
            glossary_id: glossary.id,
            glossary_name: glossary.name,
            published_revision_id: term.published_revision_id,
            distance_from_root: 0,
            is_root: true,
            more_neighbors: 0,
          },
        ],
        edges: [],
        limits: {
          depth: 1,
          node_limit: 100,
          edge_limit: 200,
          direction: 'both',
          relationship_type_ids: [],
        },
        truncation: { truncated: false, reasons: [], next_cursor: null },
      },
    },
  })
  // Compare the requested detail pages against the actual standardized Glossary header.
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme, reducedMotion: 'reduce' })
    for (const width of [390, 768, 1440, 1920]) {
      await page.setViewportSize({ width, height: 1000 })
      const measurements = []
      for (const route of [
        'glossary',
        'assets/425',
        'business-terms/242',
        'business-terms/242/relationships',
      ]) {
        await open(page, route)
        const hero = page.locator('.marketplace-page-frame[data-page-frame] > .entity-hero--bleed')
        await expect(hero).toHaveClass(/entity-hero--bleed/)
        await expect(hero.locator('.app-breadcrumb')).toHaveClass(/app-breadcrumb--overlay/)
        await expect(page.locator('h1')).toHaveCount(1)
        measurements.push(
          await hero.evaluate((element) => {
            const bounds = element.getBoundingClientRect()
            const breadcrumb = element
              .querySelector('.app-breadcrumb__list')
              .getBoundingClientRect()
            const copy = element.querySelector('.domains-hero__copy').getBoundingClientRect()
            const icon = element.querySelector('.entity-hero-icon').getBoundingClientRect()
            return {
              heroLeft: bounds.left,
              heroTop: bounds.top,
              heroWidth: bounds.width,
              breadcrumbLeft: breadcrumb.left,
              breadcrumbInset: breadcrumb.top - bounds.top,
              copyLeft: copy.left,
              iconWidth: icon.width,
              iconHeight: icon.height,
              overflow: document.documentElement.scrollWidth > document.documentElement.clientWidth,
            }
          }),
        )
        if (route !== 'glossary') {
          // Detail pages use the requested quiet gradient while retaining shared hero geometry.
          await expect(hero).toHaveAttribute('data-hero-variant', 'neutral')
          await expect(hero).toHaveCSS('background-image', /linear-gradient/)
          if (route.startsWith('assets/'))
            await expect(hero.locator('.entity-hero-icon')).toHaveAttribute(
              'data-asset-kind',
              'column',
            )
          else
            await expect(hero.locator('.entity-hero-icon')).toHaveAttribute(
              'data-entity-icon',
              'book-open',
            )
          const home = hero.getByRole('link', { name: 'Home', exact: true })
          await home.focus()
          await expect(home).toBeFocused()
          expect(await home.evaluate((element) => getComputedStyle(element).outlineStyle)).toBe(
            'solid',
          )
        }
        await page.screenshot({
          path: test.info().outputPath(`${route.replaceAll('/', '-')}-${theme}-${width}.png`),
        })
      }
      const [overview, asset, term, relationships] = measurements
      expect(asset).toEqual(overview)
      // The shared frame aligns the detail and overview content across viewports.
      expect(term).toEqual(overview)
      expect(relationships).toEqual(term)
      expect(measurements[0].heroWidth).toBe(width)
      expect(measurements[0].overflow).toBe(false)
      await page.getByRole('link', { name: 'Overview', exact: true }).click()
      await expect(page.locator('.business-term-definition')).toBeVisible()
      await page.getByRole('link', { name: 'Relationships', exact: true }).click()
      await expect(page).toHaveURL(/#business-terms\/242\/relationships$/)
    }
  }
})

test('standard landing overviews share glossary breadcrumb, title and leading-icon alignment', async ({
  page,
}) => {
  test.setTimeout(120000)
  await replay(page, {
    '/api/data-products/discovery':
      responses['GET /api/data-products/discovery?search=&sort=name-asc&offset=0&limit=20'],
    '/api/data-use-contracts': contractPage,
    '/api/data-use-contracts/summary': contractSummary,
    '/api/use-cases': responses['GET /api/use-cases?search=&sort=name-asc&offset=0&limit=12'],
    '/api/data-products/ownership-tasks/me/summary': {
      status: 200,
      body: { open: 0, completed: 0 },
    },
    '/api/data-products/ownership-tasks/me': {
      status: 200,
      body: { items: [], total: 0 },
    },
    '/api/data-use-contracts/pending-reviews/me': {
      status: 200,
      body: { items: [], total: 0, page: 1, page_size: 5, total_pages: 0 },
    },
    '/api/data-use-contracts/reviews/me/summary': {
      status: 200,
      body: { pending: 0, approved: 0, rejected: 0, completed_by_me: 0 },
    },
    '/api/data-issues/summary': {
      status: 200,
      body: { total: 0, by_status: {}, by_closure_outcome: {} },
    },
    '/api/admin/users': {
      status: 200,
      body: {
        items: [responses['GET /api/auth/session'].body],
        total: 1,
        catalogue_total: 1,
        offset: 0,
        limit: 25,
      },
    },
    '/api/authorization/capabilities': {
      status: 200,
      body: { resource_type: 'user', read: true, create: true, edit: true },
    },
    '/api/data-management-maturity/overview': {
      status: 200,
      body: {
        definitions: [],
        summary: [],
        rows: [],
        filters: {
          requested_domain_ids: [],
          resolved_domain_ids: [],
          domain_scope: 'direct',
          include_enterprise_shared: true,
          include_unassigned: true,
          kpi_keys: [],
        },
        evaluation: {
          evaluation_completed_at: '2026-10-27T14:00:00Z',
          effective_contract_date: '2026-10-27',
          effective_contract_timezone: 'UTC',
        },
      },
    },
    '/api/data-management-maturity/coverage/overview': {
      status: 503,
      body: { detail: 'Coverage outside this layout fixture' },
    },
  })
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    for (const width of [390, 768, 1440, 1920]) {
      await page.setViewportSize({ width, height: 900 })
      const measurements = []
      for (const route of [
        'glossary',
        'products',
        'data-use-contracts',
        'admin/data-use-contracts',
        'requests',
        'my-tasks',
        'users',
        'data-management-maturity',
      ]) {
        await open(page, route)
        if (route === 'products')
          await expect(page.locator('.marketplace-page-header button.create-button')).toBeVisible()
        if (route.includes('data-use-contracts') || route === 'requests') {
          await expect(page.getByRole('link', { name: 'DUC-0002', exact: true })).toBeVisible()
          await expect(page.locator('.entity-hero-icon')).toHaveAttribute(
            'data-entity-icon',
            'scroll-text',
          )
          await expect(page.locator('.app-breadcrumb')).toHaveClass(/app-breadcrumb--overlay/)
          const action = page.getByRole('button', { name: 'Request data access', exact: true })
          await action.focus()
          expect(await action.evaluate((e) => getComputedStyle(e).outlineStyle)).toBe('solid')
        }
        await page.evaluate((theme) => {
          document.documentElement.dataset.theme = theme
        }, theme)
        measurements.push(
          await page
            .locator('.marketplace-page-frame[data-page-frame] > .entity-hero--bleed')
            .evaluate((hero) => {
              const bounds = hero.getBoundingClientRect()
              const breadcrumb = hero.querySelector('.app-breadcrumb__list').getBoundingClientRect()
              const copy = hero.querySelector('.domains-hero__copy').getBoundingClientRect()
              const icon = hero.querySelector('.entity-hero-icon').getBoundingClientRect()
              return {
                heroLeft: bounds.left,
                heroTop: bounds.top,
                heroWidth: bounds.width,
                breadcrumbLeft: breadcrumb.left,
                breadcrumbInset: breadcrumb.top - bounds.top,
                copyLeft: copy.left,
                copyInset: copy.top - bounds.top,
                iconWidth: icon.width,
                iconHeight: icon.height,
                overflow:
                  document.documentElement.scrollWidth > document.documentElement.clientWidth,
              }
            }),
        )
        if (route !== 'glossary' && process.env.E2E_ARTIFACT_DIR) {
          await mkdir(process.env.E2E_ARTIFACT_DIR, { recursive: true })
          await page.screenshot({
            path: `${process.env.E2E_ARTIFACT_DIR}/${route.replaceAll('/', '-')}-${theme}-${width}.png`,
          })
        }
      }
      for (const measurement of measurements.slice(1)) expect(measurement).toEqual(measurements[0])
      expect(measurements[1].heroWidth).toBe(width)
      expect(measurements[1].overflow).toBe(false)
    }
  }
})

test('contract hero persists through queue states and preserves keyboard and request actions', async ({
  page,
}) => {
  test.setTimeout(120000)
  const overrides = {
    '/api/data-use-contracts': contractPage,
    '/api/data-use-contracts/summary': contractSummary,
    '/api/use-cases': responses['GET /api/use-cases?search=&sort=name-asc&offset=0&limit=12'],
  }
  await replay(page, overrides)
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  const hero = page.locator('.marketplace-page-frame[data-page-frame] > .entity-hero--bleed')
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    for (const width of [390, 1440]) {
      await page.setViewportSize({ width, height: 900 })
      for (const state of ['loading', 'empty', 'error']) {
        overrides['/api/data-use-contracts'] =
          state === 'error'
            ? { status: 503, body: { detail: 'Contracts temporarily unavailable.' } }
            : state === 'empty'
              ? {
                  status: 200,
                  body: { items: [], total: 0, page: 1, page_size: 25, total_pages: 0 },
                }
              : { ...contractPage, delay: 5000 }
        await page.goto(`/?contract-state=${theme}-${width}-${state}#data-use-contracts`)
        await page.evaluate((theme) => {
          document.documentElement.dataset.theme = theme
        }, theme)
        const message =
          state === 'loading'
            ? page.getByText('Loading data use contracts…', { exact: true })
            : page.getByRole('heading', {
                name:
                  state === 'empty'
                    ? 'No data use contracts found'
                    : 'Data use contracts could not be loaded',
                exact: true,
              })
        await expect(message).toBeVisible()
        await expect(
          hero.getByRole('heading', { name: 'Data use contracts', exact: true }),
        ).toBeVisible()
        await expect(hero.locator('.entity-hero-icon')).toBeVisible()
        await expect(page.locator('.app-breadcrumb')).toHaveCount(1)
        expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
          true,
        )
        if (process.env.E2E_ARTIFACT_DIR)
          await page.screenshot({
            path: `${process.env.E2E_ARTIFACT_DIR}/contract-${state}-${theme}-${width}.png`,
            fullPage: true,
          })
        if (state === 'loading')
          await expect(page.getByRole('link', { name: 'DUC-0002', exact: true })).toBeVisible({
            timeout: 10000,
          })
        if (state === 'error') {
          overrides['/api/data-use-contracts'] = contractPage
          await page.getByRole('button', { name: 'Retry contracts', exact: true }).click()
          await expect(page.getByRole('link', { name: 'DUC-0002', exact: true })).toBeVisible()
        }
      }
      const approved = page.getByRole('tab', { name: /^Approved/ })
      await approved.click()
      await expect(approved).toHaveAttribute('aria-selected', 'true')
      await expect(page.locator('#duc-status')).toBeDisabled()
      await approved.press('ArrowLeft')
      const myRequests = page.getByRole('tab', { name: /^My requests/ })
      await expect(myRequests).toHaveAttribute('aria-selected', 'true')
      await expect(myRequests).toBeFocused()
      await myRequests.press('Home')
      await expect(page.getByRole('tab', { name: /^All contracts/ })).toHaveAttribute(
        'aria-selected',
        'true',
      )
      await page.getByRole('searchbox', { name: 'Search contracts', exact: true }).fill('customer')
      await expect(page).toHaveURL(/search=customer/)
      await page.getByRole('button', { name: 'Clear filters', exact: true }).click()
      await expect(page).not.toHaveURL(/search=customer/)
      const request = hero.getByRole('button', { name: 'Request data access', exact: true })
      await request.hover()
      await request.click()
      await expect(page).toHaveURL(/#data-use-contracts\/request$/)
    }
  }
  expect(errors).toEqual([])
})

test('mobile ancestors remain reachable and Escape restores disclosure focus', async ({ page }) => {
  await replay(page)
  await page.setViewportSize({ width: 390, height: 844 })
  await open(page, 'business-terms/242')
  const nav = page.getByRole('navigation', { name: 'Breadcrumb', exact: true })
  await expect(nav.locator('[aria-current=page]')).toHaveText('Employee')
  // The accessible summary is a native disclosure, not an ARIA menu with artificial tab stops.
  const summary = nav.locator('summary')
  await expect(summary).toHaveAttribute('aria-label', 'Show 2 hidden ancestors')
  await summary.focus()
  await summary.press('Enter')
  await expect(nav.locator('details')).toHaveAttribute('open', '')
  await expect(nav.locator('.app-breadcrumb__menu a')).toHaveText(['Glossaries', 'Workforce'])
  await summary.press('Escape')
  await expect(summary).toBeFocused()
  await expect(nav.locator('details')).not.toHaveAttribute('open', '')
  await summary.press('Enter')
  await summary.press('Tab')
  await expect(nav.locator('.app-breadcrumb__menu a').first()).toBeFocused()
  await nav.locator('.app-breadcrumb__menu a').first().press('Tab')
  await expect(nav.locator('.app-breadcrumb__menu a').last()).toBeFocused()
  await nav.locator('.app-breadcrumb__menu a').last().press('Enter')
  await expect(page).toHaveURL(/#glossary\/32$/)
  await expect(page.getByRole('heading', { name: 'Workforce', exact: true })).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
})

test('long dynamic labels preserve names without overflow or growing the pill', async ({
  page,
}) => {
  const original = responses['GET /api/data-products/1']
  const name = 'Customer Profile and International Business Relationship Information '.repeat(5)
  await replay(page, { '/api/data-products/1': { ...original, body: { ...original.body, name } } })
  for (const width of [1440, 1920, 2560, 390]) {
    await page.setViewportSize({ width, height: width === 390 ? 844 : 900 })
    await open(page, 'products/1')
    const current = page.locator('.app-breadcrumb [aria-current=page]')
    await expect(current).toHaveText(name.trim())
    await expect(current).toHaveAttribute('title', name)
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
    if (width >= 1440)
      expect((await page.locator('.app-breadcrumb').boundingBox()).width).toBeLessThan(800)
    expect((await page.locator('.app-breadcrumb').boundingBox()).height).toBe(
      width === 390 ? 46 : 36,
    )
    if (process.env.E2E_ARTIFACT_DIR) {
      await mkdir(process.env.E2E_ARTIFACT_DIR, { recursive: true })
      await page.screenshot({
        path: `${process.env.E2E_ARTIFACT_DIR}/long-product-name-${width}.png`,
      })
    }
  }
})

test('missing data replaces loading breadcrumbs with safe catalogue recovery', async ({ page }) => {
  await replay(page, {
    '/api/data-products/1': { status: 404, body: { detail: 'Not found' }, delay: 500 },
  })
  await page.goto('/?breadcrumb-missing#products/1')
  const nav = page.getByRole('navigation', { name: 'Breadcrumb', exact: true })
  await expect(nav).toBeVisible()
  await expect(
    page.getByRole('heading', { name: "We couldn't find this page", exact: true }),
  ).toBeVisible()
  await expect(nav).toHaveCount(1)
  await expect(nav.locator('a[aria-current=page]')).toHaveCount(0)
  // Completed primary 404s use the shell's standard recovery page instead of an entity trail.
  await expect(nav.locator('[aria-current=page]')).toHaveText('Not found')
  await expect(nav.getByRole('link', { name: 'Marketplace', exact: true })).toHaveAttribute(
    'href',
    '#products',
  )
  await expect(page.getByRole('button', { name: 'Back to catalogue', exact: true })).toBeVisible()
})

test('Agent and saved access-review workflows share the same breadcrumb without executing actions', async ({
  page,
}) => {
  // Reuse the existing access-review unit fixture; no review or conversation is created in a database.
  const review = {
    id: 8,
    request_key: '5dcf5ef9-0113-4c70-b355-0add56dca920',
    state: 'review_required',
    information: {
      use_case_id: 7,
      data_product_ids: [3],
      purpose: 'Analyze retention',
      justification: 'Improve customer outcomes',
      start_date: '2026-10-21',
      end_date: null,
    },
    summary: {
      use_case_id: 7,
      use_case_name: 'Customer retention',
      products: [{ id: 3, name: 'Customer 360', owner_id: 2, owner_name: 'Product owner' }],
    },
    review_url: '#access-requests/8',
  }
  const unexpected = await replay(page, {
    '/api/agent/readiness': { status: 200, body: { ready: true } },
    '/api/agent/conversations': { status: 200, body: [] },
    '/api/data-use-contract-access-requests/8': { status: 200, body: review },
  })
  for (const [route, label] of [
    ['ask-the-agent', 'Ask the agent'],
    ['access-requests/8', 'Review access request'],
  ]) {
    for (const viewport of [
      { width: 1440, height: 900 },
      { width: 1920, height: 1080 },
      { width: 2560, height: 1440 },
      { width: 390, height: 844 },
    ]) {
      await page.setViewportSize(viewport)
      await open(page, route)
      const nav = page.getByRole('navigation', { name: 'Breadcrumb', exact: true })
      await expect(nav.locator('[aria-current=page]')).toHaveText(label)
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
      if (process.env.E2E_ARTIFACT_DIR) {
        await mkdir(process.env.E2E_ARTIFACT_DIR, { recursive: true })
        await page.screenshot({
          path: `${process.env.E2E_ARTIFACT_DIR}/${route.replaceAll('/', '-')}-${viewport.width}-fixture.png`,
        })
      }
    }
  }
  // The review's Agent ancestor also follows the normal hash dispatcher using keyboard activation.
  await page
    .getByRole('navigation', { name: 'Breadcrumb', exact: true })
    .getByRole('link', { name: 'Ask the agent', exact: true })
    .press('Enter')
  await expect(page).toHaveURL(/#ask-the-agent$/)
  await expect(page.locator('.app-breadcrumb [aria-current=page]')).toHaveText('Ask the agent')
  expect(unexpected).toEqual([])
})

test('missing lineage assets offer catalogue recovery without a dead entity ancestor', async ({
  page,
}) => {
  // A missing record must not turn the requested ID into a navigable parent entity.
  const unexpected = await replay(page, {
    '/api/assets/425': { status: 404, body: { detail: 'Not found' } },
  })
  await open(page, 'assets/425?tab=lineage')
  await expect(
    page.getByRole('heading', { name: "We couldn't find this page", exact: true }),
  ).toBeVisible()
  const nav = page.getByRole('navigation', { name: 'Breadcrumb', exact: true })
  // The shared missing-page contract replaces tab ancestry after the entity read fails.
  await expect(nav.getByRole('link', { name: 'Marketplace', exact: true })).toHaveAttribute(
    'href',
    '#products',
  )
  await expect(nav.locator('a[href="#assets/425"]')).toHaveCount(0)
  await expect(nav.locator('[aria-current=page]')).toHaveText('Not found')
  expect(unexpected).toEqual([])
})

test('workspace breadcrumbs share the Home gradient and retain keyboard focus in both themes', async ({
  page,
}, testInfo) => {
  test.setTimeout(120000)
  // Compare rendered surfaces across all three placements without changing the route fixtures.
  const unexpected = await replay(page)
  const nav = page.getByRole('navigation', { name: 'Breadcrumb', exact: true })
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    for (const [width, height] of [
      [390, 844],
      [768, 1024],
      [1440, 900],
      [1920, 1080],
    ]) {
      await page.setViewportSize({ width, height })
      await open(page, 'discover')
      await expect(page.locator('html')).toHaveAttribute('data-theme', theme)
      const gradient = await nav.evaluate((element) => getComputedStyle(element).backgroundImage)
      const border = await nav.evaluate((element) => getComputedStyle(element).borderColor)
      expect(gradient).toMatch(/^linear-gradient\(/)
      expect(border).not.toBe('rgba(0, 0, 0, 0)')
      await nav.screenshot({ path: testInfo.outputPath(`home-${theme}-${width}.png`) })
      for (const route of ['products', 'products/1']) {
        await open(page, route)
        await expect(nav).toHaveCSS('background-image', gradient)
        await expect(nav).toHaveCSS('border-color', border)
        await nav.screenshot({
          path: testInfo.outputPath(`${route.replace('/', '-')}-${theme}-${width}.png`),
        })
      }
    }

    // Surface refinements preserve the workspace glyph hierarchy and usable keyboard focus.
    await page.setViewportSize({ width: 1440, height: 900 })
    await open(page, 'products/1')
    const styles = await nav.evaluate((element) => {
      const css = getComputedStyle(element)
      const color = (selector) => getComputedStyle(element.querySelector(selector)).color
      return {
        radius: css.borderRadius,
        height: element.getBoundingClientRect().height,
        home: color('.app-breadcrumb__home'),
        chevron: color('.app-breadcrumb__separator'),
        current: color('.app-breadcrumb__current'),
      }
    })
    expect(styles.radius).toBe('999px')
    expect(styles.height).toBe(36)
    expect(styles.home).toBe(theme === 'light' ? 'rgb(16, 38, 74)' : 'rgb(183, 200, 232)')
    expect(styles.chevron).toBe(styles.home)
    expect(styles.current).toBe(styles.home)
    const home = nav.getByRole('link', { name: 'Home', exact: true })
    await home.focus()
    expect(await home.evaluate((element) => getComputedStyle(element).outlineStyle)).toBe('solid')
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  }
  expect(unexpected.filter((request) => request.includes('/api/data-products/'))).toEqual([])
})

test('breadcrumb identity glyphs retain entity colors and the ancestor control retains contrast', async ({
  page,
}) => {
  // Entity icons preserve their domain identity while workspace chrome uses the scoped navy/slate palette.
  await replay(page)
  const directory = process.env.E2E_ARTIFACT_DIR ?? '/tmp/breadcrumb-orange-icons'
  await mkdir(directory, { recursive: true })
  for (const [name, width, height, theme] of [
    ['desktop', 1440, 900, 'light'],
    ['wide', 1920, 1080, 'light'],
    ['tablet', 768, 1024, 'light'],
    ['mobile', 390, 844, 'light'],
    ['dark', 1440, 900, 'dark'],
  ]) {
    await page.setViewportSize({ width, height })
    await open(page, 'business-terms/242')
    await page.evaluate((value) => {
      document.documentElement.dataset.theme = value
    }, theme)
    const nav = page.getByRole('navigation', { name: 'Breadcrumb', exact: true })
    const assertIdentity = async () => {
      // Include icons in the narrow ancestor disclosure, not only visible top-level crumbs.
      const colors = await nav
        .locator('svg:not(summary svg)')
        .evaluateAll((icons) => icons.map((icon) => getComputedStyle(icon).color))
      expect(colors.length).toBeGreaterThan(3)
      expect(colors).toContain(theme === 'light' ? 'rgb(124, 58, 237)' : 'rgb(195, 163, 255)')
      await expect(nav.locator('summary svg')).toHaveCSS(
        'color',
        theme === 'light' ? 'rgb(16, 38, 74)' : 'rgb(183, 200, 232)',
      )
    }
    await assertIdentity()
    const home = nav.getByRole('link', { name: 'Home', exact: true })
    await home.hover()
    await assertIdentity()
    await home.focus()
    await assertIdentity()
    await page.mouse.move(width - 1, height - 1)
    await home.blur()
    await nav.screenshot({ path: `${directory}/${name}-breadcrumb.png`, animations: 'disabled' })
    await page.screenshot({ path: `${directory}/${name}-page.png`, animations: 'disabled' })
    if (name === 'mobile') {
      await nav.locator('summary').click()
      await assertIdentity()
      await page.screenshot({ path: `${directory}/mobile-ancestors.png`, animations: 'disabled' })
      await page.keyboard.press('Escape')
      await expect(nav.locator('summary')).toBeFocused()
    }
    // Purple remains the glossary/term identity outside this navigation-specific presentation.
    const headingIcon = page
      .locator('.entity-hero-icon[data-entity-type="glossary"]')
      .filter({ visible: true })
      .first()
    await expect(headingIcon.locator('svg')).not.toHaveCSS('color', 'rgb(255, 102, 0)')
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  }
  // Match the reported glossary hierarchy in addition to the deeper Business Term route.
  await page.setViewportSize({ width: 1440, height: 900 })
  await open(page, 'glossary/32')
  const glossary = page.getByRole('navigation', { name: 'Breadcrumb', exact: true })
  await expect(glossary.locator('.entity-icon svg')).toHaveCount(2)
  for (const icon of await glossary.locator('.entity-icon svg').all())
    await expect(icon).toHaveCSS('color', 'rgb(124, 58, 237)')
  await glossary.screenshot({
    path: `${directory}/glossary-breadcrumb.png`,
    animations: 'disabled',
  })
})
