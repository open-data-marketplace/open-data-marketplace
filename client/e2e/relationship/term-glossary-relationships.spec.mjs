import { test, expect } from '../fixtures/browser.mjs'
import { uxCatalogue } from '../fixtures/ux-regression.mjs'

// Isolated published connections exercise the same glossary boundaries as Claim (term 199).
const node = (id, name, glossary_id, glossary_name, kind = 'business_term') => ({
  id,
  kind,
  name,
  definition_preview: `${name} definition`,
  glossary_id,
  glossary_name,
  published_revision_id: id,
  distance_from_root: id === 199 ? 0 : 1,
  is_root: id === 199,
  more_neighbors: 0,
})
const graph = {
  mode: 'term_neighborhood',
  root_id: 199,
  nodes: [
    node(199, 'Claim', 26, 'Claims & Coverage', 'business_object'),
    node(200, 'Claimant', 26, 'Claims & Coverage', 'business_attribute'),
    node(187, 'Non-Life Policy', 25, 'Non-Life Products'),
    node(158, 'Account Holder', 21, 'Savings & Banking'),
    node(900, 'Indirect context', 90, 'Indirect glossary'),
  ],
  edges: [
    [199, 200],
    [199, 187],
    [158, 199],
    [187, 900],
  ].map(([source, target], index) => ({
    id: index + 1,
    source_term_id: source,
    target_term_id: target,
    relationship_type_id: 7,
    type_key: 'related_to',
    type_label: 'is related to',
    type_inverse_label: null,
    owning_glossary_id: source === 158 ? 21 : 26,
    direction: source === 199 ? 'outgoing' : target === 199 ? 'incoming' : 'indirect',
  })),
  limits: {
    depth: 3,
    node_limit: 100,
    edge_limit: 200,
    direction: 'both',
    relationship_type_ids: [],
  },
  truncation: { truncated: false, reasons: [], next_cursor: null },
}

for (const theme of ['light', 'dark']) {
  for (const [width, height] of [
    [1440, 900],
    [1920, 1080],
    [768, 1024],
    [390, 844],
  ]) {
    test(`concept colors and glossary filters: ${width}px ${theme}`, async ({ page }, testInfo) => {
      const state = await uxCatalogue(page)
      const errors = []
      page.on('pageerror', (error) => errors.push(error.message))
      await page.setViewportSize({ width, height })
      await page.addInitScript(
        (value) => localStorage.setItem('marketplace-appearance', value),
        theme,
      )
      await page.route('**/api/authorization/capabilities?**', (route) =>
        route.fulfill({
          json: { resource_type: 'business_term', edit: true, manage_relationships: true },
        }),
      )
      await page.route('**/api/business-terms/199', (route) =>
        route.fulfill({
          json: {
            id: 199,
            name: 'Claim',
            glossary_id: 26,
            parent_id: null,
            parent: null,
            definition: 'Claim definition',
            status: 'published',
            version: 1,
            current: true,
            archived: false,
            business_term_owner_id: 1,
            published_revision_id: 199,
            working_revision_id: null,
            row_version: 1,
            created_at: '2026-01-01T00:00:00Z',
            updated_at: '2026-01-01T00:00:00Z',
          },
        }),
      )
      await page.route('**/api/glossaries/26', (route) =>
        route.fulfill({
          json: {
            id: 26,
            name: 'Claims & Coverage',
            description: '',
            domain_id: 1,
            glossary_owner_id: 1,
            status: 'public',
          },
        }),
      )
      await page.route('**/api/business-terms/199/graph?**', (route) =>
        route.fulfill({ json: graph }),
      )
      await page.goto('/#business-terms/199/relationships')
      await page.evaluate(
        (value) => document.documentElement.setAttribute('data-theme', value),
        theme,
      )
      await expect(page.locator('.graph-node')).toHaveCount(5)
      // The entry view preserves readable names; Fit all remains a deliberate overview command.
      const labelSize = () =>
        page
          .locator('.graph-node__label')
          .evaluateAll((labels) =>
            Math.min(
              ...labels.map(
                (label) => parseFloat(getComputedStyle(label).fontSize) * label.getScreenCTM().a,
              ),
            ),
          )
      await expect.poll(labelSize).toBeGreaterThanOrEqual(13)
      await page.getByRole('button', { name: 'Fit graph to view', exact: true }).click()
      await page.getByRole('button', { name: 'Readable view', exact: true }).click()
      await expect.poll(labelSize).toBeGreaterThanOrEqual(13)
      const glossaries = page.getByRole('group', { name: 'Glossaries', exact: true })
      await expect(glossaries.locator('label')).toHaveText([
        'Claims & Coverage (1)',
        'Non-Life Products (1)',
        'Savings & Banking (1)',
      ])
      // Filter labels and checkboxes share a vertical center at every viewport.
      const offsets = await page.locator('.graph-types label').evaluateAll((labels) =>
        labels.map((label) => {
          const center = (element) => {
            const { top, height } = element.getBoundingClientRect()
            return top + height / 2
          }
          return Math.abs(
            center(label.querySelector('input')) - center(label.querySelector('span')),
          )
        }),
      )
      expect(Math.max(...offsets)).toBeLessThanOrEqual(1)
      // The legend and graph share theme colors, including the highlighted root.
      const fill = (id) =>
        page
          .locator(`[data-term-id="${id}"] .graph-node__box`)
          .evaluate((item) => getComputedStyle(item).fill)
      const swatch = (kind) =>
        page
          .locator(`.graph-legend__swatch--${kind}`)
          .evaluate((item) => getComputedStyle(item).backgroundColor)
      const layerColor = await swatch('layer')
      const termColor = await swatch('term')
      expect(layerColor).not.toBe(termColor)
      expect(await fill(199)).toBe(layerColor)
      expect(await fill(200)).toBe(layerColor)
      expect(await fill(187)).toBe(termColor)
      expect(await fill(158)).toBe(termColor)
      await expect(page.locator('[data-term-id="199"] svg')).toHaveAttribute(
        'data-entity-icon',
        'box',
      )
      await expect(page.locator('[data-term-id="200"] svg')).toHaveAttribute(
        'data-entity-icon',
        'list-filter',
      )
      await expect(page.locator('[data-term-id="187"] svg')).toHaveAttribute(
        'data-entity-icon',
        'book-open',
      )
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
      await page.getByRole('button', { name: 'Fit graph to view' }).click()
      const colorsScreenshot = testInfo.outputPath('concept-colors.png')
      await page.screenshot({ path: colorsScreenshot, fullPage: true })
      await testInfo.attach('concept-colors', { path: colorsScreenshot, contentType: 'image/png' })

      const nonLife = glossaries.getByRole('checkbox', { name: 'Non-Life Products' })
      await nonLife.uncheck()
      await expect(page.locator('.graph-node')).toHaveCount(3)
      await expect(glossaries.locator('label')).toHaveCount(3)
      await page.getByLabel('Direction', { exact: true }).selectOption('outgoing')
      await expect(page.locator('.graph-node')).toHaveCount(2)
      await page.getByRole('button', { name: 'Show as list' }).click()
      await expect(page.locator('.graph-list')).not.toContainText('Account Holder')
      await page.locator('#graph-find-term').fill('Claim')
      await page.locator('.graph-side').getByRole('button', { name: 'Clear all' }).click()
      await expect(page.locator('#graph-find-term')).toHaveValue('Claim')
      await expect(page.locator('.graph-list')).toContainText('Account Holder')
      await page.getByRole('button', { name: 'Show as graph' }).click()
      await expect(page.locator('.graph-node')).toHaveCount(5)

      // Space toggles a focused glossary without losing the root or hiding its filter choice.
      await nonLife.focus()
      await page.keyboard.press('Space')
      await expect(nonLife).not.toBeChecked()
      for (const checkbox of await glossaries.getByRole('checkbox').all()) await checkbox.uncheck()
      await expect(page.locator('.graph-node')).toHaveCount(1)
      await expect(page.getByText('No relationships match the current filters.')).toBeVisible()
      const emptyScreenshot = testInfo.outputPath('empty-filter.png')
      await page.screenshot({ path: emptyScreenshot, fullPage: true })
      await testInfo.attach('empty-filter', { path: emptyScreenshot, contentType: 'image/png' })
      expect(errors).toEqual([])
      expect(state.unexpected).toEqual([])
    })
  }
}
