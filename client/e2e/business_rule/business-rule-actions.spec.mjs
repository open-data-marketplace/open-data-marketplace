import { test, expect } from '../fixtures/browser.mjs'
import { uxCatalogue } from '../fixtures/ux-regression.mjs'

const draft = {
  id: 7,
  rule_key: 'POLICY-DATES',
  version: 2,
  name: 'Policy dates must be consistent',
  code: 'BR-POL-001',
  description: 'End date follows start date.',
  rule_type: 'VALIDATION',
  status: 'draft',
  severity: 'high',
  data_domain_id: 2,
  data_domain_name: 'Insurance',
  owner_id: null,
  owner_name: null,
  steward_id: null,
  steward_name: null,
  logical_entity_count: 0,
  logical_attribute_count: 0,
  data_quality_check_count: 0,
  can_delete: true,
  created_at: '2026-11-01T09:00:00Z',
  updated_at: '2026-11-01T09:00:00Z',
}
const published = {
  ...draft,
  id: 8,
  name: 'Published requirement',
  status: 'published',
  can_delete: false,
}

async function catalogue(page) {
  // Use the real catalogue and confirmation components while keeping writes in an isolated fixture.
  await uxCatalogue(page)
  const state = {
    items: [draft, published],
    manageable: true,
    fail: false,
    hold: null,
    deletes: [],
    queries: [],
  }
  await page.route(/\/api\/business-rules(?:\/|\?|$)/, async (route) => {
    const request = route.request()
    const path = new URL(request.url()).pathname
    if (path.endsWith('/management-domains'))
      return route.fulfill({ json: state.manageable ? [{ id: 2, name: 'Insurance' }] : [] })
    if (request.method() === 'DELETE') {
      state.deletes.push(path)
      if (state.hold) await state.hold
      if (state.fail)
        return route.fulfill({
          status: 409,
          json: { detail: 'The Business Rule changed. Reload before deleting.' },
        })
      state.items = state.items.filter((rule) => rule.id !== Number(path.split('/').at(-1)))
      return route.fulfill({ status: 204 })
    }
    const id = Number(path.split('/').at(-1))
    if (id) {
      const rule = state.items.find((item) => item.id === id)
      if (!rule) return route.fulfill({ status: 404, json: { detail: 'Rule not found' } })
      return route.fulfill({
        json: {
          ...rule,
          previous_version_id: null,
          data_domain: { id: 2, name: 'Insurance' },
          owner: null,
          steward: null,
          created_by: { id: 1, display_name: 'Catalogue Reader' },
          expression: null,
          expression_language: null,
          change_reason: null,
          logical_entities: [],
          logical_attributes: [],
          data_quality_checks: [],
          is_latest_version: true,
          latest_version_id: id,
          latest_version: rule.version,
        },
      })
    }
    // Domain selection retains the catalogue's exact-scope API contract.
    const query = new URL(request.url()).searchParams
    state.queries.push(query)
    const selectedDomain = Number(query.get('data_domain_id'))
    const items = state.items.filter(
      (item) => !selectedDomain || item.data_domain_id === selectedDomain,
    )
    return route.fulfill({
      json: {
        items,
        total: items.length,
        offset: 0,
        limit: 25,
        summary: { rule_count: items.length, domain_count: 1, linked_check_rule_count: 0 },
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
    test(`Business Rule Domain hierarchy at ${width} ${theme}`, async ({ page }, testInfo) => {
      // Readers find subdomains in context while the picker changes one exact Rule scope at a time.
      const state = await catalogue(page)
      state.items = [draft, { ...published, data_domain_id: 3, data_domain_name: 'Accounting' }]
      await page.route('**/api/domains?*', (route) =>
        route.fulfill({
          json: [
            { id: 2, name: 'Insurance', parent_domain_id: 1 },
            { id: 1, name: 'Commercial', parent_domain_id: null },
            { id: 3, name: 'Accounting', parent_domain_id: 2 },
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
      await page.goto('/#business-rules')
      await page.clock.runFor(1400)
      await expect(page.locator('tbody tr')).toHaveCount(2)
      if (width <= 900) await page.locator('.marketplace-filter-panel__trigger').click()
      const trigger = page.locator('#business-rules-domain-filter-trigger')
      await expect(trigger).toHaveText('All domains')
      await trigger.focus()
      await page.keyboard.press('ArrowDown')
      const panel = page.locator('#business-rules-domain-filter-panel')
      const search = page.locator('#business-rules-domain-filter-search')
      await expect(search).toBeFocused()
      await expect(panel.getByRole('checkbox', { name: 'Insurance', exact: true })).toHaveCount(0)
      await panel.getByRole('button', { name: 'Expand Commercial', exact: true }).click()
      await expect(panel.getByRole('checkbox', { name: 'Insurance', exact: true })).toBeVisible()
      await search.fill('Accounting')
      await expect(panel.getByRole('checkbox', { name: 'Commercial', exact: true })).toBeVisible()
      await expect(panel.getByRole('checkbox', { name: 'Insurance', exact: true })).toBeVisible()
      await panel.getByRole('checkbox', { name: 'Accounting', exact: true }).click()
      await expect(trigger).toHaveText('Selected domains · 1')
      await expect(page.locator('tbody tr')).toHaveCount(1)
      await expect.poll(() => state.queries.at(-1)?.get('data_domain_id')).toBe('3')
      await page.keyboard.press('Escape')
      await trigger.click()
      await panel.getByRole('button', { name: 'Expand Commercial', exact: true }).click()
      await panel.getByRole('button', { name: 'Expand Insurance', exact: true }).click()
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
      await expect(panel).not.toBeVisible()
      await expect(trigger).toBeFocused()
      await trigger.click()
      await panel.getByRole('button', { name: 'All domains', exact: true }).click()
      await expect(page.locator('tbody tr')).toHaveCount(2)
      await expect.poll(() => state.queries.at(-1)?.has('data_domain_id')).toBe(false)
      await expect(page.locator('html')).toHaveAttribute('data-theme', theme)
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
      expect(errors).toEqual([])
    })
  }
}

for (const width of [390, 768, 1440]) {
  for (const theme of ['light', 'dark']) {
    test(`Business Rule hero uses the shared soft icon treatment: ${width} ${theme}`, async ({
      page,
    }, testInfo) => {
      // Rule browsing and authoring retain their teal identity without a solid badge overpowering the heading.
      await page.setViewportSize({ width, height: 1000 })
      await page.addInitScript(
        (value) => localStorage.setItem('marketplace-appearance', value),
        theme,
      )
      await catalogue(page)
      for (const route of ['business-rules', 'business-rules/create', 'business-rules/7/edit']) {
        await page.goto(`/#${route}`)
        const icon = page.locator('.marketplace-page-header__leading .entity-hero-icon')
        await expect(icon).toBeVisible()
        const appearance = await icon.evaluate((element) => {
          const probe = document.createElement('span')
          probe.style.color = 'var(--entity-business-rule-color)'
          probe.style.backgroundColor = 'var(--entity-business-rule-primary)'
          element.append(probe)
          const expected = getComputedStyle(probe)
          const result = {
            foreground: getComputedStyle(element.querySelector('svg')).color,
            background: getComputedStyle(element).backgroundColor,
            expectedForeground: expected.color,
            solidPrimary: expected.backgroundColor,
            width: element.getBoundingClientRect().width,
            height: element.getBoundingClientRect().height,
          }
          probe.remove()
          return result
        })
        expect(appearance.foreground).toBe(appearance.expectedForeground)
        expect(appearance.background).not.toBe(appearance.solidPrimary)
        expect(appearance.width).toBe(appearance.height)
        await page
          .locator('.entity-hero--bleed')
          .screenshot({ path: testInfo.outputPath(`${route.replaceAll('/', '-')}.png`) })
        expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
          true,
        )
      }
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
    test(`Business Rule pencil and delete row actions at ${width} ${theme}`, async ({
      page,
    }, testInfo) => {
      // Match the Glossary's right-aligned 40px pencil/trash controls in both themes and responsive layouts.
      await page.setViewportSize({ width, height })
      await page.addInitScript(
        (value) => localStorage.setItem('marketplace-appearance', value),
        theme,
      )
      const state = await catalogue(page)
      await page.goto('/#business-rules')
      await expect(page.locator('tbody tr')).toHaveCount(2)
      const edit = page.getByRole('button', { name: `Edit ${draft.name}`, exact: true })
      const remove = page.getByRole('button', { name: `Delete ${draft.name}`, exact: true })
      const actions = page.locator('tbody tr').first().locator('td').last()
      await expect(actions.locator('button')).toHaveCount(2)
      await expect(edit.locator('use')).toHaveAttribute('href', /#pencil$/)
      await expect(remove.locator('use')).toHaveAttribute('href', /#trash$/)
      await expect(edit).toHaveText('')
      await edit.scrollIntoViewIfNeeded()
      const editBox = await edit.boundingBox()
      const deleteBox = await remove.boundingBox()
      expect(editBox.width).toBe(40)
      expect(deleteBox.width).toBe(40)
      expect(deleteBox.x).toBeGreaterThan(editBox.x + editBox.width)
      expect(deleteBox.y).toBe(editBox.y)
      if (width >= 1440)
        expect(
          await page
            .locator('.business-rules__table')
            .evaluate((element) => element.scrollWidth <= element.clientWidth + 1),
        ).toBe(true)
      await edit.focus()
      await edit.press('Tab')
      await remove.press('Shift+Tab')
      await expect(edit).toHaveCSS('outline-style', 'solid')
      await remove.hover()
      await expect(remove).not.toHaveCSS('background-color', 'rgba(0, 0, 0, 0)')
      await page.screenshot({
        path: testInfo.outputPath(`actions-${width}-${theme}.png`),
        fullPage: true,
      })
      await expect(
        page.getByRole('button', { name: `Delete ${published.name}`, exact: true }),
      ).toBeDisabled()

      await remove.click()
      const dialog = page.getByRole('dialog')
      await expect(dialog).toContainText('all its versions and applicability links')
      await expect(dialog.getByRole('button', { name: 'Cancel', exact: true })).toBeFocused()
      await page.screenshot({
        path: testInfo.outputPath(`confirmation-${width}-${theme}.png`),
        fullPage: true,
      })
      await page.keyboard.press('Escape')
      await expect(dialog).not.toBeVisible()
      expect(state.deletes).toHaveLength(0)
      await expect(remove).toBeFocused()
      await remove.click()
      await dialog.getByRole('button', { name: 'Delete', exact: true }).click()
      await expect(
        page.getByRole('status').filter({ hasText: `Deleted Business Rule "${draft.name}".` }),
      ).toBeVisible()
      await expect(page.locator('tbody tr')).toHaveCount(1)
      expect(state.deletes).toEqual(['/api/business-rules/7'])
      await page.getByRole('button', { name: `Edit ${published.name}`, exact: true }).press('Enter')
      await expect(page).toHaveURL(/#business-rules\/8\/edit$/)
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
    })
  }
}

test('Business Rule deletion exposes conflicts, blocks duplicate writes and hides unauthorized actions', async ({
  page,
}) => {
  // Failed and pending writes retain the row; discovery does not grant management controls.
  const state = await catalogue(page)
  await page.goto('/#business-rules')
  const remove = page.getByRole('button', { name: `Delete ${draft.name}`, exact: true })
  state.fail = true
  await remove.click()
  await page.getByRole('dialog').getByRole('button', { name: 'Delete', exact: true }).click()
  await expect(page.getByRole('alert')).toContainText('Reload before deleting')
  await expect(page.locator('tbody tr')).toHaveCount(2)
  state.fail = false
  let release
  state.hold = new Promise((resolve) => {
    release = resolve
  })
  await remove.click()
  await page.getByRole('dialog').getByRole('button', { name: 'Delete', exact: true }).click()
  await expect(
    page.getByRole('button', { name: `Deleting ${draft.name}`, exact: true }),
  ).toBeDisabled()
  await expect(page.getByRole('button', { name: `Edit ${draft.name}`, exact: true })).toBeDisabled()
  release()
  await expect(page.locator('tbody tr')).toHaveCount(1)
  expect(state.deletes).toHaveLength(2)
  state.manageable = false
  await page.reload()
  await expect(page.locator('tbody tr')).toHaveCount(1)
  await expect(page.locator('tbody .row-icon-button')).toHaveCount(0)
})
