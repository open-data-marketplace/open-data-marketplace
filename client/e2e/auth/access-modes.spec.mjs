import { readFile, mkdir, writeFile } from 'node:fs/promises'
import path from 'node:path'
import { pathToFileURL } from 'node:url'
import { test, expect } from '../fixtures/browser.mjs'
import { buttonContrasts } from '../fixtures/button-contrast.mjs'

// Real API/SQL validation is opt-in and uses only the explicitly prepared isolated *_test database.
const fixturePath = process.env.ACCESS_MODE_FIXTURE
const records = fixturePath ? JSON.parse(await readFile(fixturePath, 'utf8')) : null
const publicBase = process.env.ACCESS_PUBLIC_URL ?? 'http://127.0.0.1:8087'
const privateBase = process.env.ACCESS_PRIVATE_URL ?? 'http://127.0.0.1:8088'
// Preserve reviewed access-mode evidence when collecting new regression captures.
const output = pathToFileURL(
  path.resolve(process.env.E2E_ARTIFACT_DIR ?? 'test-results/evidence', 'access-modes/after') + '/',
)
const sizes = [
  { width: 1440, height: 900 },
  { width: 1920, height: 1080 },
  { width: 2560, height: 1440 },
  { width: 390, height: 844 },
  { width: 834, height: 1112 },
]
const measurements = []
await mkdir(output, { recursive: true })
test.skip(
  !records,
  'Set ACCESS_MODE_FIXTURE to prepared isolated MySQL fixture IDs; never run writes against the development database.',
)

async function capture(page, name, viewport) {
  // Geometry and screenshots are state-aware; this phase never replaces historical baselines.
  await page.waitForLoadState('networkidle')
  // Hash navigation can retain an earlier network-idle milestone while contextual cards still load.
  await page.waitForFunction(() => {
    const visible = (element) =>
      Boolean(element?.getBoundingClientRect().width && element?.getBoundingClientRect().height)
    const pending = [...document.querySelectorAll('[role="status"]')].filter(visible)
    return (
      pending.every(
        (element) => !/^Loading(?! complete)(?:\s|…|\.|$)/.test(element.innerText.trim()),
      ) && ![...document.querySelectorAll('[aria-busy="true"]')].some(visible)
    )
  })
  await page.evaluate(() => document.fonts.ready)
  const values = await page.evaluate(() => {
    const box = (e) => {
      if (!e) return null
      const r = e.getBoundingClientRect(),
        s = getComputedStyle(e)
      if (!r.width || !r.height) return null
      return {
        x: r.x,
        y: r.y,
        width: r.width,
        height: r.height,
        color: s.color,
        background: s.backgroundColor,
        border: s.border,
        radius: s.borderRadius,
        shadow: s.boxShadow,
        padding: s.padding,
        gap: s.gap,
        blur: s.backdropFilter,
      }
    }
    return {
      viewport: { width: innerWidth, height: innerHeight },
      overflow: Math.max(0, document.documentElement.scrollWidth - innerWidth),
      header: box(document.querySelector('.global-header')),
      account: box(document.querySelector('.account-entry, .profile-menu summary')),
      menu: box(document.querySelector('.profile-panel')),
      breadcrumb: box(document.querySelector('.app-breadcrumb')),
      main: box(document.querySelector('#main-content')),
      hero: box(document.querySelector('.entity-hero,.hero')),
    }
  })
  const file = `${name}-${viewport.width}.png`
  await page.screenshot({ path: new URL(file, output).pathname })
  measurements.push({
    name,
    file,
    route: page.url(),
    timestamp: new Date().toISOString(),
    units: 'CSS px; computed styles retain units',
    ...values,
  })
  await writeFile(
    new URL('../measurements.json', output),
    JSON.stringify(measurements, null, 2) + '\n',
  )
  expect(values.overflow, `${name}: document horizontal overflow`).toBeLessThanOrEqual(1)
  if (values.header) expect(values.header.height).toBeGreaterThanOrEqual(68)
}
async function login(page) {
  // Existing local authentication establishes a real HttpOnly session, never a browser-injected identity.
  await page.locator('#username').fill(records.username)
  await page.locator('#password').fill('Fixture-Password9!')
  await page.getByRole('button', { name: 'Sign in', exact: true }).click()
  await expect(page.locator('.profile-menu summary')).toBeVisible()
}

for (const viewport of sizes)
  test(`public-default discovery and visual header ${viewport.width}`, async ({ page }) => {
    const errors = []
    page.on('pageerror', (error) => errors.push(error.message))
    page.on('console', (message) => {
      if (message.type() === 'error') errors.push(message.text())
    })
    await page.setViewportSize(viewport)
    const config = await page.request.get(`${publicBase}/api/config/public`)
    expect((await config.json()).access_mode).toBe('public')
    await page.goto(publicBase)
    await expect(page.getByRole('heading', { name: 'Discover trusted data' })).toBeVisible()
    await expect(page.locator('.login-page')).toHaveCount(0)
    await expect(
      page.getByRole('button', { name: 'Sign in / Register', exact: true }),
    ).toBeVisible()
    await capture(page, 'public-home', viewport)
    await page.locator('.account-entry').hover()
    await capture(page, 'public-header-hover', viewport)
    await page.locator('.account-entry').focus()
    await capture(page, 'public-header-focus', viewport)
    if (viewport.width <= 900) {
      await page.getByRole('button', { name: 'Toggle navigation' }).click()
      await expect(page.locator('#primary-navigation')).toBeVisible()
      await capture(page, 'public-mobile-navigation', viewport)
      await page.locator('.account-entry').click()
      await expect(page.locator('.login-page')).toBeVisible()
      if (viewport.width <= 760) {
        const brand = await page.locator('.login-brand').boundingBox()
        const action = await page.getByRole('button', { name: 'Continue browsing' }).boundingBox()
        expect(action.y).toBeGreaterThanOrEqual(brand.y + brand.height / 2 + 16)
        const text = await page.locator('.login-brand__name').boundingBox()
        expect(action.y).toBeGreaterThanOrEqual(text.y + text.height + 4)
      }
      await capture(page, 'login-from-public', viewport)
      await page.getByRole('button', { name: 'Continue browsing' }).click()
      await expect(page.locator('.account-entry')).toBeVisible()
    }
    // Exercise discovery through the actual home search control before checking collection navigation.
    await page.getByRole('combobox', { name: 'Search the marketplace' }).fill('customer')
    await page.getByRole('combobox', { name: 'Search the marketplace' }).press('Enter')
    await expect(page.getByRole('heading', { name: 'Search results' })).toBeVisible()
    await page.goto(`${publicBase}/#products`)
    await expect(
      page.locator(`a.data-product-detail-link[href="#products/${records.product}"]`),
    ).toBeVisible()
    await capture(page, 'public-products', viewport)
    await page.locator(`a.data-product-detail-link[href="#products/${records.product}"]`).click()
    await expect(page).toHaveURL(new RegExp(`#products/${records.product}$`))
    await page.goBack()
    await expect(
      page.locator(`a.data-product-detail-link[href="#products/${records.product}"]`),
    ).toBeVisible()
    await page.goForward()
    await expect(
      page.getByRole('heading', { name: 'Public customer data product', exact: true }),
    ).toBeVisible()
    await expect(page.getByRole('alert')).toHaveCount(0)
    await capture(page, 'public-data-product', viewport)
    await page.getByRole('button', { name: 'Actions' }).click()
    await page.getByRole('menuitemcheckbox', { name: 'Add to favorites' }).click()
    await expect(page.getByRole('dialog', { name: 'Sign in to contribute' })).toBeVisible()
    await capture(page, 'authentication-required', viewport)
    await page.getByRole('button', { name: 'Cancel', exact: true }).click()
    await page.goto(`${publicBase}/#glossary/${records.glossary}`)
    await expect(
      page.getByRole('heading', { name: 'Public knowledge glossary', exact: true }),
    ).toBeVisible()
    await expect(page.getByRole('link', { name: 'Customer profile', exact: true })).toBeVisible()
    await capture(page, 'public-glossary', viewport)
    await page.getByRole('button', { name: 'Import / Export' }).click()
    await page.getByRole('menuitem', { name: 'Export glossary to Excel' }).click()
    await expect(page.getByRole('dialog', { name: 'Sign in to contribute' })).toBeVisible()
    await page.getByRole('button', { name: 'Cancel', exact: true }).click()
    await page.getByRole('tab', { name: 'Relationships', exact: true }).click()
    await expect(
      page.getByRole('heading', { name: 'Relationship types', exact: true }),
    ).toBeVisible()
    await expect(page.getByRole('alert')).toHaveCount(0)
    await capture(page, 'public-glossary-types', viewport)
    await page.goto(`${publicBase}/#business-terms/${records.term}`)
    await expect(page.getByRole('heading', { name: 'Customer profile', exact: true })).toBeVisible()
    await capture(page, 'public-business-term', viewport)
    await page.goto(`${publicBase}/#search?q=customer`)
    await expect(page.getByRole('heading', { name: 'Search results' })).toBeVisible()
    await expect(page.locator('.search-results-page, .search-page')).not.toContainText(
      'HIDDEN_PRIVATE',
    )
    await capture(page, 'public-search', viewport)
    expect(errors).toEqual([])
  })

test('public sign-in return, authenticated account menu and logout', async ({ page }) => {
  await page.setViewportSize(sizes[0])
  await page.goto(`${publicBase}/#products/${records.product}`)
  await expect(page.getByRole('heading', { name: 'Public customer data product' })).toBeVisible()
  const anonymousHeader = await page.locator('.global-header').boundingBox()
  await page.getByRole('button', { name: 'Sign in / Register', exact: true }).click()
  await expect(page.locator('.login-page')).toBeVisible()
  await capture(page, 'login-from-public', sizes[0])
  await login(page)
  await expect(page).toHaveURL(new RegExp(`#products/${records.product}$`))
  const authenticatedHeader = await page.locator('.global-header').boundingBox()
  expect(Math.abs(anonymousHeader.height - authenticatedHeader.height)).toBeLessThanOrEqual(1)
  await capture(page, 'authenticated-header', sizes[0])
  await page.locator('.profile-menu summary').click()
  await capture(page, 'account-dropdown', sizes[0])
  await page.getByRole('button', { name: 'Log out', exact: true }).click()
  await expect(page.locator('.account-entry')).toBeVisible()
  await expect(page.locator('.login-page')).toHaveCount(0)
  await expect(page).toHaveURL(new RegExp(`#products/${records.product}$`))
})

test('private deep link login and logout', async ({ page }) => {
  await page.setViewportSize(sizes[0])
  await page.goto(`${privateBase}/#products/${records.product}`)
  await expect(page.locator('.login-page')).toBeVisible()
  await capture(page, 'private-login', sizes[0])
  await login(page)
  await expect(page.getByRole('heading', { name: 'Public customer data product' })).toBeVisible()
  await expect(page).toHaveURL(new RegExp(`#products/${records.product}$`))
  await page.locator('.profile-menu summary').click()
  await page.getByRole('button', { name: 'Log out', exact: true }).click()
  await expect(page.locator('.login-page')).toBeVisible()
})

test('real anonymous API security in both modes', async ({ request }) => {
  // These are actual FastAPI endpoints against MySQL; no API routing or response mocks are installed.
  for (const base of [publicBase, privateBase]) {
    for (const [method, path, data] of [
      [
        'post',
        '/api/domains',
        { name: 'Denied', description: '', functional_owner_id: records.user },
      ],
      [
        'put',
        `/api/domains/${records.domain}`,
        { name: 'Denied', description: '', functional_owner_id: records.user },
      ],
      ['delete', `/api/domains/${records.domain}`, undefined],
    ]) {
      const result = await request[method](base + path, { data })
      expect(result.status()).toBe(401)
    }
    expect((await request.get(base + '/api/admin/users')).status()).toBe(401)
    expect((await request.get(base + '/api/agent/conversations')).status()).toBe(401)
  }
  expect(
    (
      await request.get(`${publicBase}/api/public/data-products/${records.internal_product}`)
    ).status(),
  ).toBe(404)
  expect(
    (await request.get(`${publicBase}/api/public/glossaries/${records.private_glossary}`)).status(),
  ).toBe(404)
  const graph = await request.get(`${publicBase}/api/public/assets/${records.asset}/lineage`)
  expect(graph.ok()).toBe(true)
  expect((await graph.json()).nodes.some((node) => node.id === records.hidden_asset)).toBe(false)
  expect((await request.get(privateBase + '/api/public/data-products')).status()).toBe(401)
  expect((await request.get(privateBase + '/api/markdown/index.md')).status()).toBe(401)
})

// Additional approved families exercise the existing technical/governance/graph UI, not public substitutes.
test('public technical and governance discovery, graphs and dark theme', async ({ page }) => {
  test.setTimeout(180000)
  const errors = []
  const failures = []
  page.on('pageerror', (error) => errors.push(error.message))
  page.on('console', (message) => {
    if (message.type() === 'error') errors.push(message.text())
  })
  page.on('response', (response) => {
    if (response.url().includes('/api/') && response.status() >= 400)
      failures.push(`${response.status()} ${response.url()}`)
  })
  for (const viewport of sizes.slice(0, 3)) {
    await page.setViewportSize(viewport)
    for (const [name, route] of [
      ['public-domains', 'domains'],
      ['public-glossaries', 'glossary'],
      ['public-assets', 'assets'],
      ['public-data-asset', `assets/${records.asset}`],
      ['public-lineage', `assets/${records.asset}?tab=lineage`],
      ['public-cdes', 'critical-data-elements'],
      ['public-cde', `critical-data-elements/${records.cde}`],
      ['public-tags', 'tags'],
      ['public-tag', `tags/${records.tag}`],
      ['public-classifications', 'classifications'],
      ['public-classification', 'classifications/PUBLIC'],
      ['public-glossary-graph', `glossary/${records.glossary}/graph`],
      ['public-glossary-relationships', `glossary/${records.glossary}/relationships`],
      ['public-term-relationships', `business-terms/${records.term}/relationships`],
      ['public-use-cases', 'use-cases'],
      ['public-application-domains', 'application-domains'],
    ]) {
      await page.goto(`${publicBase}/#${route}`)
      await page.waitForLoadState('networkidle')
      await expect(page.locator('#main-content h1').first()).toBeVisible()
      await expect(page.locator('#main-content [aria-busy=true]')).toHaveCount(0)
      await expect(page.locator('#main-content [role=alert]')).toHaveCount(0)
      if (name === 'public-lineage') {
        // A completed Overview is not evidence that a lineage deep link selected its actual panel.
        await expect(page.getByRole('tab', { name: 'Lineage', exact: true })).toHaveAttribute(
          'aria-selected',
          'true',
        )
        // This fixture has only a restricted neighbor, so the approved graph is explicitly empty.
        await expect(
          page.getByRole('heading', { name: 'No technical lineage recorded', exact: true }),
        ).toBeVisible()
        await page.goBack()
        await expect(page.getByRole('tab', { name: 'Overview', exact: true })).toHaveAttribute(
          'aria-selected',
          'true',
        )
        await page.goForward()
        await expect(page.getByRole('tab', { name: 'Lineage', exact: true })).toHaveAttribute(
          'aria-selected',
          'true',
        )
        await page.reload()
        await expect(
          page.getByRole('heading', { name: 'No technical lineage recorded', exact: true }),
        ).toBeVisible()
      }
      if (name === 'public-data-asset') {
        // Ownership is public; editing still requires an authorised signed-in account.
        await expect(page.locator('.asset-detail-overview__sidebar')).not.toContainText(
          'Sign in for ownership details.',
        )
        await page.getByRole('tab', { name: 'Ownership', exact: true }).click()
        const ownership = page.getByRole('tabpanel', { name: 'Ownership', exact: true })
        await expect(ownership).not.toContainText('Sign in for ownership details.')
        await expect(ownership.locator('form')).toHaveCount(0)
        await page.getByRole('tab', { name: 'Overview', exact: true }).click()
      }
      await capture(page, name, viewport)
    }
  }
  await page.setViewportSize(sizes[0])
  await page.emulateMedia({ colorScheme: 'dark' })
  await page.goto(publicBase)
  await expect(page.locator('.account-entry')).toBeVisible()
  await capture(page, 'public-home-dark', sizes[0])
  await page.locator('.account-entry').hover()
  await capture(page, 'public-header-hover-dark', sizes[0])
  await page.goto(`${publicBase}/#products/${records.product}`)
  await page.getByRole('button', { name: 'Actions' }).click()
  await page.getByRole('menuitemcheckbox', { name: 'Add to favorites' }).click()
  await expect(page.getByRole('dialog', { name: 'Sign in to contribute' })).toBeVisible()
  await capture(page, 'authentication-required-dark', sizes[0])
  await page.keyboard.press('Escape')
  await expect(page.getByRole('dialog')).toHaveCount(0)
  expect(errors).toEqual([])
  expect(failures).toEqual([])
})

test('protected action sign-in returns without replaying the contribution', async ({ page }) => {
  // Authentication may resume navigation, but saving a favorite remains a separate deliberate action.
  await page.goto(`${publicBase}/#products/${records.product}`)
  await page.getByRole('button', { name: 'Actions' }).click()
  await page.getByRole('menuitemcheckbox', { name: 'Add to favorites' }).click()
  const prompt = page.getByRole('dialog', { name: 'Sign in to contribute' })
  await expect(prompt).toBeVisible()
  await prompt.getByRole('button', { name: 'Sign in / Register', exact: true }).click()
  await login(page)
  await expect(page).toHaveURL(new RegExp(`#products/${records.product}$`))
  await page.getByRole('button', { name: 'Actions' }).click()
  await expect(page.getByRole('menuitemcheckbox', { name: 'Add to favorites' })).toHaveAttribute(
    'aria-checked',
    'false',
  )
})

for (const viewport of [...sizes.slice(0, 3), sizes[3]]) {
  test(`real Product overview remains populated across sign-in, filters and refresh ${viewport.width}`, async ({
    page,
  }) => {
    // Both identities must see real catalogue rows; a rendered heading alone does not certify success.
    const errors = []
    const failures = []
    page.on('pageerror', (error) => errors.push(error.message))
    page.on('console', (message) => {
      if (message.type() === 'error') errors.push(message.text())
    })
    page.on('response', (response) => {
      if (response.url().includes('/api/') && response.status() >= 400)
        failures.push(`${response.status()} ${response.url()}`)
    })
    await page.setViewportSize(viewport)
    await page.goto(`${publicBase}/#products`)
    const productLink = page.locator(
      `a.data-product-detail-link[href="#products/${records.product}"]`,
    )
    await expect(productLink).toBeVisible()
    await expect(page.getByRole('alert')).toHaveCount(0)
    await page.getByRole('button', { name: 'Sign in / Register', exact: true }).click()
    const responsePromise = page.waitForResponse(
      (response) => new URL(response.url()).pathname === '/api/data-products/discovery',
    )
    await login(page)
    const response = await responsePromise
    expect(response.ok()).toBe(true)
    const result = await response.json()
    expect(result.items.some((item) => item.id === records.product)).toBe(true)
    await expect(page.locator('.data-products-table tbody tr')).toHaveCount(result.items.length)
    await expect(page.getByRole('alert')).toHaveCount(0)
    await capture(page, 'authenticated-products-overview', viewport)
    await page.locator('#data-products-search').fill('HIDDEN_INTERNAL_PRODUCT')
    await expect(page.locator('.data-products-table tbody tr')).toHaveCount(1)
    await expect(page.locator(`a[href="#products/${records.internal_product}"]`)).toBeVisible()
    await page.getByRole('button', { name: 'Clear all', exact: true }).click()
    await expect(productLink).toBeVisible()
    await page.locator('#data-products-status-trigger').click()
    await page.getByRole('checkbox', { name: /^Design/ }).check()
    await page.getByRole('button', { name: 'Apply', exact: true }).click()
    await expect(page.locator('.data-products-table tbody tr')).toHaveCount(1)
    await expect(page.locator(`a[href="#products/${records.draft_product}"]`)).toBeVisible()
    await page.getByRole('button', { name: 'Clear all', exact: true }).click()
    await expect(productLink).toBeVisible()
    await page.locator('#data-products-sort').click()
    await page.getByRole('option', { name: 'Name (Z-A)', exact: true }).click()
    await expect(page.locator('.data-product-detail-link').first()).toHaveAttribute(
      'href',
      `#products/${records.product}`,
    )
    await page.reload()
    await expect(productLink).toBeVisible()
    await expect(page.getByRole('alert')).toHaveCount(0)
    await productLink.click()
    await expect(
      page.getByRole('heading', { name: 'Public customer data product', exact: true }),
    ).toBeVisible()
    await page
      .getByRole('navigation', { name: 'Breadcrumb', exact: true })
      .getByRole('link', { name: 'Data products', exact: true })
      .click()
    await expect(productLink).toBeVisible()
    await expect(page.getByRole('alert')).toHaveCount(0)
    expect(failures).toEqual([])
    expect(errors).toEqual([])
  })
}

for (const theme of ['light', 'dark']) {
  test(`isolated Product API failure retries real results with readable controls: ${theme}`, async ({
    page,
  }) => {
    // Only the first catalogue request is deliberately failed; Retry must recover through the real API.
    const failures = []
    const runtimeErrors = []
    let injected = false
    page.on('pageerror', (error) => runtimeErrors.push(error.message))
    page.on('response', (response) => {
      if (response.url().includes('/api/') && response.status() >= 400)
        failures.push({ path: new URL(response.url()).pathname, status: response.status() })
    })
    await page.setViewportSize(sizes[0])
    await page.emulateMedia({ colorScheme: theme })
    await page.route('**/api/public/data-products/discovery?*', async (route) => {
      if (!injected) {
        injected = true
        return route.fulfill({
          status: 503,
          json: { detail: 'Explicit isolated recovery scenario' },
        })
      }
      return route.continue()
    })
    await page.goto(`${publicBase}/#products`)
    await expect(page.getByRole('alert')).toHaveText(
      'Data products could not be loaded. Please try again.',
    )
    const retry = page.getByRole('button', { name: 'Retry', exact: true })
    for (const state of ['default', 'hover', 'focus']) {
      if (state === 'hover') await retry.hover()
      if (state === 'focus') await retry.focus()
      const styles = (await buttonContrasts(page)).find((button) => button.label === 'Retry')
      expect(styles, `${theme}/${state}: Retry must be measurable`).toBeDefined()
      expect(styles.ratio, `${theme}/${state}: ${JSON.stringify(styles)}`).toBeGreaterThanOrEqual(
        4.5,
      )
    }
    await capture(page, `intentional-api-503-${theme}`, sizes[0])
    await retry.click()
    await expect(
      page.locator(`a.data-product-detail-link[href="#products/${records.product}"]`),
    ).toBeVisible()
    await expect(page.getByRole('alert')).toHaveCount(0)
    await capture(page, `products-recovered-${theme}`, sizes[0])
    expect(runtimeErrors).toEqual([])
    expect(failures).toEqual([{ path: '/api/public/data-products/discovery', status: 503 }])
  })
}
