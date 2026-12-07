import { readFile } from 'node:fs/promises'
import { test, expect } from '../fixtures/browser.mjs'
import { uxCatalogue } from '../fixtures/ux-regression.mjs'

const records = JSON.parse(
  await readFile(new URL('../fixtures/logical-detail-responses.json', import.meta.url), 'utf8'),
)
async function catalogue(page) {
  // Selection responses are stateful so saved detail pages prove the editor's real navigation behavior.
  await uxCatalogue(page)
  const selection = Object.fromEntries(
    ['entity', 'attribute'].map((kind) => [
      kind,
      {
        row_version: 4,
        business: records[kind].business_mappings.items[0],
        physical: records[kind].physical_mappings.items[0],
        business_count: 1,
        physical_count: 1,
      },
    ]),
  )
  const state = {
    selection,
    writes: [],
    queries: [],
    conflict: false,
    fail: false,
    hold: null,
    denied: false,
    empty: false,
    legacy: false,
    readHold: null,
    loadFail: false,
    importedDefinition: null,
  }
  await page.route(
    /\/api\/logical-data-models\/3\/(entities\/11|attributes\/31)/,
    async (route) => {
      const url = new URL(route.request().url())
      const kind = url.pathname.includes('/entities/') ? 'entity' : 'attribute'
      const current = selection[kind]
      state.queries.push(Object.fromEntries(url.searchParams))
      if (url.pathname.endsWith('/options')) {
        if (state.fail)
          return route.fulfill({ status: 503, json: { detail: 'Search unavailable' } })
        let items =
          url.searchParams.get('layer') === 'business'
            ? [
                current.business,
                {
                  id: kind === 'entity' ? 103 : 104,
                  name: kind === 'entity' ? 'Policyholder' : 'Policyholder identifier',
                  kind: kind === 'entity' ? 'business_object' : 'business_attribute',
                  context: 'Policy collection',
                  qualified_name: null,
                },
              ]
            : [
                current.physical,
                {
                  id: kind === 'entity' ? 403 : 404,
                  name: kind === 'entity' ? 'customer_archive' : 'customer_reference',
                  kind: kind === 'entity' ? 'table' : 'column',
                  context: 'Warehouse',
                  qualified_name:
                    kind === 'entity'
                      ? 'warehouse.customer_archive'
                      : 'warehouse.customer.customer_reference',
                },
              ]
        const layer = url.searchParams.get('layer')
        if (layer === 'collection')
          items = [
            {
              id: 701,
              name: 'Customer collection',
              kind: 'collection',
              context: null,
              qualified_name: null,
            },
            {
              id: 702,
              name: 'Policy collection',
              kind: 'collection',
              context: null,
              qualified_name: null,
            },
          ]
        else if (layer === 'business' && url.searchParams.get('collection_id'))
          items = items.filter(
            (item) =>
              item.id ===
              (url.searchParams.get('collection_id') === '701'
                ? kind === 'entity'
                  ? 101
                  : 102
                : kind === 'entity'
                  ? 103
                  : 104),
          )
        else if (layer === 'database')
          items = [
            {
              id: 501,
              name: 'CRM database',
              kind: 'database',
              context: 'CRM',
              qualified_name: 'crm',
            },
            {
              id: 502,
              name: 'Warehouse database',
              kind: 'database',
              context: 'Warehouse',
              qualified_name: 'warehouse',
            },
          ]
        else if (layer === 'schema')
          items = [
            { id: 601, name: 'core', kind: 'schema', context: 'CRM', qualified_name: 'crm.core' },
            {
              id: 602,
              name: 'curated',
              kind: 'schema',
              context: 'Warehouse',
              qualified_name: 'warehouse.curated',
            },
          ].filter(
            (item) =>
              !url.searchParams.get('database_id') ||
              item.id === (url.searchParams.get('database_id') === '501' ? 601 : 602),
          )
        else if (
          layer === 'physical' &&
          (url.searchParams.get('database_id') || url.searchParams.get('schema_id'))
        ) {
          const warehouse =
            url.searchParams.get('database_id') === '502' ||
            url.searchParams.get('schema_id') === '602'
          items = items.filter(
            (item) =>
              item && (warehouse ? [403, 404].includes(item.id) : [401, 402].includes(item.id)),
          )
        }
        const search = (url.searchParams.get('search') || '').toLowerCase()
        return route.fulfill({
          json: state.empty
            ? []
            : items
                .filter(Boolean)
                .filter((item) =>
                  `${item.name} ${item.qualified_name}`.toLowerCase().includes(search),
                ),
        })
      }
      if (url.pathname.endsWith('/links')) {
        if (route.request().method() === 'GET') {
          if (state.readHold) await state.readHold
          if (state.loadFail) return route.fulfill({ status: 503, json: { detail: 'Unavailable' } })
        }
        if (route.request().method() === 'PUT') {
          const payload = route.request().postDataJSON()
          state.writes.push(payload)
          if (state.hold) await state.hold
          if (state.conflict)
            return route.fulfill({
              status: 409,
              json: { detail: 'This logical concept changed. Reload the editor before saving.' },
            })
          if (state.fail)
            return route.fulfill({
              status: 503,
              json: { detail: 'Saving unavailable. Your selections are kept.' },
            })
          if (payload.business_term_id !== current.business?.id)
            current.business =
              payload.business_term_id == null
                ? null
                : {
                    id: payload.business_term_id,
                    name: kind === 'entity' ? 'Policyholder' : 'Policyholder identifier',
                    kind: kind === 'entity' ? 'business_object' : 'business_attribute',
                    context: 'Policy collection',
                    qualified_name: null,
                  }
          if (payload.asset_id !== current.physical?.id)
            current.physical =
              payload.asset_id == null
                ? null
                : {
                    id: payload.asset_id,
                    name: kind === 'entity' ? 'customer_archive' : 'customer_reference',
                    kind: kind === 'entity' ? 'table' : 'column',
                    context: 'Warehouse',
                    qualified_name: 'warehouse.customer',
                  }
          current.business_count = current.business ? 1 : 0
          current.physical_count = current.physical ? 1 : 0
          current.row_version++
        }
        return route.fulfill({
          json: state.legacy ? { ...current, business: null, business_count: 2 } : current,
        })
      }
      const body = structuredClone(records[kind])
      body.can_edit_links = !state.denied
      if (state.importedDefinition) body.definition = state.importedDefinition
      body.business_mappings = {
        ...body.business_mappings,
        items: current.business ? [{ ...current.business, mapping_type: 'UNSPECIFIED' }] : [],
        total: current.business ? 1 : 0,
      }
      body.physical_mappings = {
        ...body.physical_mappings,
        items: current.physical ? [{ ...current.physical, mapping_type: 'UNSPECIFIED' }] : [],
        total: current.physical ? 1 : 0,
      }
      return route.fulfill({ json: body })
    },
  )
  await page.route('**/api/logical-entities/11/attributes?**', (route) =>
    route.fulfill({ json: records.attributes }),
  )
  return state
}
for (const [width, height] of [
  [1440, 1000],
  [1920, 1080],
  [768, 1024],
  [390, 844],
])
  for (const theme of ['light', 'dark']) {
    test(`logical link editing ${width}px ${theme}`, async ({ page }, testInfo) => {
      // Check the reused hero, readonly imported content and two single selectors across every layout mode.
      const state = await catalogue(page)
      const errors = []
      page.on('pageerror', (e) => errors.push(e.message))
      await page.setViewportSize({ width, height })
      for (const kind of ['entity', 'attribute']) {
        const segment = kind === 'entity' ? 'entities/11' : 'attributes/31'
        await page.goto(`/#logical-data-models/3/${segment}`)
        await page.evaluate((value) => (document.documentElement.dataset.theme = value), theme)
        const editLink = page.getByRole('link', { name: 'Edit links', exact: true })
        // Header navigation actions keep the same filled surface as standard buttons.
        await expect(editLink).toBeVisible()
        const standardBackground = await editLink.evaluate((element) => {
          const reference = document.createElement('button')
          reference.className = 'button button-secondary'
          element.parentElement.append(reference)
          const background = getComputedStyle(reference).backgroundColor
          reference.remove()
          return background
        })
        await expect(editLink).toHaveCSS('background-color', standardBackground)
        if (theme === 'light')
          await expect(editLink).toHaveCSS('background-color', 'rgb(255, 255, 255)')
        await page.keyboard.press('Tab')
        await editLink.focus()
        await expect(editLink).toBeFocused()
        await expect(editLink).toHaveCSS('outline-style', 'solid')
        await page.screenshot({
          path: testInfo.outputPath(`${kind}-header-${width}-${theme}.png`),
        })
        await editLink.hover()
        await expect(editLink).not.toHaveCSS('background-color', 'rgba(0, 0, 0, 0)')
        await expect(editLink).toHaveCSS('text-decoration-line', 'none')
        await editLink.click()
        await expect(page).toHaveURL(new RegExp(`${segment}/edit$`))
        const form = page.getByRole('form', { name: 'Edit layer links' })
        await expect(form.getByRole('combobox')).toHaveCount(5)
        await expect(form.getByRole('button', { name: 'Save links', exact: true })).toBeDisabled()
        await expect(page.getByRole('region', { name: 'Definition', exact: true })).toContainText(
          records[kind].definition,
        )
        if (kind === 'attribute') {
          const properties = page.getByRole('region', { name: 'Attribute properties' })
          await expect(properties.locator('input,textarea,select,[role="combobox"]')).toHaveCount(0)
          await expect(properties).toContainText('VARCHAR')
        }
        expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
          true,
        )
        await page.screenshot({
          path: testInfo.outputPath(`${kind}-edit-${width}-${theme}.png`),
          fullPage: true,
        })
        const business = form.getByRole('combobox', {
          name: kind === 'entity' ? 'Business Object' : 'Business Attribute',
          exact: true,
        })
        await business.focus()
        await page.keyboard.press('Enter')
        await expect(page.getByRole('listbox')).toBeVisible()
        await page.getByPlaceholder('Search options...').fill('Policyholder')
        await page
          .getByRole('option', {
            name: new RegExp(kind === 'entity' ? 'Policyholder' : 'Policyholder identifier'),
          })
          .click()
        const physical = form.getByRole('combobox', {
          name: kind === 'entity' ? 'Table Asset' : 'Column Asset',
          exact: true,
        })
        await physical.click()
        await page.getByRole('option', { name: 'No link', exact: true }).click()
        await expect(form.getByRole('button', { name: 'Save links', exact: true })).toBeEnabled()
        await form.getByRole('button', { name: 'Save links', exact: true }).click()
        await expect(page).toHaveURL(new RegExp(`${segment}$`))
        expect(state.writes.at(-1)).toEqual({
          row_version: 4,
          business_term_id: kind === 'entity' ? 103 : 104,
          asset_id: null,
        })
        await expect(
          page.getByRole('region', { name: 'Physical implementations', exact: true }),
        ).toContainText('No active physical implementations recorded.')
        await expect(page.getByRole('region', { name: 'Definition', exact: true })).toContainText(
          records[kind].definition,
        )
      }
      expect(errors).toEqual([])
    })
  }
test('link conflicts, cancel protection, legacy ambiguity and saving state', async ({
  page,
}, testInfo) => {
  // Retain the draft through failed saves, then use the established discard dialog when leaving it.
  const state = await catalogue(page)
  state.legacy = true
  await page.goto('/#logical-data-models/3/entities/11/edit')
  const form = page.getByRole('form', { name: 'Edit layer links' })
  await expect(page.getByText('2 current links. Choose one or No link to continue.')).toBeVisible()
  await expect(form.getByRole('button', { name: 'Save links', exact: true })).toBeDisabled()
  await form.getByRole('combobox', { name: 'Business Object', exact: true }).click()
  await page.getByRole('option', { name: 'No link', exact: true }).click()
  state.conflict = true
  await form.getByRole('button', { name: 'Save links', exact: true }).click()
  await expect(page.getByRole('alert').filter({ hasText: 'changed' })).toBeVisible()
  await expect(form.getByRole('combobox', { name: 'Business Object', exact: true })).toContainText(
    'No link',
  )
  await page.screenshot({ path: testInfo.outputPath('conflict.png'), fullPage: true })
  await form.getByRole('button', { name: 'Cancel', exact: true }).click()
  await expect(page.getByRole('dialog', { name: 'Discard unsaved changes?' })).toBeVisible()
  await page.getByRole('button', { name: 'Continue editing', exact: true }).click()
  await expect(form).toBeVisible()
  await form.getByRole('button', { name: 'Cancel', exact: true }).click()
  await page.getByRole('button', { name: 'Discard changes', exact: true }).click()
  await expect(page).toHaveURL(/entities\/11$/)
  state.conflict = false
  state.legacy = false
  await page.getByRole('link', { name: 'Edit links', exact: true }).click()
  await form.getByRole('combobox', { name: 'Business Object', exact: true }).click()
  state.empty = true
  await page.getByPlaceholder('Search options...').fill('missing')
  await expect(page.getByText('No matching business-layer items.')).toBeVisible()
  await page.keyboard.press('Escape')
  state.empty = false
  await form.getByRole('combobox', { name: 'Business Object', exact: true }).click()
  state.fail = true
  await page.getByPlaceholder('Search options...').fill('Policyholder')
  await expect(page.getByText('Options could not be loaded. Your search is kept.')).toBeVisible()
  state.fail = false
  await page.getByRole('button', { name: 'Retry', exact: true }).click()
  await page.getByRole('option', { name: /Policyholder/ }).click()
  state.fail = true
  await form.getByRole('button', { name: 'Save links', exact: true }).click()
  await expect(page.getByRole('alert').filter({ hasText: 'Saving unavailable' })).toBeVisible()
  state.fail = false
  let finish
  state.hold = new Promise((resolve) => {
    finish = resolve
  })
  await form.getByRole('button', { name: 'Save links', exact: true }).click()
  await expect(form.getByRole('button', { name: 'Saving…', exact: true })).toBeDisabled()
  await expect(form.getByRole('button', { name: 'Cancel', exact: true })).toBeDisabled()
  await expect(form.getByRole('combobox').first()).toBeDisabled()
  finish()
  await expect(page).toHaveURL(/entities\/11$/)
  state.denied = true
  await page.goto('/#logical-data-models/3/entities/11/edit')
  await expect(
    page.getByText('You do not have permission to edit links in this Logical Data Model.'),
  ).toBeVisible()
  await expect(page.getByRole('form', { name: 'Edit layer links' })).toHaveCount(0)
})

test('link editor loading, read recovery and full conflict reload', async ({ page }, testInfo) => {
  // A refreshed editor must show newly imported metadata alongside its new concurrency version.
  const state = await catalogue(page)
  let release
  state.readHold = new Promise((resolve) => {
    release = resolve
  })
  await page.goto('/#logical-data-models/3/entities/11/edit')
  await expect(page.getByText('Loading current links…')).toBeVisible()
  await page.screenshot({ path: testInfo.outputPath('editor-loading.png'), fullPage: true })
  release()
  state.readHold = null
  const form = page.getByRole('form', { name: 'Edit layer links' })
  await expect(form).toBeVisible()
  state.loadFail = true
  await page.reload()
  await expect(
    page.getByText('The current links could not be loaded. Please try again.'),
  ).toBeVisible()
  await page.screenshot({ path: testInfo.outputPath('editor-read-error.png'), fullPage: true })
  state.loadFail = false
  await page.getByRole('button', { name: 'Retry links', exact: true }).click()
  await expect(form).toBeVisible()
  await form.getByRole('combobox', { name: 'Business Object', exact: true }).click()
  await page.getByRole('option', { name: /Policyholder/ }).click()
  state.conflict = true
  await form.getByRole('button', { name: 'Save links', exact: true }).click()
  await expect(page.getByRole('button', { name: 'Reload page', exact: true })).toBeVisible()
  state.importedDefinition = 'A newer definition published by a subsequent import.'
  state.selection.entity.row_version++
  state.conflict = false
  await page.getByRole('button', { name: 'Reload page', exact: true }).click()
  await page.getByRole('button', { name: 'Discard changes', exact: true }).click()
  await expect(page.getByRole('region', { name: 'Definition', exact: true })).toContainText(
    state.importedDefinition,
  )
  await expect(form.getByRole('button', { name: 'Save links', exact: true })).toBeDisabled()
})

for (const kind of ['entity', 'attribute'])
  for (const width of [390, 1440]) {
    test(`physical scope filters and target reset for ${kind} at ${width}px`, async ({
      page,
    }, testInfo) => {
      // Scope selections narrow the physical search and never become additional linked Assets.
      await page.setViewportSize({ width, height: 1000 })
      const state = await catalogue(page)
      const segment = kind === 'entity' ? 'entities/11' : 'attributes/31'
      const label = kind === 'entity' ? 'Table Asset' : 'Column Asset'
      await page.goto(`/#logical-data-models/3/${segment}/edit`)
      const form = page.getByRole('form', { name: 'Edit layer links' })
      await form.getByRole('combobox', { name: 'Database scope', exact: true }).click()
      await page.getByPlaceholder('Search databases...').fill('CRM')
      await page.getByRole('option', { name: /CRM database/ }).click()
      await expect(form.getByRole('button', { name: 'Save links', exact: true })).toBeDisabled()
      await form.getByRole('combobox', { name: 'Schema scope', exact: true }).click()
      await page.getByRole('option', { name: /crm.core/ }).click()
      await form.getByRole('combobox', { name: label, exact: true }).click()
      await expect(
        page.getByRole('option', { name: kind === 'entity' ? /customer_master/ : /customer_id/ }),
      ).toBeVisible()
      await expect(
        page.getByRole('option', {
          name: kind === 'entity' ? /customer_archive/ : /customer_reference/,
        }),
      ).toHaveCount(0)
      await page
        .getByRole('option', { name: kind === 'entity' ? /customer_master/ : /customer_id/ })
        .click()
      await page.screenshot({
        path: testInfo.outputPath(`${kind}-scope-${width}.png`),
        fullPage: true,
      })
      await form.getByRole('combobox', { name: 'Database scope', exact: true }).click()
      await page.getByRole('option', { name: /Warehouse database/ }).click()
      await expect(form.getByRole('combobox', { name: 'Schema scope', exact: true })).toContainText(
        'All schemas',
      )
      await expect(form.getByRole('combobox', { name: label, exact: true })).toContainText(
        'Choose a physical-layer link',
      )
      // Clearing Database still permits a Schema-only search and a scoped save.
      await form.getByRole('combobox', { name: 'Database scope', exact: true }).click()
      await page.getByRole('option', { name: 'All databases', exact: true }).click()
      await form.getByRole('combobox', { name: 'Schema scope', exact: true }).click()
      await page.getByPlaceholder('Search schemas...').fill('curated')
      await page.getByRole('option', { name: /warehouse.curated/ }).click()
      await form.getByRole('combobox', { name: label, exact: true }).click()
      await page
        .getByRole('option', {
          name: kind === 'entity' ? /customer_archive/ : /customer_reference/,
        })
        .click()
      await form.getByRole('button', { name: 'Save links', exact: true }).click()
      await expect(page).toHaveURL(new RegExp(`${segment}$`))
      expect(state.writes.at(-1)).toEqual({
        row_version: 4,
        business_term_id: kind === 'entity' ? 101 : 102,
        asset_id: kind === 'entity' ? 403 : 404,
        schema_id: 602,
      })
      expect(
        state.queries.some(
          (query) =>
            query.layer === 'physical' && query.database_id === '501' && query.schema_id === '601',
        ),
      ).toBe(true)
    })
  }

for (const kind of ['entity', 'attribute'])
  for (const width of [390, 1440]) {
    test(`collection scope filters and target reset for ${kind} at ${width}px`, async ({
      page,
    }, testInfo) => {
      // Collections bound candidate searches at the same business level as the logical concept.
      await page.setViewportSize({ width, height: 1000 })
      const state = await catalogue(page)
      const segment = kind === 'entity' ? 'entities/11' : 'attributes/31'
      const label = kind === 'entity' ? 'Business Object' : 'Business Attribute'
      await page.goto(`/#logical-data-models/3/${segment}/edit`)
      const form = page.getByRole('form', { name: 'Edit layer links' })
      await form.getByRole('combobox', { name: 'Collection scope', exact: true }).click()
      await page.getByPlaceholder('Search collections...').fill('Customer')
      await page.getByRole('option', { name: 'Customer collection', exact: true }).click()
      await expect(form.getByRole('button', { name: 'Save links', exact: true })).toBeDisabled()
      await form.getByRole('combobox', { name: label, exact: true }).click()
      await expect(page.getByRole('option', { name: /Policyholder/ })).toHaveCount(0)
      await page.getByRole('option', { name: /^Customer/ }).click()
      await page.screenshot({
        path: testInfo.outputPath(`${kind}-collection-${width}.png`),
        fullPage: true,
      })
      await form.getByRole('combobox', { name: 'Collection scope', exact: true }).click()
      await page.getByRole('option', { name: 'Policy collection', exact: true }).click()
      await expect(form.getByRole('combobox', { name: label, exact: true })).toContainText(
        'Choose a business-layer link',
      )
      await expect(form.getByRole('button', { name: 'Save links', exact: true })).toBeDisabled()
      await form.getByRole('combobox', { name: label, exact: true }).click()
      await page.getByRole('option', { name: /Policyholder/ }).click()
      await form.getByRole('button', { name: 'Save links', exact: true }).click()
      await expect(page).toHaveURL(new RegExp(`${segment}$`))
      expect(state.writes.at(-1)).toEqual({
        row_version: 4,
        business_term_id: kind === 'entity' ? 103 : 104,
        asset_id: kind === 'entity' ? 401 : 402,
        collection_id: 702,
      })
      expect(
        state.queries.some((query) => query.layer === 'business' && query.collection_id === '701'),
      ).toBe(true)
    })
  }
