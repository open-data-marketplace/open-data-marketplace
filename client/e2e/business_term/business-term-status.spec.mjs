import { test, expect } from '../fixtures/browser.mjs'
import { uxCatalogue } from '../fixtures/ux-regression.mjs'

// Keep hierarchy and status controls consistent across editor layouts.
for (const theme of ['light', 'dark']) {
  for (const [width, height] of [
    [1440, 900],
    [1920, 1080],
    [768, 1024],
    [390, 844],
  ]) {
    test(`business term status: ${width}px ${theme}`, async ({ page }, testInfo) => {
      await uxCatalogue(page)
      await page.setViewportSize({ width, height })
      await page.addInitScript(
        (value) => localStorage.setItem('marketplace-appearance', value),
        theme,
      )
      const term = {
        id: 73,
        glossary_id: 26,
        parent_id: 72,
        parent: { id: 72, glossary_id: 26, name: 'Customer type' },
        name: 'Customer',
        definition: 'A party that holds or receives a company product or service.',
        status: 'published',
        version: 1,
        current: true,
        archived: false,
        business_term_owner_id: 61,
        published_revision_id: 80,
        working_revision_id: null,
        row_version: 1,
        created_at: '2026-10-01T10:00:00Z',
        updated_at: '2026-10-01T10:00:00Z',
      }
      let canPublish = false
      await page.route('**/api/authorization/capabilities?**', (route) =>
        route.fulfill({
          json: {
            resource_type: 'business_term',
            edit: true,
            publish: canPublish,
            manage_ownership: false,
          },
        }),
      )
      await page.route('**/api/business-terms/73', (route) => route.fulfill({ json: term }))
      await page.route('**/api/business-terms?**', async (route) => {
        const url = new URL(route.request().url())
        expect(url.searchParams.get('glossary_id')).toBe('26')
        expect(url.searchParams.get('compact')).toBe('true')
        expect(url.searchParams.get('exclude_id')).toBe('73')
        return route.fulfill({
          json: [
            {
              id: 72,
              glossary_id: 26,
              name: 'Customer type',
              definition_preview: 'A category of customer.',
            },
          ],
        })
      })
      await page.route('**/api/business-terms/73/published', (route) =>
        route.fulfill({ json: { ...term, id: 80, properties: [] } }),
      )
      await page.route('**/api/business-terms/73/relationships?**', (route) =>
        route.fulfill({ json: [] }),
      )
      await page.goto('/#business-terms/73/edit')
      const parent = page.locator('#business-term-parent')
      await expect(parent).toContainText('Customer type')
      await page.getByRole('button', { name: 'Clear parent' }).click()
      await expect(parent).toContainText('No parent selected')
      await parent.click()
      await page.getByRole('searchbox', { name: 'Search business terms...' }).fill('Customer')
      const parentOption = page.getByRole('option', { name: /Customer type/ })
      await expect(parentOption).toBeVisible()
      await parentOption.click()
      await expect(parent).toContainText('Customer type')

      const status = page.locator('#business-term-status')
      await expect(status).toContainText('Published')
      await status.click()
      const draft = page.getByRole('option', { name: 'Draft', exact: true })
      const published = page.getByRole('option', { name: 'Published', exact: true })
      await expect(draft).toBeEnabled()
      await expect(published).toBeDisabled()
      await expect(published).toHaveAttribute('aria-selected', 'true')
      await page.screenshot({ path: testInfo.outputPath('published-status.png') })
      await draft.click()
      await expect(status).toContainText('Draft')
      await page.keyboard.press('Tab')

      // Publishers can also select Published when revising a draft term.
      canPublish = true
      term.status = 'draft'
      await page.reload()
      await expect(status).toContainText('Draft')
      await status.focus()
      await page.keyboard.press('ArrowDown')
      await expect(published).toBeEnabled()
      await page.keyboard.press('ArrowDown')
      await page.keyboard.press('Enter')
      await expect(status).toContainText('Published')
    })
  }
}
