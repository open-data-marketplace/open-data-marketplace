import { test, expect, privateAccessMode } from '../fixtures/browser.mjs'

const items = [
  {
    id: 1,
    source_system_id: 1,
    source_system_name: 'Finance Warehouse',
    name: 'finance_core',
    catalog: 'finance_core',
    kind: 'catalog',
    child_count: 240,
  },
  {
    id: 2,
    source_system_id: 2,
    source_system_name: 'Customer Analytics',
    name: 'bronze_crm',
    catalog: 'customer_data',
    kind: 'schema',
    child_count: 107,
  },
  {
    id: 3,
    source_system_id: 2,
    source_system_name: 'Customer Analytics',
    name: 'silver_crm',
    catalog: 'customer_data',
    kind: 'schema',
    child_count: 133,
  },
  {
    id: 4,
    source_system_id: 3,
    source_system_name: 'Enterprise Unity Catalog',
    name: 'claims',
    catalog: 'operations',
    kind: 'schema',
    child_count: 86,
  },
  {
    id: 5,
    source_system_id: 4,
    source_system_name: 'Marketplace PostgreSQL',
    name: 'reporting',
    catalog: null,
    kind: 'database',
    child_count: 64,
  },
  {
    id: 6,
    source_system_id: 3,
    source_system_name: 'Enterprise Unity Catalog',
    name: 'reference_data',
    catalog: 'reference_data',
    kind: 'catalog',
    child_count: 52,
  },
]
async function fixture(page, role = 'admin') {
  // Real Vue components render against deterministic API state; PostgreSQL tests own persistence validation.
  const state = {
    fail: false,
    moveRequests: [],
    writes: [],
    queries: [],
    empty: false,
    inventory: items,
    overlapping: false,
    nameConflict: false,
    validations: [],
  }
  await page.route('**/api/**', async (route) => {
    const url = new URL(route.request().url()),
      path = url.pathname
    if (path.startsWith('/api/source-asset-moves')) state.moveRequests.push(path)
    if (path === '/api/auth/session' && role === 'anonymous') return route.fulfill({ json: null })
    if (path === '/api/auth/session')
      return route.fulfill({
        json: {
          id: 1,
          username: 'admin',
          firstname: 'Piet',
          lastname: 'Owner',
          email: 'admin@example.test',
          role,
          is_disabled: false,
          roles_and_responsibilities: [],
        },
      })
    if (path.includes('/authorization/capabilities'))
      return route.fulfill({
        json: {
          resource_type: 'technical_metadata',
          read: true,
          edit: true,
          create: true,
          manage: true,
        },
      })
    if (path === '/api/source-asset-moves/sources')
      return route.fulfill({
        json: [
          { id: 10, name: 'Enterprise Data Platform' },
          { id: 3, name: 'Enterprise Unity Catalog' },
        ],
      })
    if (path === '/api/source-asset-moves/preview') {
      const ids = route.request().postDataJSON().asset_ids
      const selected = state.inventory.filter((item) => ids.includes(item.id))
      if (state.overlapping && selected.some((item) => item.kind === 'catalog')) {
        return route.fulfill({
          json: {
            items: selected.filter((item) => item.kind === 'catalog'),
            child_count: 352,
            asset_count: 353,
            token: 'a'.repeat(64),
          },
        })
      }
      const children = selected.reduce((sum, item) => sum + item.child_count, 0)
      return route.fulfill({
        json: {
          items: selected,
          child_count: children,
          asset_count: selected.length + children,
          token: 'a'.repeat(64),
        },
      })
    }
    if (path === '/api/source-asset-moves/validate') {
      state.validations.push(route.request().postDataJSON())
      return route.fulfill({
        json: state.nameConflict
          ? {
              valid: false,
              validation_token: null,
              conflicts: [
                {
                  kind: 'catalog',
                  name: 'customer_analytics',
                  message:
                    'Catalog "customer_analytics" already exists in "Enterprise Data Platform".',
                },
              ],
            }
          : { valid: true, conflicts: [], validation_token: 'b'.repeat(64) },
      })
    }
    if (path === '/api/source-asset-moves' && route.request().method() === 'POST') {
      state.writes.push(route.request().postDataJSON())
      return state.fail
        ? route.fulfill({
            status: 409,
            json: { detail: 'The selected Assets changed. Review the selection again' },
          })
        : route.fulfill({ json: { moved_count: 483 } })
    }
    if (path === '/api/source-asset-moves') {
      state.queries.push(url.searchParams.toString())
      const search = (url.searchParams.get('search') || '').toLowerCase()
      const kind = url.searchParams.get('kind')
      const filtered = state.empty
        ? []
        : state.inventory.filter(
            (item) =>
              (!kind || item.kind === kind) &&
              `${item.name} ${item.catalog} ${item.source_system_name}`
                .toLowerCase()
                .includes(search),
          )
      const offset = Number(url.searchParams.get('offset') || 0)
      const limit = Number(url.searchParams.get('limit') || 12)
      return route.fulfill({
        json: { items: filtered.slice(offset, offset + limit), total: filtered.length },
      })
    }
    if (path === '/api/source-systems/filter-options')
      return route.fulfill({
        json: { source_types: [], environments: [], connector_configurations: [] },
      })
    if (path === '/api/source-systems') return route.fulfill({ json: { items: [], total: 0 } })
    return route.fulfill({ json: [] })
  })
  await privateAccessMode(page)
  if (role === 'anonymous')
    await page.route('**/api/config/public', (route) =>
      route.fulfill({
        json: { access_mode: 'public', authentication_enabled: true, registration_enabled: true },
      }),
    )
  return state
}
for (const width of [390, 768, 1440, 1920])
  for (const theme of ['light', 'dark']) {
    test(`${width} ${theme}: selection and destination match the design while retaining the hero`, async ({
      page,
    }, info) => {
      // Compare the unchanged hero presentation before and after navigation to the new maintenance tab.
      await page.setViewportSize({ width, height: width === 390 ? 844 : 1080 })
      await page.addInitScript(
        (value) => localStorage.setItem('marketplace-appearance', value),
        theme,
      )
      const state = await fixture(page)
      const errors = []
      page.on('pageerror', (error) => errors.push(error.message))
      await page.goto('/#admin/technical-metadata/source-systems')
      const hero = page.locator('[data-page-frame] > .entity-hero--bleed').first()
      await expect(hero).toBeVisible()
      const before = await hero.evaluate((element) => {
        const style = getComputedStyle(element),
          rect = element.getBoundingClientRect()
        return {
          height: rect.height,
          background: style.backgroundImage,
          padding: style.padding,
          title: element.querySelector('h1')?.textContent,
        }
      })
      await hero.screenshot({ path: info.outputPath('hero-before.png') })
      await page.getByRole('link', { name: 'Move assets', exact: true }).click()
      await expect(page.getByRole('heading', { name: 'Move assets', exact: true })).toBeVisible()
      const after = await hero.evaluate((element) => {
        const style = getComputedStyle(element),
          rect = element.getBoundingClientRect()
        return {
          height: rect.height,
          background: style.backgroundImage,
          padding: style.padding,
          title: element.querySelector('h1')?.textContent,
        }
      })
      expect(after).toEqual(before)
      await hero.screenshot({ path: info.outputPath('hero-after.png') })
      for (const item of items.slice(0, 3))
        await page
          .getByLabel(`Select ${item.name} from ${item.source_system_name}`, { exact: true })
          .check()
      await expect(page.getByText('3 items selected · 480 child assets included')).toBeVisible()
      await page.screenshot({ path: info.outputPath('selection.png'), fullPage: true })
      const move = page.getByRole('button', { name: 'Move to source system', exact: true })
      await move.focus()
      await page.keyboard.press('Enter')
      const dialog = page.getByRole('dialog')
      await expect(dialog.getByRole('button', { name: 'Move assets', exact: true })).toBeDisabled()
      const bounds = await dialog.boundingBox()
      expect(bounds.y).toBeGreaterThanOrEqual(0)
      expect(bounds.y + bounds.height).toBeLessThanOrEqual(page.viewportSize().height)
      await expect(dialog.getByRole('button', { name: 'Cancel', exact: true })).toBeFocused()
      await page.getByRole('combobox', { name: 'Destination source system', exact: true }).click()
      await page.getByPlaceholder('Search source systems…').fill('Enterprise')
      await expect(
        page.getByRole('option', { name: 'Enterprise Data Platform', exact: true }),
      ).toBeVisible()
      await page.screenshot({ path: info.outputPath('destination-search.png') })
      await page.getByRole('option', { name: 'Enterprise Data Platform', exact: true }).click()
      await expect(dialog.getByRole('button', { name: 'Move assets', exact: true })).toBeDisabled()
      await dialog.getByRole('button', { name: 'Validate', exact: true }).click()
      await expect(dialog.getByRole('button', { name: 'Move assets', exact: true })).toBeEnabled()
      await page.screenshot({ path: info.outputPath('confirmation.png') })
      await page.keyboard.press('Escape')
      await expect(dialog).not.toBeVisible()
      expect(state.writes).toHaveLength(0)
      await expect(move).toBeFocused()
      await move.click()
      await page.getByRole('combobox', { name: 'Destination source system', exact: true }).click()
      await page.getByRole('option', { name: 'Enterprise Data Platform', exact: true }).click()
      await dialog.getByRole('button', { name: 'Validate', exact: true }).click()
      await dialog.getByRole('button', { name: 'Move assets', exact: true }).click()
      await expect(page.locator('.asset-moves__notice')).toContainText(
        '483 assets moved successfully.',
      )
      expect(state.writes).toHaveLength(1)
      expect(state.writes[0]).toMatchObject({
        asset_ids: [1, 2, 3],
        destination_source_system_id: 10,
      })
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
      expect(errors).toEqual([])
    })
  }

test('search, type filtering, failed confirmation and empty state', async ({ page }) => {
  // Error recovery keeps selection while a fresh server review replaces the rejected receipt.
  const state = await fixture(page)
  await page.goto('/#admin/technical-metadata/move-assets')
  await page.getByRole('searchbox', { name: 'Search move assets', exact: true }).fill('bronze')
  await expect(
    page.getByLabel('Select bronze_crm from Customer Analytics', { exact: true }),
  ).toBeVisible()
  await expect(page.locator('tbody tr')).toHaveCount(1)
  await page.getByLabel('Select bronze_crm from Customer Analytics', { exact: true }).check()
  await page.getByRole('button', { name: 'Move to source system', exact: true }).click()
  await page.getByRole('combobox', { name: 'Destination source system', exact: true }).click()
  await page.getByRole('option', { name: 'Enterprise Data Platform', exact: true }).click()
  state.fail = true
  await page.getByRole('dialog').getByRole('button', { name: 'Validate', exact: true }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Move assets', exact: true }).click()
  await expect(page.getByRole('alert')).toContainText('The selected Assets changed')
  await page.getByRole('button', { name: 'Review selection again', exact: true }).click()
  await expect(
    page.getByRole('button', { name: 'Move to source system', exact: true }),
  ).toBeEnabled()
  await page.getByRole('button', { name: 'Clear selection', exact: true }).click()
  state.empty = true
  await page.getByRole('searchbox', { name: 'Search move assets', exact: true }).fill('missing')
  await expect(page.getByRole('heading', { name: 'No assets found', exact: true })).toBeVisible()
})

for (const width of [390, 1440])
  for (const theme of ['light', 'dark']) {
    test(`${width} ${theme}: compact table shows 25 rows and pages without losing selection`, async ({
      page,
    }, info) => {
      // Real pagination exercises a full compact page plus a final partial page.
      await page.setViewportSize({ width, height: width === 390 ? 844 : 1080 })
      await page.addInitScript(
        (value) => localStorage.setItem('marketplace-appearance', value),
        theme,
      )
      const state = await fixture(page)
      state.inventory = Array.from({ length: 26 }, (_, index) => ({
        ...items[1],
        id: 100 + index,
        name: `schema_${String(index + 1).padStart(2, '0')}`,
      }))
      await page.goto('/#admin/technical-metadata/move-assets')
      const rows = page.locator('.asset-moves tbody tr')
      await expect(rows).toHaveCount(25)
      await expect(page.getByText('Showing 1–25 of 26 items', { exact: true })).toBeVisible()
      await expect(page.locator('.asset-moves table')).toHaveClass(/marketplace-table--compact/)
      const height = await rows
        .first()
        .evaluate((element) => element.getBoundingClientRect().height)
      expect(height).toBeLessThanOrEqual(48)
      expect(height).toBeGreaterThanOrEqual(40)
      await rows.first().getByRole('checkbox').check()
      await expect(page.getByText('1 item selected · 107 child assets included')).toBeVisible()
      await page.screenshot({ path: info.outputPath('compact-25-rows.png'), fullPage: true })
      await page.getByRole('button', { name: 'Page 2', exact: true }).click()
      await expect(rows).toHaveCount(1)
      await expect(page.getByText('Showing 26–26 of 26 items', { exact: true })).toBeVisible()
      expect(new URLSearchParams(state.queries.at(-1)).get('offset')).toBe('25')
      expect(new URLSearchParams(state.queries.at(-1)).get('limit')).toBe('25')
      await page.getByRole('button', { name: 'Page 1', exact: true }).click()
      await expect(rows).toHaveCount(25)
      await expect(rows.first().getByRole('checkbox')).toBeChecked()
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
    })
  }

for (const width of [390, 1440])
  for (const theme of ['light', 'dark']) {
    test(`${width} ${theme}: selected catalog and two schemas remain three visible selections`, async ({
      page,
    }, info) => {
      // Reproduce the reported Catalog/Schema overlap with a real one-root server preview response.
      await page.setViewportSize({ width, height: width === 390 ? 844 : 1080 })
      await page.addInitScript(
        (value) => localStorage.setItem('marketplace-appearance', value),
        theme,
      )
      const state = await fixture(page)
      state.overlapping = true
      state.inventory = [
        {
          ...items[0],
          source_system_id: 2,
          source_system_name: 'Customer Analytics',
          name: 'customer_analytics',
          catalog: 'customer_analytics',
          child_count: 352,
        },
        { ...items[1], catalog: 'customer_analytics' },
        { ...items[2], catalog: 'customer_analytics', name: 'gold_marketing', child_count: 112 },
      ]
      await page.goto('/#admin/technical-metadata/move-assets')
      await page.getByLabel('Select all items on this page', { exact: true }).check()
      await expect(page.locator('tbody input:checked')).toHaveCount(3)
      await expect(
        page.getByText('3 items selected · 350 child assets included', { exact: true }),
      ).toBeVisible()
      await page.getByRole('button', { name: 'Move to source system', exact: true }).click()
      const dialog = page.getByRole('dialog')
      await expect(dialog).toContainText('Move 3 selected items and all 350 child assets')
      await expect(dialog.locator('.asset-moves__summary li')).toHaveCount(3)
      for (const item of state.inventory)
        await expect(
          dialog.locator('.asset-moves__summary').getByText(item.name, { exact: true }),
        ).toBeVisible()
      await page.screenshot({ path: info.outputPath('overlapping-selection.png') })
      await dialog.getByRole('combobox', { name: 'Destination source system', exact: true }).click()
      await page.getByRole('option', { name: 'Enterprise Data Platform', exact: true }).click()
      await dialog.getByRole('button', { name: 'Validate', exact: true }).click()
      await dialog.getByRole('button', { name: 'Move assets', exact: true }).click()
      await expect.poll(() => state.writes.length).toBe(1)
      expect(state.writes[0].asset_ids).toEqual([1])
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
    })
  }

for (const width of [390, 1440])
  for (const theme of ['light', 'dark']) {
    test(`${width} ${theme}: Validate displays catalog conflicts and blocks Move assets`, async ({
      page,
    }, info) => {
      // The conflict is shown in the actual dialog, alongside the destination and disabled write action.
      await page.setViewportSize({ width, height: width === 390 ? 844 : 1080 })
      await page.addInitScript(
        (value) => localStorage.setItem('marketplace-appearance', value),
        theme,
      )
      const state = await fixture(page)
      state.inventory = [
        {
          ...items[0],
          name: 'customer_analytics',
          catalog: 'customer_analytics',
          source_system_id: 2,
          source_system_name: 'Customer Analytics',
          child_count: 352,
        },
      ]
      state.nameConflict = true
      await page.goto('/#admin/technical-metadata/move-assets')
      await page.getByLabel('Select all items on this page', { exact: true }).check()
      await page.getByRole('button', { name: 'Move to source system', exact: true }).click()
      const dialog = page.getByRole('dialog')
      const move = dialog.getByRole('button', { name: 'Move assets', exact: true })
      const validate = dialog.getByRole('button', { name: 'Validate', exact: true })
      await expect(move).toBeDisabled()
      await expect(validate).toBeDisabled()
      await dialog.getByRole('combobox', { name: 'Destination source system', exact: true }).click()
      await page.getByRole('option', { name: 'Enterprise Data Platform', exact: true }).click()
      await expect(move).toBeDisabled()
      await validate.click()
      await expect(dialog.getByRole('alert')).toContainText(
        'Catalog "customer_analytics" already exists in "Enterprise Data Platform".',
      )
      await expect(move).toBeDisabled()
      expect(state.writes).toHaveLength(0)
      await dialog.screenshot({ path: info.outputPath('validation-conflict-dialog.png') })
      await page.screenshot({ path: info.outputPath('validation-conflict-page.png') })
      state.nameConflict = false
      await validate.click()
      await expect(dialog.getByRole('status')).toContainText('Validation passed')
      await expect(move).toBeEnabled()
      await dialog.getByRole('combobox', { name: 'Destination source system', exact: true }).click()
      await page.getByRole('option', { name: 'Enterprise Unity Catalog', exact: true }).click()
      await expect(move).toBeDisabled()
      await expect(dialog.locator('.asset-moves__validation-success')).toHaveCount(0)
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
    })
  }

for (const width of [390, 1440]) {
  for (const role of ['anonymous', 'guest', 'central_data_steward', 'admin']) {
    test(`${width}: only signed-in administrators can access asset moves (${role})`, async ({
      page,
    }, info) => {
      // Direct navigation must remain denied even when mocked resource capabilities grant editing.
      await page.setViewportSize({ width, height: 1000 })
      await page.addInitScript(() => localStorage.setItem('marketplace-appearance', 'light'))
      const state = await fixture(page, role)
      await page.goto('/#admin/technical-metadata/source-systems')
      await expect(
        page.getByRole('heading', {
          name: role === 'anonymous' ? 'Source Systems' : 'Metadata Configuration',
          exact: true,
        }),
      ).toBeVisible()
      const link = page.locator('a[href="#admin/technical-metadata/move-assets"]')
      await expect(link).toHaveCount(role === 'admin' ? 1 : 0)
      await page.goto('/#admin/technical-metadata/move-assets')
      if (role === 'admin') {
        await expect(page.getByRole('heading', { name: 'Move assets', exact: true })).toBeVisible()
        await page.locator('tbody input[type=checkbox]').first().check()
        await expect(page.getByRole('button', { name: 'Move to source system' })).toBeEnabled()
        expect(state.moveRequests.length).toBeGreaterThan(0)
      } else {
        await expect(
          page.getByRole('heading', {
            name: role === 'anonymous' ? 'Sign in to continue' : 'Access denied',
            exact: true,
          }),
        ).toBeVisible()
        await expect(page.getByRole('button', { name: 'Move to source system' })).toHaveCount(0)
        expect(state.moveRequests).toEqual([])
      }
      await page.screenshot({
        path: info.outputPath(`access-${role}-${width}.png`),
        fullPage: true,
      })
    })
  }
}
