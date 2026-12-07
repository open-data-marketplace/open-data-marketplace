import { readFile, mkdir, writeFile } from 'node:fs/promises'
import path from 'node:path'
import { test, expect } from '../fixtures/browser.mjs'

// Real API checks are opt-in and use synthetic records prepared in the existing isolated MySQL database.
const r = process.env.SEARCH_STATE_FIXTURE
  ? JSON.parse(await readFile(process.env.SEARCH_STATE_FIXTURE, 'utf8'))
  : null
const output = process.env.E2E_ARTIFACT_DIR ?? 'test-results/search-state'
test.skip(!r, 'Prepare SEARCH_STATE_FIXTURE in marketplace_test; never target production data.')
const cases = r
  ? [
      [
        'products',
        'products',
        { q: r.query, domain: r.state_domain, status: 'published', sort: 'name-desc', page: 2 },
        '#data-products-search',
        '.data-product-detail-link',
        'Data products',
      ],
      [
        'use-cases',
        'use-cases',
        {
          q: r.query,
          domain: r.state_domain,
          status: 'active',
          type: 'offensive',
          sort: 'name-desc',
          page: 2,
        },
        '#use-cases-search',
        '.use-case-card__main',
        'Use cases',
      ],
      [
        'users',
        'users',
        { q: r.query, role: 'guest', offset: 25 },
        '#users-search',
        'tbody .user-link',
        'Users',
      ],
      [
        'assets',
        'assets',
        { q: r.query, status: 'active', offset: 25 },
        'input[type=search]',
        'tbody a[href^="#assets/"]',
        'Data assets',
      ],
      [
        'domains',
        'domains',
        { q: r.query, sort: 'name-desc' },
        '#domains-discovery-search',
        '.domain-card',
        'Domains',
      ],
      [
        'application-domains',
        'application-domains',
        { q: r.query, owner: r.user },
        '#domain-search',
        'tbody a[href^="#application-domains/"]',
        'Application domains',
      ],
      [
        'glossaries',
        'glossary',
        { q: r.query, domain: r.state_domain, owner: r.user, ascending: false, page: 2 },
        '#glossary-search',
        'tbody .glossary-name a',
        'Glossaries',
      ],
      [
        'terms',
        `glossary/${r.state_glossary}`,
        { q: r.query, status: 'published', owner: r.user, sort: 'name-desc', page: 2 },
        '#glossary-term-search',
        'tbody .term-name a',
        `${r.query} vocabulary`,
      ],
      [
        'cdes',
        'critical-data-elements',
        {
          search: r.query,
          data_domain_id: r.state_domain,
          criticality: 'HIGH',
          status: 'APPROVED',
          sort: 'name-desc',
          offset: 10,
        },
        '#cde-search',
        'tbody a[href^="#critical-data-elements/"]',
        'Critical Data Elements',
      ],
      [
        'sources',
        'admin/technical-metadata/source-systems',
        {
          q: r.query,
          type: 'mysql',
          status: 'active',
          sort: 'name',
          direction: 'desc',
          offset: 12,
        },
        'input[type=search]',
        'tbody a[href^="#admin/technical-metadata/source-systems/"]',
        'Source systems',
      ],
      [
        'search',
        'search',
        { q: r.query, type: 'data-products', domain_ids: r.state_domain, page: 2 },
        '.search-results-hero input[type=search]',
        'a.universal-result-title[href^="#products/"]',
        null,
      ],
      [
        'tag-results',
        `tags/${r.tag}`,
        { q: r.query, type: 'data-products', page: 2 },
        '.search-results-hero input[type=search]',
        'a.universal-result-title[href^="#products/"]',
        null,
      ],
      [
        'classification-results',
        'classifications/public',
        { q: r.query, type: 'data-products', sort: 'name-desc', page: 2 },
        '#classification-entity-search',
        'a.universal-result-title[href^="#products/"]',
        null,
      ],
    ]
  : []

let signedInState
async function signIn(page) {
  // Use the application session flow, preserving authorization and existing login behaviour.
  if (signedInState) {
    await page.context().addCookies(signedInState.cookies)
    await page.goto('/#discover')
    await expect(page.locator('.profile-menu summary')).toBeVisible()
    return
  }
  await page.goto('/#discover')
  await page.getByRole('button', { name: 'Sign in / Register', exact: true }).click()
  await page.locator('#username').fill(r.username)
  await page.locator('#password').fill('Fixture-Password9!')
  await page.getByRole('button', { name: 'Sign in', exact: true }).click()
  await expect(page.locator('.profile-menu summary')).toBeVisible()
  signedInState = await page.context().storageState()
}
async function capture(page, name) {
  // Fresh evidence must contain actual results and never replace historical baselines.
  await page.waitForLoadState('networkidle')
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth - innerWidth),
  ).toBeLessThanOrEqual(1)
  await mkdir(output, { recursive: true })
  await page.screenshot({ path: path.join(output, `${name}.png`) })
}
for (const width of [1440, 1920, 2560])
  for (const [name, route, parameters, input, result, ancestor] of cases) {
    test(`real state round trip: ${name} at ${width}`, async ({ page, browser }) => {
      // Only existing controls are tested; collections without pagination retain their current behaviour.
      const errors = [],
        failures = [],
        requests = []
      page.on('pageerror', (error) => errors.push(error.message))
      page.on('console', (message) => {
        if (message.type() === 'error') errors.push(message.text())
      })
      page.on('response', (response) => {
        if (response.url().includes('/api/') && response.status() >= 400)
          failures.push(`${response.status()} ${response.url()}`)
      })
      page.on('request', (request) => {
        if (request.url().includes('/api/')) requests.push(request.url())
      })
      await page.setViewportSize({
        width,
        height: width === 1440 ? 900 : width === 1920 ? 1080 : 1440,
      })
      await signIn(page)
      await page.goto(
        `/#${route}?${new URLSearchParams(Object.entries(parameters).map(([key, value]) => [key, String(value)]))}`,
      )
      const field = page.locator(input).first(),
        link = page.locator(result).first()
      await expect(field).toHaveValue(r.query)
      await expect(link).toBeVisible()
      await capture(page, `${name}-filtered-${width}`)
      const before = await page.evaluate(() => location.hash),
        text = (await link.textContent()).trim()
      await link.click()
      await expect.poll(() => page.evaluate(() => location.hash)).not.toBe(before)
      await capture(page, `${name}-detail-${width}`)
      await page.goBack()
      await expect(field).toHaveValue(r.query)
      await expect(page.locator(result).first()).toContainText(text)
      expect(await page.evaluate(() => location.hash)).toBe(before)
      await capture(page, `${name}-restored-${width}`)
      await page.goForward()
      if (ancestor)
        await page
          .getByRole('navigation', { name: 'Breadcrumb', exact: true })
          .getByRole('link', { name: ancestor, exact: true })
          .click()
      else await page.goBack() // Search is not a hierarchical ancestor; do not invent a breadcrumb.
      await expect(field).toHaveValue(r.query)
      expect(await page.evaluate(() => location.hash)).toBe(before)
      await page.reload()
      await expect(field).toHaveValue(r.query)
      await expect(page.locator(result).first()).toContainText(text)
      await capture(page, `${name}-reloaded-${width}`)
      const context = await browser.newContext({
        storageState: await page.context().storageState(),
        viewport: page.viewportSize(),
      })
      try {
        // A fresh context has no return cache: the filtered URL must be sufficient.
        const fresh = await context.newPage()
        await fresh.goto(page.url())
        await expect(fresh.locator(input).first()).toHaveValue(r.query)
        await expect(fresh.locator(result).first()).toContainText(text)
      } finally {
        await context.close()
      }
      await field.fill(`${r.query} unavailable & café`)
      if (name === 'search' || name === 'tag-results') await field.press('Enter')
      await expect
        .poll(async () =>
          new URLSearchParams((await page.evaluate(() => location.hash)).split('?')[1]).get(
            name === 'cdes' ? 'search' : 'q',
          ),
        )
        .toBe(`${r.query} unavailable & café`)
      await expect
        .poll(async () => {
          const state = new URLSearchParams(
            (await page.evaluate(() => location.hash)).split('?')[1],
          )
          return [state.get('page') ?? '1', state.get('offset') ?? '0']
        })
        .toEqual(['1', '0'])
      await field.fill(r.query)
      if (name === 'search' || name === 'tag-results') await field.press('Enter')
      await expect(page.locator(result).first()).toBeVisible()
      const clear = page
        .getByRole('button', { name: /^(Clear all|Clear filters|Reset)$/ })
        .filter({ visible: true })
        .first()
      if (await clear.count()) {
        await clear.click()
        await expect(field).toHaveValue('')
        await capture(page, `${name}-reset-${width}`)
      }
      expect(errors).toEqual([])
      expect(failures).toEqual([])
      expect(requests.length).toBeLessThan(300)
      await writeFile(
        path.join(output, `${name}-${width}-verification.json`),
        JSON.stringify({ before, text, errors, failures, apiRequests: requests.length }, null, 2),
      )
    })
  }
