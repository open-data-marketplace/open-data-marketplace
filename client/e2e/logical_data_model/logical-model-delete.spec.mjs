import { test, expect } from '../fixtures/browser.mjs'
import { uxCatalogue } from '../fixtures/ux-regression.mjs'

const model = {
  id: 9,
  name: 'Customer & Party',
  code: 'CUSTOMER_PARTY',
  description: 'People and organisations',
  version: '1.0',
  status: 'published',
  data_domain: 'Customer',
  entity_count: 2,
  attribute_count: 6,
}
const retained = { ...model, id: 10, name: 'Reference model' }

async function catalogue(page) {
  // Render the actual overview and HTML dialog without deleting shared application records.
  await uxCatalogue(page)
  const state = {
    items: [model, retained],
    allowed: true,
    fail: false,
    deletes: [],
    hold: null,
    domains: [{ value: '1', label: 'Customer', count: 2 }],
    queries: [],
  }
  await page.route(/\/api\/logical-data-models(?:\/|\?|$)/, async (route) => {
    const request = route.request()
    const path = new URL(request.url()).pathname
    if (path.endsWith('/import/options'))
      return route.fulfill({
        json: {
          can_import: state.allowed,
          domains: [{ id: 1, name: 'Customer' }],
          application_domains: [],
          models: state.allowed
            ? [
                {
                  id: 9,
                  name: model.name,
                  description: model.description,
                  data_domain_id: 1,
                  application_domain_id: null,
                  data_domain_name: 'Customer',
                  application_domain_name: null,
                  can_set_data_domain: true,
                  can_set_application_domain: false,
                  can_delete: true,
                },
              ]
            : [],
        },
      })
    if (request.method() === 'DELETE') {
      state.deletes.push(path)
      if (state.hold) await state.hold
      if (state.fail)
        return route.fulfill({
          status: 409,
          json: { detail: 'This model is still referenced by Business Rules.' },
        })
      state.items = state.items.filter((item) => item.id !== Number(path.split('/').at(-1)))
      return route.fulfill({ status: 204 })
    }
    // Preserve exact model scope for both named Domains and Unassigned.
    const query = new URL(request.url()).searchParams
    state.queries.push(query)
    const domain = query.get('domain')
    const selected = state.domains.find((item) => item.value === domain)
    const items = state.items.filter(
      (item) =>
        !domain ||
        (domain === 'unassigned' ? item.data_domain == null : item.data_domain === selected?.label),
    )
    return route.fulfill({
      json: {
        items,
        total: items.length,
        offset: 0,
        limit: 25,
        summary: {
          model_count: items.length,
          entity_count: items.length * 2,
          attribute_count: items.length * 6,
        },
        filters: {
          domains: state.domains,
          statuses: ['published'],
        },
      },
    })
  })
  return state
}

for (const [width, height] of [
  [390, 844],
  [768, 1024],
  [1440, 900],
  [1920, 1080],
]) {
  for (const theme of ['light', 'dark']) {
    test(`Logical Model Domain hierarchy at ${width} ${theme}`, async ({ page }, testInfo) => {
      // Ancestors group the model facets without introducing unrelated catalogue Domains.
      const state = await catalogue(page)
      state.domains = [
        { value: '2', label: 'Customer', count: 1 },
        { value: '3', label: 'Retail', count: 1 },
        { value: 'unassigned', label: 'Unassigned', count: 1 },
      ]
      state.items = [
        model,
        { ...retained, data_domain: 'Retail' },
        { ...model, id: 11, name: 'Unassigned model', data_domain: null },
      ]
      await page.route('**/api/domains?*', (route) =>
        route.fulfill({
          json: [
            { id: 1, name: 'Commercial', parent_domain_id: null },
            { id: 2, name: 'Customer', parent_domain_id: 1 },
            { id: 3, name: 'Retail', parent_domain_id: 2 },
            { id: 4, name: 'Unrelated', parent_domain_id: null },
          ],
        }),
      )
      await page.setViewportSize({ width, height })
      await page.addInitScript(
        (value) => localStorage.setItem('marketplace-appearance', value),
        theme,
      )
      const errors = []
      page.on('pageerror', (error) => errors.push(error.message))
      await page.goto('/#logical-data-models')
      await page.clock.runFor(1400)
      await expect(page.locator('tbody tr')).toHaveCount(3)
      if (width <= 900) await page.locator('.marketplace-filter-panel__trigger').click()
      const trigger = page.locator('#logical-models-domain-filter-trigger')
      await expect(trigger).toHaveText('All domains')
      await trigger.focus()
      await page.keyboard.press('ArrowDown')
      const panel = page.locator('#logical-models-domain-filter-panel')
      const search = page.locator('#logical-models-domain-filter-search')
      await expect(search).toBeFocused()
      await expect(panel.getByRole('checkbox', { name: 'Commercial', exact: true })).toBeDisabled()
      await expect(panel.getByRole('checkbox', { name: 'Unrelated', exact: true })).toHaveCount(0)
      await panel.getByRole('button', { name: 'Expand Commercial', exact: true }).click()
      await expect(panel.getByRole('checkbox', { name: 'Customer', exact: true })).toBeVisible()
      await search.fill('Retail')
      await expect(panel.getByRole('checkbox', { name: 'Customer', exact: true })).toBeVisible()
      await panel.getByRole('checkbox', { name: 'Retail', exact: true }).click()
      await expect(page.locator('tbody tr')).toHaveCount(1)
      await expect.poll(() => state.queries.at(-1)?.get('domain')).toBe('3')
      await page.keyboard.press('Escape')
      await trigger.click()
      await panel.getByRole('button', { name: 'Expand Commercial', exact: true }).click()
      await panel.getByRole('button', { name: 'Expand Customer', exact: true }).click()
      await trigger.hover()
      await page.screenshot({ path: testInfo.outputPath('domain-tree.png'), fullPage: true })
      const bounds = await panel.boundingBox()
      expect(bounds.x).toBeGreaterThanOrEqual(0)
      expect(bounds.x + bounds.width).toBeLessThanOrEqual(width)
      expect(bounds.y).toBeGreaterThanOrEqual(0)
      expect(bounds.y + bounds.height).toBeLessThanOrEqual(height)
      await search.fill('no matching domain')
      await expect(panel.getByRole('status')).toHaveText('No domains found')
      await page.keyboard.press('Escape')
      await expect(trigger).toBeFocused()
      await expect(panel).not.toBeVisible()
      await trigger.click()
      await panel.getByRole('button', { name: 'All domains', exact: true }).click()
      await panel.getByRole('checkbox', { name: 'Unassigned', exact: true }).click()
      await expect(page.locator('tbody tr')).toHaveCount(1)
      await expect(page.locator('tbody')).toContainText('Unassigned model')
      await expect.poll(() => state.queries.at(-1)?.get('domain')).toBe('unassigned')
      await panel.getByRole('button', { name: 'All domains', exact: true }).click()
      await expect(page.locator('tbody tr')).toHaveCount(3)
      await expect.poll(() => state.queries.at(-1)?.has('domain')).toBe(false)
      await expect(page.locator('html')).toHaveAttribute('data-theme', theme)
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
      expect(errors).toEqual([])
    })
  }
}

for (const [width, height] of [
  [1440, 900],
  [1920, 1080],
  [768, 1024],
  [390, 844],
]) {
  for (const theme of ['light', 'dark']) {
    test(`Logical Model delete action and HTML confirmation at ${width} ${theme}`, async ({
      page,
    }, testInfo) => {
      await page.setViewportSize({ width, height })
      await page.addInitScript(
        (value) => localStorage.setItem('marketplace-appearance', value),
        theme,
      )
      const state = await catalogue(page)
      await page.goto('/#logical-data-models')
      await expect(page.locator('tbody tr')).toHaveCount(2)
      await expect(page.getByText('Browse entities', { exact: false })).toHaveCount(0)
      await expect(page.getByRole('link', { name: model.name, exact: true })).toHaveAttribute(
        'href',
        '#logical-data-models/9/entities',
      )
      const remove = page.getByRole('button', { name: `Delete ${model.name}`, exact: true })
      await expect(
        page.locator('tbody tr').first().locator('td').last().locator('button'),
      ).toHaveCount(1)
      await expect(remove.locator('use')).toHaveAttribute('href', /#trash$/)
      await remove.scrollIntoViewIfNeeded()
      await remove.focus()
      await remove.press('Shift+Tab')
      await page.keyboard.press('Tab')
      await expect(remove).toHaveCSS('outline-style', 'solid')
      await remove.hover()
      await expect(remove).not.toHaveCSS('background-color', 'rgba(0, 0, 0, 0)')
      expect((await remove.boundingBox()).width).toBe(40)
      await page.screenshot({
        path: testInfo.outputPath(`actions-${width}-${theme}.png`),
        fullPage: true,
        animations: 'disabled',
      })
      await remove.click()
      const dialog = page.getByRole('dialog')
      await expect(dialog).toContainText(model.name)
      await expect(dialog).toContainText(
        'all its Entities, Attributes, Data Types and owned Relationships',
      )
      await expect(dialog.getByRole('button', { name: 'Cancel', exact: true })).toBeFocused()
      await page.screenshot({
        path: testInfo.outputPath(`confirmation-${width}-${theme}.png`),
        fullPage: true,
        animations: 'disabled',
      })
      await page.keyboard.press('Escape')
      expect(state.deletes).toEqual([])
      await expect(remove).toBeFocused()
      await remove.click()
      await dialog.getByRole('button', { name: 'Cancel', exact: true }).click()
      expect(state.deletes).toEqual([])
      await remove.click()
      await dialog.getByRole('button', { name: 'Delete', exact: true }).click()
      await expect(
        page.getByRole('status').filter({ hasText: `Deleted Logical Data Model "${model.name}".` }),
      ).toBeVisible()
      await expect(page.locator('tbody tr')).toHaveCount(1)
      await expect(
        page.getByRole('heading', { name: 'Logical Data Models (1)', exact: true }),
      ).toBeVisible()
      expect(state.deletes).toEqual(['/api/logical-data-models/9'])
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
    })
  }
}

test('Referenced deletion preserves the row, blocks duplicate writes and hides unauthorized actions', async ({
  page,
}) => {
  const state = await catalogue(page)
  state.fail = true
  let release
  state.hold = new Promise((resolve) => {
    release = resolve
  })
  await page.goto('/#logical-data-models')
  await page.getByRole('button', { name: `Delete ${model.name}`, exact: true }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Delete', exact: true }).click()
  await expect(
    page.getByRole('button', { name: `Deleting ${model.name}`, exact: true }),
  ).toBeDisabled()
  release()
  await expect(page.getByRole('alert')).toContainText('still referenced by Business Rules')
  await expect(page.locator('tbody tr')).toHaveCount(2)
  expect(state.deletes).toHaveLength(1)
  state.allowed = false
  await page.reload()
  await expect(page.locator('tbody tr')).toHaveCount(2)
  await expect(page.getByRole('button', { name: /^Delete / })).toHaveCount(0)
})
