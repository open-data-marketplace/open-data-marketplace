import { test, expect, privateAccessMode } from '../fixtures/browser.mjs'
import { uxCatalogue } from '../fixtures/ux-regression.mjs'

const terms = [
  { id: 21, name: 'Customer identifier', definition: 'The governed customer identifier.' },
  { id: 22, name: 'Customer segment', definition: 'A grouping of customers with shared needs.' },
].map((term) => ({
  ...term,
  glossary_id: 11,
  parent_id: null,
  parent: null,
  archived: false,
  status: 'published',
  business_term_owner_id: 1,
  current: true,
  version: 1,
  published_revision_id: 1,
  working_revision_id: null,
  row_version: 1,
  created_at: '2026-10-01T00:00:00Z',
  updated_at: '2026-10-01T00:00:00Z',
}))
const designations = ['PROPOSED', 'APPROVED', 'RETIRED'].map((status, index) => ({
  id: index + 1,
  business_term_id: 21,
  business_term: { id: 21, name: terms[0].name },
  data_domain_id: index === 0 ? null : 1,
  data_domain: index === 0 ? null : { id: 1, name: 'Customer' },
  scope: index === 0 ? 'ENTERPRISE' : 'DOMAIN',
  is_enterprise: index === 0,
  criticality: 'HIGH',
  status,
  justification: 'Customer identity supports governed reporting.',
  business_impact: null,
  owner_id: null,
  steward_id: null,
  approved_by: null,
  approved_at: null,
  retired_by: null,
  retired_at: null,
  review_date: null,
  created_by: 1,
  row_version: 1,
  created_at: '2026-10-01T00:00:00Z',
  updated_at: '2026-10-01T00:00:00Z',
}))

async function prepare(page) {
  await uxCatalogue(page)
  await privateAccessMode(page)
  await page.route(/\/api\/domains(?:\?|$)/, (route) =>
    route.fulfill({ json: [{ id: 1, name: 'Customer' }] }),
  )
  await page.route(/\/api\/glossaries(?:\?|$)/, (route) =>
    route.fulfill({
      json: [{ id: 11, name: 'Customer vocabulary', domain_id: 1, status: 'public' }],
    }),
  )
  await page.route(/\/api\/business-terms(?:\?|$)/, (route) => route.fulfill({ json: terms }))
  await page.route(/\/api\/tags(?:\?|$)/, (route) =>
    route.fulfill({ json: { items: [], total: 0 } }),
  )
  await page.route(/\/api\/critical-data-elements(?:\?|$)/, (route) =>
    route.fulfill({ json: { items: designations, total: 3, offset: 0, limit: 100 } }),
  )
}

for (const theme of ['light', 'dark']) {
  for (const width of [390, 1440]) {
    test(`term and CDE catalogue icons: ${width}px ${theme}`, async ({ page }, testInfo) => {
      await prepare(page)
      await page.setViewportSize({ width, height: 1000 })
      await page.addInitScript(
        (theme) => localStorage.setItem('marketplace-appearance', theme),
        theme,
      )
      for (const route of ['critical-data-elements', 'business-terms']) {
        await page.goto(`/#${route}`)
        await expect(page.locator('tbody tr')).toHaveCount(route === 'business-terms' ? 2 : 3)
        if (route === 'critical-data-elements') {
          // Domain totals use the same glyph as the domain catalogue, inside the compact summary badge.
          const domains = page.locator('.cde-stat').filter({ hasText: 'Domain CDEs' })
          await expect(domains.locator('.entity-icon-badge--small .lucide-network')).toBeVisible()
          await expect(domains.locator('.lucide-layers')).toHaveCount(0)
        }
        const criticalIcons = page.locator(
          'tbody .entity-icon[data-entity-type="critical_data_element"]',
        )
        await expect(criticalIcons).toHaveCount(route === 'business-terms' ? 1 : 3)
        for (const icon of await criticalIcons.all()) {
          await expect(icon.locator('.lucide-shield-check.entity-icon__glyph')).toHaveCount(1)
          const colors = await icon.evaluate((icon) => {
            const sample = document.createElement('span')
            sample.style.color = 'var(--entity-critical-data-element-color)'
            icon.append(sample)
            const expected = getComputedStyle(sample).color
            sample.remove()
            return {
              actual: getComputedStyle(icon.querySelector('svg')).color,
              expected,
            }
          })
          expect(colors.actual).toBe(colors.expected)
        }
        if (route === 'business-terms') {
          const normal = page.locator('a[href="#business-terms/22"]')
          await expect(normal.locator('.lucide-book-open.entity-icon__glyph')).toHaveCount(1)
          await expect(normal.locator('[data-entity-type="business_term"]')).toHaveCount(1)
          await normal.hover()
          await normal.focus()
          await expect(normal).toBeFocused()
          await expect(page.getByRole('link', { name: terms[0].name, exact: true })).toBeVisible()
        }
        expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(
          width,
        )
        await page.screenshot({
          path: testInfo.outputPath(`${route}-${width}-${theme}.png`),
          fullPage: true,
        })
      }
    })
  }
}
