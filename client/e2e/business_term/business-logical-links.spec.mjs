import { test, expect } from '../fixtures/browser.mjs'
import { uxCatalogue } from '../fixtures/ux-regression.mjs'

async function catalogue(page, attribute = false) {
  // Stable business identities and stateful canonical links exercise the real edit pages with deterministic API responses.
  await uxCatalogue(page)
  const term = {
    id: attribute ? 102 : 101,
    kind: attribute ? 'business_attribute' : 'business_object',
    name: attribute ? 'Customer identifier' : 'Customer',
    definition: attribute
      ? 'A stable identifier that uniquely distinguishes a customer.'
      : 'A person or organisation that receives a product or service.',
    glossary_id: 20,
    parent_id: null,
    status: 'published',
    archived: false,
    current: true,
    version: 1,
    row_version: 1,
    business_term_owner_id: 1,
    published_revision_id: 80,
    working_revision_id: null,
    created_at: '2026-11-01T10:00:00',
    updated_at: '2026-11-08T10:00:00',
  }
  const collection = {
    id: 20,
    name: 'Customer collection',
    description: 'Customer business concepts.',
    domain_id: 10,
    glossary_owner_id: 1,
    status: 'public',
  }
  const models = [
    {
      id: 3,
      name: 'Customer & Party Logical Data Model',
      kind: 'logical_data_model',
      model_id: 3,
      context: 'CUSTOMER_PARTY',
    },
    {
      id: 4,
      name: 'Policy Logical Data Model',
      kind: 'logical_data_model',
      model_id: 4,
      context: 'POLICY',
    },
  ]
  const concepts = [
    {
      id: attribute ? 31 : 11,
      name: term.name,
      kind: attribute ? 'logical_attribute' : 'logical_entity',
      model_id: 3,
      context: attribute
        ? 'Customer & Party Logical Data Model · Customer · CUSTOMER_ID'
        : 'Customer & Party Logical Data Model · CUSTOMER',
    },
    {
      id: attribute ? 32 : 12,
      name: attribute ? 'Policyholder identifier' : 'Policyholder',
      kind: attribute ? 'logical_attribute' : 'logical_entity',
      model_id: 4,
      context: attribute
        ? 'Policy Logical Data Model · Policyholder · POLICYHOLDER_ID'
        : 'Policy Logical Data Model · POLICYHOLDER',
    },
  ]
  const state = {
    version: 'a'.repeat(64),
    model: models[0],
    logical: concepts[0],
    logical_count: 1,
  }
  const control = {
    state,
    writes: [],
    queries: [],
    readFail: false,
    searchFail: false,
    saveFail: false,
    conflict: false,
    hold: null,
    denied: false,
    ambiguous: false,
  }
  await page.route('**/api/**', async (route) => {
    const request = route.request()
    const url = new URL(request.url())
    const path = url.pathname
    if (path === '/api/auth/session')
      return route.fulfill({
        json: {
          id: 1,
          username: 'alex',
          firstname: 'Alex',
          lastname: 'Example',
          email: 'alex@example.test',
          role: 'admin',
          is_disabled: false,
          roles_and_responsibilities: [],
        },
      })
    if (path === '/api/authorization/capabilities')
      return route.fulfill({
        json: {
          edit: !control.denied,
          publish: true,
          archive: true,
          manage_ownership: false,
          manage_relationships: !control.denied,
          contribute: !control.denied,
          resource_type: url.searchParams.get('resource_type'),
        },
      })
    if (path === '/api/glossaries') return route.fulfill({ json: [collection] })
    if (
      path === '/api/glossaries/20/relationship-types' ||
      path === `/api/business-terms/${term.id}/relationships`
    )
      return route.fulfill({ json: [] })
    if (path === `/api/business-terms/${term.id}`) return route.fulfill({ json: term })
    if (path === `/api/business-terms/${term.id}/published`)
      return route.fulfill({
        json: {
          id: 80,
          kind: term.kind,
          business_term_id: term.id,
          revision_number: 1,
          name: term.name,
          definition: term.definition,
          state: 'published',
          properties: [],
        },
      })
    if (path.endsWith(`/business-terms/${term.id}/logical-link/options`)) {
      control.queries.push(Object.fromEntries(url.searchParams))
      if (control.searchFail)
        return route.fulfill({ status: 503, json: { detail: 'Search unavailable' } })
      let options =
        url.searchParams.get('layer') === 'model'
          ? models
          : concepts.filter(
              (item) =>
                !url.searchParams.get('model_id') ||
                String(item.model_id) === url.searchParams.get('model_id'),
            )
      const search = (url.searchParams.get('search') ?? '').toLowerCase()
      options = options.filter((item) => item.name.toLowerCase().includes(search))
      return route.fulfill({ json: options })
    }
    if (path === `/api/business-terms/${term.id}/logical-link`) {
      if (control.hold) await control.hold
      if (request.method() === 'PUT') {
        const data = request.postDataJSON()
        control.writes.push(data)
        if (control.conflict)
          return route.fulfill({
            status: 409,
            json: {
              detail: 'This logical representation changed. Reload the links before saving.',
            },
          })
        if (control.saveFail)
          return route.fulfill({
            status: 503,
            json: { detail: 'Saving unavailable. Your selection is kept.' },
          })
        state.logical = concepts.find((item) => item.id === data.logical_concept_id) ?? null
        state.model = models.find((item) => item.id === state.logical?.model_id) ?? null
        state.logical_count = state.logical ? 1 : 0
        state.version = 'b'.repeat(64)
      } else if (control.readFail)
        return route.fulfill({ status: 503, json: { detail: 'Logical links unavailable' } })
      return route.fulfill({
        json: control.ambiguous
          ? { ...state, logical: null, model: null, logical_count: 2 }
          : state,
      })
    }
    return route.fallback()
  })
  return { ...control, control, term }
}

for (const [width, height] of [
  [1440, 1000],
  [1920, 1080],
  [768, 1024],
  [390, 844],
])
  for (const theme of ['light', 'dark']) {
    test(`business logical representation ${width}px ${theme}`, async ({ page }, testInfo) => {
      // Both business levels retain the editor frame, scoped search, single selection and independent relationship save.
      const errors = []
      page.on('pageerror', (error) => errors.push(error.message))
      await page.setViewportSize({ width, height })
      for (const attribute of [false, true]) {
        const { control, term } = await catalogue(page, attribute)
        await page.goto(`/#business-terms/${term.id}/edit`)
        await page.evaluate((value) => localStorage.setItem('marketplace-appearance', value), theme)
        await page.reload()
        await expect(
          page.getByRole('heading', {
            level: 1,
            name: attribute ? 'Edit business attribute' : 'Edit business object',
          }),
        ).toBeVisible()
        const form = page.getByRole('form', { name: 'Edit logical representation' })
        const label = attribute ? 'Logical Attribute' : 'Logical Entity'
        await expect(form.getByRole('combobox')).toHaveCount(2)
        await expect(
          form.getByRole('combobox', { name: 'Logical Data Model scope', exact: true }),
        ).toContainText('Customer & Party Logical Data Model')
        await expect(form.getByRole('combobox', { name: label, exact: true })).toContainText(
          term.name,
        )
        await expect(
          form.getByRole('button', { name: 'Save logical link', exact: true }),
        ).toBeDisabled()
        await page.getByRole('heading', { level: 1 }).click()
        await page.screenshot({
          path: testInfo.outputPath(
            `${attribute ? 'attribute' : 'object'}-logical-${width}-${theme}.png`,
          ),
          fullPage: true,
        })
        await form.getByRole('combobox', { name: 'Logical Data Model scope', exact: true }).click()
        await page.getByPlaceholder('Search logical data models...').fill('Policy')
        await page.getByRole('option', { name: /Policy Logical Data Model/ }).click()
        await expect(form.getByRole('combobox', { name: label, exact: true })).toContainText(
          'Choose a logical representation',
        )
        await expect(
          form.getByRole('button', { name: 'Save logical link', exact: true }),
        ).toBeDisabled()
        await form.getByRole('combobox', { name: label, exact: true }).click()
        await expect(page.getByRole('option', { name: /Customer & Party/ })).toHaveCount(0)
        await page.getByRole('option', { name: /Policyholder/ }).click()
        await form.getByRole('button', { name: 'Save logical link', exact: true }).click()
        await expect(form.getByRole('status')).toContainText('Logical representation saved')
        expect(control.writes.at(-1)).toEqual({
          version: 'a'.repeat(64),
          logical_concept_id: attribute ? 32 : 12,
          logical_model_id: 4,
        })
        expect(
          control.queries.some((item) => item.layer === 'logical' && item.model_id === '4'),
        ).toBe(true)
        await page.reload()
        await expect(form.getByRole('combobox', { name: label, exact: true })).toContainText(
          'Policyholder',
        )
        await form.getByRole('combobox', { name: label, exact: true }).click()
        await page.getByRole('option', { name: 'No link', exact: true }).click()
        await form.getByRole('button', { name: 'Save logical link', exact: true }).click()
        await expect(form.getByRole('status')).toContainText('Logical representation saved')
        expect(control.writes.at(-1).logical_concept_id).toBeNull()
        expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
          true,
        )
        await page.unroute('**/api/**')
      }
      expect(errors).toEqual([])
    })
  }

test('business logical links recover from loading, failures, conflicts and ambiguous mappings', async ({
  page,
}, testInfo) => {
  // Recovery retains drafts and requires deliberate conflict reload before another write.
  const { control, term } = await catalogue(page)
  let release
  control.hold = new Promise((resolve) => {
    release = resolve
  })
  await page.goto(`/#business-terms/${term.id}/edit`)
  await expect(page.getByText('Loading logical representation…')).toBeVisible()
  release()
  control.hold = null
  const form = page.getByRole('form', { name: 'Edit logical representation' })
  await expect(form).toBeVisible()
  control.readFail = true
  await page.reload()
  await expect(page.getByText('Logical links unavailable', { exact: true })).toBeVisible()
  control.readFail = false
  await page.getByRole('button', { name: 'Retry logical links' }).click()
  await form.getByRole('combobox', { name: 'Logical Entity', exact: true }).click()
  await page.getByRole('option', { name: 'No link', exact: true }).click()
  control.saveFail = true
  await form.getByRole('button', { name: 'Save logical link', exact: true }).click()
  await expect(form.getByRole('alert')).toContainText('Saving unavailable')
  await expect(form.getByRole('combobox', { name: 'Logical Entity', exact: true })).toContainText(
    'No link',
  )
  control.saveFail = false
  control.conflict = true
  await form.getByRole('button', { name: 'Save logical link', exact: true }).click()
  await expect(form.getByRole('button', { name: 'Save logical link', exact: true })).toBeDisabled()
  await page.screenshot({
    path: testInfo.outputPath('business-logical-conflict.png'),
    fullPage: true,
  })
  control.conflict = false
  await form.getByRole('button', { name: 'Reload logical links' }).click()
  await page.getByRole('button', { name: 'Discard changes', exact: true }).click()
  await expect(form.getByRole('combobox', { name: 'Logical Entity', exact: true })).toContainText(
    'Customer',
  )
  control.searchFail = true
  await form.getByRole('combobox', { name: 'Logical Data Model scope', exact: true }).click()
  await expect(
    page
      .getByRole('alert')
      .filter({ hasText: 'Options could not be loaded. Your search is kept.' }),
  ).toBeVisible()
  control.searchFail = false
  await page.getByRole('button', { name: /Retry/ }).click()
  await page.getByRole('option', { name: /Policy Logical Data Model/ }).click()
  await page.getByRole('button', { name: 'Cancel', exact: true }).click()
  await expect(page.getByRole('dialog', { name: 'Discard unsaved changes?' })).toBeVisible()
  await page.getByRole('button', { name: 'Continue editing', exact: true }).click()
  control.ambiguous = true
  await page.reload()
  await expect(form).toContainText('2 current links')
  await expect(form.getByRole('button', { name: 'Save logical link', exact: true })).toBeDisabled()
  await form.getByRole('combobox', { name: 'Logical Entity', exact: true }).click()
  await page.getByRole('option', { name: 'No link', exact: true }).click()
  await expect(form.getByRole('button', { name: 'Save logical link', exact: true })).toBeEnabled()
  control.denied = true
  await page.reload()
  await expect(form).toHaveCount(0)
})
