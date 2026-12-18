import { test, expect, monitorPage } from '../fixtures/uxBrowser.mjs'
import { uxCatalogue } from '../fixtures/ux-regression.mjs'
import { sourceOverview } from '../fixtures/sourceOverview.mjs'
const themePresets = ['orange', 'blue', 'teal', 'purple', 'slate']

// Retain only fixture evidence under Playwright's isolated output directory.
async function inspect(page, info, label) {
  await expect
    .poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
    .toBe(true)
  await page.screenshot({ path: info.outputPath(label + '.png') })
}

for (const [width, height, theme, same] of [
  [1440, 900, 'light', true],
  [390, 844, 'dark', false],
]) {
  test(
    'configuration recovery protects the active designation ' + theme,
    async ({ page, allowHttpError }, info) => {
      // A native editor must stay inaccessible until the session check establishes ownership.
      const { unexpected } = await uxCatalogue(page)
      await page.setViewportSize({ width, height })
      await page.emulateMedia({ colorScheme: theme })
      await page.goto('/#critical-data-elements')
      const designate = page.getByRole('button', { name: /Designate CDE/ })
      await designate.click()
      const field = page.locator('#cde-justification')
      await field.fill('Temporary review rationale')
      allowHttpError(503, '/api/config/public')
      await page.route('**/api/config/public', (r) => r.fulfill({ status: 503, json: {} }), {
        times: 1,
      })
      await page.evaluate(() => window.dispatchEvent(new Event('focus')))
      const retry = page.getByRole('button', { name: 'Retry session check' })
      await expect(retry).toBeFocused()
      await page.keyboard.press('Escape')
      await expect(retry).toBeVisible()
      await inspect(page, info, 'locked')
      if (!same)
        await page.route('**/api/auth/session', (r) =>
          r.fulfill({
            json: {
              id: 9876,
              username: 'replacement',
              role: 'admin',
              is_disabled: false,
              roles_and_responsibilities: [],
            },
          }),
        )
      await page.keyboard.press('Enter')
      await expect(page.locator('.session-unavailable')).toHaveCount(0)
      if (!same) {
        await expect(field).toHaveCount(0)
        await designate.click()
      } else await expect(field).toBeFocused()
      await expect(field).toHaveValue(same ? 'Temporary review rationale' : '')
      await inspect(page, info, 'recovered')
      expect(unexpected).toEqual([])
    },
  )
}

test('confirmed logout clears the private catalogue when storage is denied', async ({ page }) => {
  // Only the recorded logout succeeds. No request goes to an actual identity service.
  const { unexpected } = await uxCatalogue(page)
  await page.route('**/api/auth/logout', (r) => r.fulfill({ status: 204 }))
  await page.route('**/api/auth/providers', (r) =>
    r.fulfill({ json: { local: true, microsoft: false, google: false } }),
  )
  await page.goto('/#products')
  await page.locator('.profile-menu summary').click()
  await page.evaluate(() =>
    Object.defineProperty(window, 'sessionStorage', {
      get() {
        throw new DOMException('Denied', 'SecurityError')
      },
    }),
  )
  await page.getByRole('button', { name: 'Log out', exact: true }).click()
  await expect(page.locator('#username')).toBeVisible()
  await expect(page.locator('.profile-menu')).toHaveCount(0)
  expect(unexpected).toEqual([])
})

test('Domain facts display measured zero separately from missing dates', async ({ page }, info) => {
  // These optional reads use exact Domain identity, independently of editable form fields.
  const { unexpected } = await uxCatalogue(page)
  const domain = {
    id: 42,
    name: 'Inventory',
    description: 'Fixture',
    functional_owner_id: 1,
    icon: null,
  }
  const owner = { id: 1, firstname: 'Test', lastname: 'Owner', username: 'owner' }
  await page.route('**/api/**', (route) => {
    const path = new URL(route.request().url()).pathname
    const values = {
      '/api/admin/domains': [domain],
      '/api/domains': [domain],
      '/api/users/identities': [owner],
      '/api/admin/domain-statistics/42': { data_products: 0, business_terms: 4, use_cases: 2 },
      '/api/domains/42/stewards': { assignments: [] },
    }
    return path in values ? route.fulfill({ json: values[path] }) : route.fallback()
  })
  await page.goto('/#admin/domains')
  await page.getByRole('button', { name: 'Edit Inventory' }).click()
  for (const [width, height, theme] of [
    [1440, 900, 'light'],
    [768, 1024, 'dark'],
    [390, 844, 'light'],
  ]) {
    await page.setViewportSize({ width, height })
    await page.emulateMedia({ colorScheme: theme })
    await expect(page.locator('.domain-information-list strong')).toHaveText([
      '0',
      '4',
      '2',
      '0',
      'Unavailable',
      'Unavailable',
    ])
    await page.locator('.domain-information-card').scrollIntoViewIfNeeded()
    await inspect(page, info, 'domain-' + width)
  }
  expect(unexpected).toEqual([])
})

test('current source name and badge meet text contrast in every palette', async ({
  page,
}, info) => {
  // Check the actual inherited foreground against the selected row, including narrow layouts.
  const { unexpected } = await sourceOverview(page)
  await page.goto('/#admin/technical-metadata/source-systems/1')
  const current = page.locator('.asset-hierarchy [aria-current="page"]')
  await expect(current).toContainText('Current')
  if (process.env.AXE_CORE_PATH) await page.addScriptTag({ path: process.env.AXE_CORE_PATH })
  for (const [width, height, theme] of [
    [1440, 900, 'light'],
    [768, 1024, 'light'],
    [390, 844, 'dark'],
    [1920, 1080, 'dark'],
  ]) {
    await page.setViewportSize({ width, height })
    await page.emulateMedia({ colorScheme: theme })
    await expect(page.locator('html')).toHaveAttribute('data-theme', theme)
    for (const preset of themePresets) {
      await page.evaluate((value) => {
        document.documentElement.dataset.brand = value
      }, preset)
      await current.scrollIntoViewIfNeeded()
      const ratios = await current.evaluate((row) => {
        // WCAG relative luminance for the opaque sRGB hierarchy roles.
        const luminance = (color) => {
          const [red, green, blue] = color
            .match(/[\d.]+/g)
            .map((value) => Number(value) / 255)
            .map((v) => (v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4))
          return red * 0.2126 + green * 0.7152 + blue * 0.0722
        }
        const background = luminance(getComputedStyle(row).backgroundColor)
        return [...row.querySelectorAll('.asset-hierarchy__name,.asset-hierarchy__badge')].map(
          (node) => {
            const fg = luminance(getComputedStyle(node).color)
            return (Math.max(fg, background) + 0.05) / (Math.min(fg, background) + 0.05)
          },
        )
      })
      expect(ratios).toHaveLength(2)
      expect(Math.min(...ratios)).toBeGreaterThanOrEqual(4.5)
      if (preset === 'blue') {
        await inspect(page, info, 'source-' + width)
        if (process.env.AXE_CORE_PATH) {
          const violations = await current.evaluate(
            async (row) => (await window.axe.run(row, { runOnly: ['color-contrast'] })).violations,
          )
          expect(violations).toEqual([])
        }
      }
    }
  }
  expect(unexpected).toEqual([])
})

for (const attempt of ['back', 'forward', 'hash', 'pending', 'double back', 'back then forward']) {
  test('recovery owns navigation during ' + attempt, async ({ page, allowHttpError }, info) => {
    // Use real adjacent history entries, including navigation outside the shell dispatcher.
    const { unexpected } = await uxCatalogue(page)
    const forward = attempt === 'forward'
    const replacement = attempt === 'pending'
    const repeated = attempt === 'double back' || attempt === 'back then forward'
    await page.setViewportSize(
      forward ? { width: 768, height: 1024 } : { width: 1440, height: 900 },
    )
    await page.emulateMedia({ colorScheme: forward ? 'dark' : 'light' })
    await page.goto('/#products')
    await expect(page.locator('tbody tr').first()).toBeVisible()
    if (repeated) {
      // The product detail must remain immediately behind the draft after recovery.
      await page.evaluate(() => (location.hash = 'products/1'))
      await expect(page.getByRole('button', { name: 'Actions' })).toBeVisible()
    }
    await page.evaluate(() => (location.hash = 'critical-data-elements'))
    const designate = page.getByRole('button', { name: /Designate CDE/ })
    await expect(designate).toBeVisible()
    if (forward) {
      await page.evaluate(() => (location.hash = 'products'))
      await expect(page.locator('tbody tr').first()).toBeVisible()
      await page.goBack()
    }
    await designate.click()
    const field = page.locator('#cde-justification')
    const discard = page.getByRole('button', { name: 'Discard changes' })
    await field.fill('Protected review')
    if (replacement || repeated) {
      await page.goBack()
      await expect(discard).toBeVisible()
    }
    if (repeated) {
      // The first discard decision is still pending when the browser moves again.
      if (attempt === 'double back') await page.goBack()
      else await page.goForward()
      await expect(page).toHaveURL(
        attempt === 'double back' ? /#products$/ : /#critical-data-elements$/,
      )
    }
    if (replacement) {
      // A pending Back decision must be cancelled before the replacement account mounts.
      await page.route('**/api/auth/session', (r) =>
        r.fulfill({
          json: {
            id: 9876,
            username: 'replacement',
            role: 'admin',
            is_disabled: false,
            roles_and_responsibilities: [],
          },
        }),
      )
    }
    allowHttpError(503, '/api/config/public')
    await page.route('**/api/config/public', (r) => r.fulfill({ status: 503, json: {} }), {
      times: 1,
    })
    await page.evaluate(() => window.dispatchEvent(new Event('focus')))
    const retry = page.getByRole('button', { name: 'Retry session check' })
    await expect(retry).toBeFocused()
    if (attempt === 'back') await page.goBack()
    if (forward) await page.goForward()
    if (attempt === 'hash') await page.evaluate(() => (location.hash = 'products'))
    await expect(page).toHaveURL(/#critical-data-elements$/)
    await expect(page.locator('.unsaved-changes-dialog')).toHaveCount(0)
    await expect(retry).toBeFocused()
    await expect(field).toHaveValue('Protected review')
    await inspect(page, info, 'navigation-lock')
    await retry.click()
    await expect(page.locator('.session-unavailable')).toHaveCount(0)
    if (replacement) {
      await expect(field).toHaveCount(0)
      await designate.click()
      await expect(field).toHaveValue('')
    } else {
      await expect(field).toHaveValue('Protected review')
      // The lock must release without dropping the dirty flag or losing the adjacent entry.
      if (forward) await page.goForward()
      else await page.goBack()
      await expect(discard).toBeVisible()
      if (repeated) await expect(page).toHaveURL(/#products\/1$/)
      await page.getByRole('button', { name: 'Continue editing' }).click()
      await expect(page).toHaveURL(/#critical-data-elements$/)
      await expect(field).toHaveValue('Protected review')
    }
    expect(unexpected).toEqual([])
  })
}

for (const blocked of [false, true]) {
  test(
    'failed SSO keeps the start page after sign-in elsewhere with callback storage ' +
      (blocked ? 'blocked' : 'available'),
    async ({ page }, info) => {
      const { unexpected } = await uxCatalogue(page)
      if (blocked) {
        // The failed callback cannot clear the original link. The next document can read it again.
        await page.addInitScript(() => {
          if (location.search === '?auth_error=sso')
            Object.defineProperty(window, 'sessionStorage', {
              get() {
                throw new DOMException('Denied', 'SecurityError')
              },
            })
        })
      }
      // Follow the same failure redirect as the provider callback without contacting an identity provider.
      const signedOut = (route) => route.fulfill({ body: 'null', contentType: 'application/json' })
      await page.route('**/api/auth/session', signedOut)
      await page.route('**/api/auth/providers', (route) =>
        route.fulfill({ json: { local: true, google: false, microsoft: true } }),
      )
      await page.route('**/api/auth/oidc/login', (route) =>
        route.fulfill({ status: 303, headers: { location: '/?auth_error=sso' } }),
      )
      await page.goto('/#critical-data-elements')
      await page.getByRole('button', { name: 'Sign in with Microsoft' }).click()
      await expect(
        page.getByText('Single sign-on could not be completed', { exact: false }),
      ).toBeVisible()
      await expect(page).toHaveURL(/\/$/)
      await inspect(page, info, 'failed-sso')

      // Another tab establishes the session. A normal reload must use the personal Data Domain.
      await page.unroute('**/api/auth/session', signedOut)
      await page.route('**/api/auth/session', (route) =>
        route.fulfill({
          json: {
            id: 9876,
            username: 'review',
            role: 'admin',
            is_disabled: false,
            roles_and_responsibilities: [],
            start_domain_id: 11,
          },
        }),
      )
      await page.reload()
      await expect(page).toHaveURL(/#domains\/11$/)
      await expect(page.getByRole('heading', { name: 'Customer', exact: true })).toBeVisible()
      expect(
        await page.evaluate(() => sessionStorage.getItem('marketplace.auth.returnTo')),
      ).toBeNull()
      expect(unexpected).toEqual([])
    },
  )
}

test('successful SSO restores the requested page once and removes the callback marker', async ({
  page,
}) => {
  // Only the first session check is signed out. The provider returns a verified session.
  const { unexpected } = await uxCatalogue(page)
  await page.route(
    '**/api/auth/session',
    (route) => route.fulfill({ body: 'null', contentType: 'application/json' }),
    { times: 1 },
  )
  await page.route('**/api/auth/providers', (route) =>
    route.fulfill({ json: { local: true, google: false, microsoft: true } }),
  )
  await page.route('**/api/auth/oidc/login', (route) =>
    route.fulfill({ status: 303, headers: { location: '/?auth_success=sso' } }),
  )
  await page.goto('/#critical-data-elements')
  await page.getByRole('button', { name: 'Sign in with Microsoft' }).click()
  await expect(page.getByRole('button', { name: /Designate CDE/ })).toBeVisible()
  await expect(page).toHaveURL(/\/#critical-data-elements$/)
  expect(await page.evaluate(() => sessionStorage.getItem('marketplace.auth.returnTo'))).toBeNull()
  expect(unexpected).toEqual([])
})

// Use the same local account for interrupted sign-in and destination recovery.
async function mockLocalSignIn(page) {
  await page.route('**/api/auth/providers', (r) =>
    r.fulfill({ json: { local: true, google: false, microsoft: false } }),
  )
  await page.route('**/api/auth/login', (r) =>
    r.fulfill({
      json: {
        id: 9876,
        username: 'review',
        role: 'admin',
        is_disabled: false,
        roles_and_responsibilities: [],
      },
    }),
  )
}

for (const rejected of [false, true]) {
  test(
    'explicit link wins over stale storage after ' +
      (rejected ? 'a rejected cookie' : 'sign-in elsewhere'),
    async ({ page, allowHttpError }) => {
      const { unexpected } = await uxCatalogue(page)
      await mockLocalSignIn(page)
      // Simulate an existing tab with an earlier private destination.
      await page.route(
        '**/api/auth/session',
        (r) => r.fulfill({ body: 'null', contentType: 'application/json' }),
        { times: 1 },
      )
      await page.goto('/#products')
      await expect(page.locator('#username')).toBeVisible()
      await page.evaluate(() => sessionStorage.setItem('marketplace.auth.returnTo', 'products'))
      await page.goto('about:blank')
      if (rejected) {
        // A readable stale entry must not control local login when writes are denied.
        await page.addInitScript(() => {
          Storage.prototype.setItem = () => {
            throw new DOMException('Denied', 'SecurityError')
          }
        })
        allowHttpError(401, '/api/auth/session')
        await page.route('**/api/auth/session', (r) =>
          r.fulfill({ status: 401, json: { detail: 'Expired' } }),
        )
      }
      await page.goto('/#critical-data-elements')
      if (rejected) {
        await page.locator('#username').fill('review')
        await page.locator('#password').fill('Mock-Password1!')
        await page.locator('.login-submit').first().click()
      }
      await expect(page.locator('.home-layout')).toBeVisible()
      await expect(page).toHaveURL(/#critical-data-elements$/)
      await expect(page.getByRole('button', { name: /Designate CDE/ })).toBeVisible()
      expect(unexpected).toEqual([])
    },
  )
}

for (const registration of [false, true]) {
  test(
    'private form recovery for ' + (registration ? 'registration' : 'login'),
    async ({ page, allowHttpError }, info) => {
      // The local provider owns passwords. Only contact and identity fields survive interruption.
      const { unexpected } = await uxCatalogue(page)
      await page.addInitScript(() =>
        Object.defineProperty(window, 'sessionStorage', {
          get() {
            throw new DOMException('Denied', 'SecurityError')
          },
        }),
      )
      await page.route('**/api/auth/session', (r) =>
        r.fulfill({ body: 'null', contentType: 'application/json' }),
      )
      await mockLocalSignIn(page)
      await page.setViewportSize(
        registration ? { width: 390, height: 844 } : { width: 1440, height: 900 },
      )
      await page.emulateMedia({ colorScheme: registration ? 'dark' : 'light' })
      await page.goto('/#products')
      if (registration) await page.getByRole('button', { name: 'Register', exact: true }).click()
      const fields = registration
        ? {
            firstname: 'Sample',
            lastname: 'Review',
            email: 'review@example.test',
            username: 'review',
          }
        : { username: 'review' }
      for (const [id, value] of Object.entries(fields)) await page.locator('#' + id).fill(value)
      await page.locator('#password').fill('Mock-Password1!')
      if (registration) await page.locator('#password-confirmation').fill('Mock-Password1!')
      allowHttpError(503, '/api/config/public')
      await page.route('**/api/config/public', (r) => r.fulfill({ status: 503, json: {} }), {
        times: 1,
      })
      await page.evaluate(() => window.dispatchEvent(new Event('focus')))
      await page.getByRole('button', { name: 'Retry session check' }).click()
      await expect(page.locator('.session-unavailable')).toHaveCount(0)
      for (const [id, value] of Object.entries(fields))
        await expect(page.locator('#' + id)).toHaveValue(value)
      await expect(page.locator('#password')).toHaveValue('')
      if (registration) await expect(page.locator('#password-confirmation')).toHaveValue('')
      await inspect(page, info, 'form-recovered')
      if (!registration) {
        // The latest address wins even when there is no storage and no further refresh.
        await page.evaluate(() => (location.hash = 'critical-data-elements'))
        await page.locator('#password').fill('Mock-Password1!')
        await page.locator('.login-submit').first().click()
        await expect(page.getByRole('button', { name: /Designate CDE/ })).toBeVisible()
        await expect(page).toHaveURL(/#critical-data-elements$/)
      }
      expect(unexpected).toEqual([])
    },
  )
}

test('browser monitoring captures console errors and uncaught exceptions', async ({ context }) => {
  // Probe a disposable second page so the real gate still requires a clean primary page.
  const probe = await context.newPage()
  const monitor = monitorPage(probe)
  monitor.allowHttpError(503, '/api/config/public')
  await probe.evaluate(() => {
    console.error('Unexpected client error')
    setTimeout(() => {
      throw new Error('Uncaught client error')
    }, 0)
  })
  await expect
    .poll(() => monitor.errors)
    .toEqual(['Unexpected client error', 'Uncaught client error'])
  await probe.close()
})

test('two search entries survive rejected Back and Forward at a dirty designation', async ({
  page,
}) => {
  // Search submissions and native hash links share the shell's position sequence.
  const { unexpected } = await uxCatalogue(page)
  await page.goto('/#search?q=customer')
  const search = page.locator('input[aria-label="Search the Marketplace"]')
  await expect(search).toHaveValue('customer')
  const position = () => page.evaluate(() => history.state.marketplacePosition)
  const start = await position()
  for (const [i, q] of ['alpha', 'beta'].entries()) {
    await search.fill(q)
    await search.press('Enter')
    await expect(page).toHaveURL(new RegExp('q=' + q))
    expect(await position()).toBe(start + i + 1)
  }

  await page.goBack()
  await expect(search).toHaveValue('alpha')
  await page.goForward()
  await expect(search).toHaveValue('beta')
  await page.evaluate(() => (location.hash = 'critical-data-elements'))
  const designate = page.getByRole('button', { name: /Designate CDE/ })
  await expect(designate).toBeVisible()
  await page.evaluate(() => (location.hash = 'products'))
  await expect(page.locator('tbody tr').first()).toBeVisible()
  await page.goBack()
  await designate.click()
  const field = page.locator('#cde-justification')
  await field.fill('Protected')
  const length = await page.evaluate(() => history.length)
  for (const delta of [-1, 1]) {
    await page.evaluate((d) => history.go(d), delta)
    await page.getByRole('button', { name: 'Continue editing' }).click()
    await expect(page).toHaveURL(/#critical-data-elements$/)
    await expect(field).toHaveValue('Protected')
    await expect(field).toBeFocused()
    expect(await page.evaluate(() => history.length)).toBe(length)
  }
  await page.goBack()
  await page.getByRole('button', { name: 'Discard changes' }).click()
  await expect(search).toHaveValue('beta')
  expect(await position()).toBe(start + 2)
  expect(unexpected).toEqual([])
})

test('logout from filtered products does not seed the next account or its bare returns', async ({
  page,
}) => {
  // Sign out directly on the results URL so the first visitor's search is still present.
  const { unexpected } = await uxCatalogue(page)
  await mockLocalSignIn(page)
  await page.route('**/api/auth/logout', (route) => route.fulfill({ status: 204 }))
  await page.goto('/#products')
  const search = page.locator('#data-products-search')
  await search.fill('customer')
  await expect(page).toHaveURL(/q=customer/)
  await page.locator('.profile-menu summary').click()
  await page.getByRole('button', { name: 'Log out', exact: true }).click()
  await page.locator('#username').fill('review')
  await page.locator('#password').fill('Mock-Password1!')
  await page.locator('.login-submit').first().click()
  await expect(search).toHaveValue('')
  await page.evaluate(() => (location.hash = 'products/create'))
  await page.getByRole('button', { name: 'Cancel', exact: true }).click()
  await expect(page).toHaveURL(/#products$/)
  await expect(search).toHaveValue('')
  expect(unexpected).toEqual([])
})

test('Back across identical searches still restores a cancelled draft traversal', async ({
  page,
}) => {
  // Identical searches are distinct entries even though Back leaves the hash unchanged.
  const { unexpected } = await uxCatalogue(page)
  await page.goto('/#search?q=customer')
  const search = page.locator('input[aria-label="Search the Marketplace"]')
  await expect(search).toHaveValue('customer')
  const position = () => page.evaluate(() => history.state.marketplacePosition)
  const start = await position()
  await search.press('Enter')
  await expect.poll(position).toBe(start + 1)
  await page.goBack()
  await expect.poll(position).toBe(start)
  await page.locator('.more-trigger').click()
  await page.locator('.more-panel a[href="#critical-data-elements"]').click()
  await page.getByRole('button', { name: /Designate CDE/ }).click()
  expect(await position()).toBe(start + 1)
  const field = page.locator('#cde-justification')
  await field.fill('Review scope')
  await page.goBack()
  await page.getByRole('button', { name: 'Continue editing' }).click()
  await expect(page).toHaveURL(/#critical-data-elements$/)
  await expect(field).toHaveValue('Review scope')
  await expect(field).toBeFocused()
  expect(unexpected).toEqual([])
})

test('Back from a nested tag editor releases the page scroll lock', async ({ page }, info) => {
  // Depart through browser history while both the list and its clean editor are open.
  const { unexpected } = await uxCatalogue(page)
  await page.route('**/api/admin/domains**', (r) => r.fulfill({ json: [] }))
  await page.route('**/api/tags?**', (r) => r.fulfill({ json: { total: 0, items: [] } }))
  await page.setViewportSize({ width: 1280, height: 720 })
  await page.goto('/#discover')
  const home = page.getByRole('heading', { name: 'Discover trusted data' })
  await expect(home).toBeVisible()
  await page.evaluate(() => (location.hash = 'admin/domains'))
  await page.getByRole('button', { name: 'Manage tags' }).click()
  await page.getByRole('button', { name: 'Create tag' }).click()
  await expect(page.getByRole('dialog', { name: 'Create tag' })).toBeVisible()
  await expect(page.locator('dialog[open]')).toHaveCount(2)
  await expect(page.locator('body')).toHaveCSS('overflow', 'hidden')
  await inspect(page, info, 'nested-tags')
  await page.goBack()
  await expect(home).toBeVisible()
  await expect(page.locator('dialog[open]')).toHaveCount(0)
  await expect(page.locator('body')).not.toHaveCSS('overflow', 'hidden')
  await page.mouse.move(20, 400)
  await page.mouse.wheel(0, 320)
  await expect.poll(() => page.evaluate(() => scrollY)).toBeGreaterThan(0)
  expect(unexpected).toEqual([])
})

// Hold only the post-logout check. Forward must load the product through the regular public API.
async function beginPublicLogout(page, fallback) {
  if (fallback)
    await page.addInitScript(() =>
      Object.defineProperty(window, 'navigation', { value: undefined }),
    )
  const { unexpected } = await uxCatalogue(page)
  await mockLocalSignIn(page)
  await page.route('**/api/config/public', (r) =>
    r.fulfill({
      json: { access_mode: 'public', authentication_enabled: true, registration_enabled: true },
    }),
  )
  let logouts = 0
  await page.route('**/api/auth/logout', (r) => {
    logouts++
    return r.fulfill({ status: 204 })
  })
  await page.route('**/api/public/**', (r) =>
    r.fallback({ url: r.request().url().replace('/api/public/', '/api/') }),
  )
  const path = '/api/public/data-products/1'
  const probe = Promise.withResolvers()
  await page.route('**' + path, (route) => probe.resolve(route), { times: 1 })
  await page.goto('/#search?q=customer&content_types=data_product')
  const position = () => page.evaluate(() => history.state.marketplacePosition)
  const product = page.locator('a[href="#products/1"]').first()
  await expect(product).toBeVisible()
  const start = await position()
  await product.click()
  await expect(page.getByRole('button', { name: 'Actions' })).toBeVisible()
  expect(await position()).toBe(start + 1)
  await page.locator('.profile-menu summary').click()
  await page.getByRole('button', { name: 'Log out', exact: true }).click()
  return { unexpected, position, start, probe: await probe.promise, logouts: () => logouts }
}

for (const fallback of [false, true]) {
  test(
    'public logout retains history with ' + (fallback ? 'stored positions' : 'native positions'),
    async ({ page, allowHttpError }) => {
      const { unexpected, position, start, probe } = await beginPublicLogout(page, fallback)
      if (fallback) {
        allowHttpError(404, '/api/public/data-products/1')
        await probe.fulfill({ status: 404 })
      } else await page.clock.fastForward(5100)
      await expect(page).toHaveURL(/#discover$/)
      await page.getByRole('button', { name: 'Sign in / Register' }).click()
      await page.locator('#username').fill('review')
      await page.locator('#password').fill('Mock-Password1!')
      await page.locator('.login-submit').first().click()
      await expect(page.locator('.profile-menu')).toBeVisible()
      expect(await position()).toBe(start + 1)
      // The replacement user can traverse both entries without inheriting the prior user's query.
      await page.goBack()
      await expect(page).toHaveURL(/#search$/)
      expect(await position()).toBe(start)
      await page.goForward()
      await expect(page).toHaveURL(/#discover$/)
      expect(await position()).toBe(start + 1)
      expect(unexpected).toEqual([])
    },
  )

  for (const outcome of ['200', '404', 'timeout']) {
    test(`Back during public logout preserves Search after ${outcome} with ${fallback ? 'stored' : 'native'} positions`, async ({
      page,
      allowHttpError,
    }) => {
      const { unexpected, position, start, probe, logouts } = await beginPublicLogout(
        page,
        fallback,
      )
      // Back happens while the signed-out shell is waiting for the old product.
      await page.goBack()
      await expect(page).toHaveURL(/#search\?/)
      if (outcome === '200') await probe.fulfill({ status: 200, json: {} })
      else if (outcome === '404') {
        allowHttpError(404, '/api/public/data-products/1')
        await probe.fulfill({ status: 404 })
      } else await page.clock.fastForward(5100)
      await expect(page.getByRole('button', { name: 'Sign in / Register' })).toBeVisible()
      await expect(page).toHaveURL(/#search$/)
      expect(await position()).toBe(start)
      await page.goForward()
      await expect(page).toHaveURL(/#products\/1$/)
      expect(await position()).toBe(start + 1)
      await expect(
        page.getByRole('heading', { name: 'Customer Profile Data Product' }).first(),
      ).toBeVisible()
      expect(logouts()).toBe(1)
      expect(unexpected).toEqual([])
    })
  }
}
