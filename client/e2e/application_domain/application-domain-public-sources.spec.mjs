import { mkdir } from 'node:fs/promises'
import { test, expect } from '../fixtures/browser.mjs'

async function publicCatalogue(page) {
  // Anonymous discovery uses real public-route selection and domain-scoped source pagination.
  const sources = Array.from({ length: 23 }, (_, index) => ({
    id: index + 1,
    name: `Source ${String(index + 1).padStart(2, '0')}`,
    source_type: 'mysql',
    is_active: index !== 0,
  }))
  const domain = {
    id: 10,
    name: 'Insurance',
    description: 'Insurance applications',
    application_domain_owner_id: 1,
    parent_application_domain_id: null,
    source_system_count: 23,
  }
  const owner = { id: 1, display_name: 'Alice Owner', email: 'alice@example.test' }
  const state = { fail: false, empty: false, slow: false }
  await page.route('**/api/**', async (route) => {
    const url = new URL(route.request().url())
    const path = url.pathname
    if (path === '/api/config/public')
      return route.fulfill({
        json: { access_mode: 'public', authentication_enabled: true, registration_enabled: true },
      })
    if (path === '/api/auth/session') return route.fulfill({ json: null })
    if (path === '/api/public/application-domains') return route.fulfill({ json: [domain] })
    if (path === '/api/public/application-domains/10') return route.fulfill({ json: domain })
    if (path === '/api/public/source-systems')
      return route.fulfill({ json: { items: [], total: 0 } })
    if (path === '/api/public/application-domain-explorer/sources')
      return route.fulfill({
        json: {
          items: sources.map((source) => ({ ...source, application_domain_id: 10 })),
          total: sources.length,
        },
      })
    if (path.endsWith('/users/identities'))
      return route.fulfill({
        json: [{ ...owner, username: 'alice', firstname: 'Alice', lastname: 'Owner' }],
      })
    if (path === '/api/public/application-domains/10/custodians')
      return route.fulfill({
        json: {
          application_domain_owner: owner,
          assignments: [
            {
              id: 20,
              role: 'data_custodian',
              created_at: '2026-10-22T12:00:00Z',
              user: { id: 2, display_name: 'Bob Custodian', email: 'bob@example.test' },
            },
          ],
          permissions: { can_manage_custodians: false },
        },
      })
    if (path === '/api/public/application-domains/10/source-systems') {
      if (state.slow) await new Promise((resolve) => setTimeout(resolve, 700))
      if (state.fail) return route.fulfill({ status: 503, json: { detail: 'Unavailable' } })
      const offset = Number(url.searchParams.get('offset') || 0)
      const limit = Number(url.searchParams.get('limit') || 20)
      return route.fulfill({
        json: {
          items: state.empty ? [] : sources.slice(offset, offset + limit),
          total: state.empty ? 0 : sources.length,
        },
      })
    }
    return route.fulfill({ json: [] })
  })
  return state
}

for (const width of [1440, 390])
  for (const theme of ['light', 'dark']) {
    test(`public sources ${theme} ${width}: counts, combined overview and dedicated tabs`, async ({
      page,
    }) => {
      await page.setViewportSize({ width, height: 1000 })
      await page.addInitScript(
        (value) => localStorage.setItem('marketplace-appearance', value),
        theme,
      )
      await publicCatalogue(page)
      await page.goto('/#application-domains')
      await expect(
        page.getByRole('button', {
          name: /^Insurance\. Insurance has 23 associated source systems/,
        }),
      ).toBeVisible()
      await expect(page.locator('.application-domain-details__metric strong')).toHaveText('23')
      await page.getByRole('button', { name: 'List view', exact: true }).click()
      await expect(
        page.getByRole('columnheader', { name: 'Source systems', exact: true }),
      ).toBeAttached()
      await expect(page.locator('.source-system-count')).toHaveText('23')
      await page.locator('.source-system-count').scrollIntoViewIfNeeded()
      await expect(page.locator('.source-system-count')).toBeInViewport()
      await mkdir('/tmp/marketplace-public-domain-screenshots', { recursive: true })
      await page.screenshot({
        path: `/tmp/marketplace-public-domain-screenshots/${theme}-${width}-list.png`,
        fullPage: true,
      })
      await page.getByRole('button', { name: 'Map view', exact: true }).click()
      await page.getByRole('button', { name: 'View domain details', exact: true }).click()
      await expect(page).toHaveURL(/#application-domains\/10$/)
      const sourceSection = page.locator('.application-domain-sources')
      await expect(sourceSection.locator('tbody tr')).toHaveCount(5)
      await expect(
        sourceSection.getByRole('link', { name: 'Source 01', exact: true }),
      ).toHaveAttribute('href', '#admin/technical-metadata/source-systems/1')
      await expect(sourceSection.getByRole('columnheader')).toHaveText(['Name', 'Type', 'Active'])
      await expect(sourceSection.locator('tbody tr').first()).toContainText('No')
      await expect(page.locator('.custodians tbody')).toContainText('Bob Custodian')
      await expect(page.getByRole('button', { name: 'Add data custodian' })).toHaveCount(0)
      await mkdir('/tmp/marketplace-public-domain-screenshots', { recursive: true })
      await page.screenshot({
        path: `/tmp/marketplace-public-domain-screenshots/${theme}-${width}-overview.png`,
        fullPage: true,
      })
      await page.getByRole('link', { name: 'View all source systems' }).click()
      await expect(page).toHaveURL(/#application-domains\/10\/source-systems$/)
      await expect(sourceSection.locator('tbody tr')).toHaveCount(20)
      await expect(sourceSection.getByText('Showing 1–20 of 23 source systems')).toBeVisible()
      await expect(page.locator('.custodians')).toHaveCount(0)
      await page.getByRole('button', { name: 'Next', exact: true }).click()
      await expect(sourceSection.locator('tbody tr')).toHaveCount(3)
      await expect(sourceSection.getByText('Showing 21–23 of 23 source systems')).toBeVisible()
      await expect(sourceSection).toContainText('Source 23')
      await page.reload()
      await expect(sourceSection.locator('tbody tr')).toHaveCount(20)
      await page.getByRole('link', { name: 'Responsibilities', exact: true }).click()
      await expect(page).toHaveURL(/#application-domains\/10\/custodians$/)
      await expect(sourceSection).toHaveCount(0)
      await expect(page.locator('.custodians tbody')).toContainText('Bob Custodian')
      await page.getByRole('link', { name: 'Overview', exact: true }).click()
      await expect(sourceSection.locator('tbody tr')).toHaveCount(5)
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
    })
  }

test('public source list exposes loading, retry and empty states', async ({ page }) => {
  const state = await publicCatalogue(page)
  state.fail = true
  await page.goto('/#application-domains/10')
  await expect(page.locator('.application-domain-sources [role="alert"]')).toBeVisible()
  await expect(page.locator('.custodians tbody')).toContainText('Bob Custodian')
  state.fail = false
  state.slow = true
  await page.getByRole('button', { name: 'Retry loading source systems' }).click()
  await expect(page.getByText('Loading source systems...', { exact: true })).toBeVisible()
  await expect(page.locator('.application-domain-sources tbody tr')).toHaveCount(5)
  state.empty = true
  state.slow = false
  await page.getByRole('link', { name: 'Source systems', exact: true }).click()
  await expect(
    page.getByText('No source systems are assigned directly to this domain.'),
  ).toBeVisible()
})
