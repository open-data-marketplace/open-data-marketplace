import { expect, test, privateAccessMode } from '../fixtures/browser.mjs'

// Keep product workflow screenshots in the project's task-specific validation evidence.
const evidence = process.env.E2E_ARTIFACT_DIR ?? '../test-results/product-asset-management'

// Deterministic API responses exercise the real editor, native dialogs, and release orchestration.
async function editorFixture(
  page,
  { published = true, canPublish = true, creating = false, longNames = false, dense = false } = {},
) {
  const user = {
    id: 1,
    username: 'alice',
    firstname: 'Alice',
    lastname: 'Example',
    email: 'alice@example.test',
    role: 'admin',
    roles_and_responsibilities: [],
  }
  const domain = { id: 10, name: 'Customer', description: 'Customer data', functional_owner_id: 1 }
  const product = {
    id: 30,
    family_id: 20,
    major_version: 1,
    environment: 'catalog',
    name: 'Customer 360',
    definition: 'Trusted customer data.',
    type: 'subject-oriented',
    status: published ? 'published' : 'build',
    update_frequency: 'daily',
    data_product_owner_id: 1,
    domain_id: 10,
    certification_status: false,
    icon: 'database',
    last_updated: '2026-10-13T10:00:00Z',
    current_published_version: published ? '1.0.0' : null,
  }
  const types = [
    { id: 1, code: 'database', name: 'Database' },
    { id: 2, code: 'schema', name: 'Schema' },
    { id: 4, code: 'table', name: 'Table' },
    { id: 9, code: 'column', name: 'Column' },
  ]
  const assets = [
    { id: 5, name: 'Customer master', asset_type_id: 4 },
    {
      id: 6,
      name: 'Customer transactions',
      asset_type_id: 4,
      assigned_data_product_id: 29,
      membership_allowed: true,
    },
    {
      id: 7,
      name: 'Unrelated family asset',
      asset_type_id: 4,
      assigned_data_product_id: 99,
      membership_allowed: false,
      source_system_id: 11,
      source_system_name: 'Legacy DB',
    },
    { id: 8, name: 'Legacy column', asset_type_id: 9 },
    { id: 12, name: 'Hidden database', asset_type_id: 1 },
    { id: 13, name: 'Hidden schema', asset_type_id: 2 },
    { id: 9, name: 'prd_dw', asset_type_id: 4 },
    { id: 10, name: 'reporting', asset_type_id: 4 },
    ...(longNames ? [{ id: 11, name: 'Customer reporting table', asset_type_id: 4 }] : []),
    ...(dense
      ? Array.from({ length: 10 }, (_, index) => ({
          id: 100 + index,
          name: `finance_table_${index}`,
          asset_type_id: 4,
        }))
      : []),
  ].map((asset) => ({
    display_name: null,
    description: 'Catalogue asset',
    updated_at: '2026-10-13T10:00:00Z',
    status: 'active',
    assigned_data_product_id: null,
    membership_allowed: true,
    source_system_id: 3,
    source_system_name: 'DMO Dap',
    external_qualified_name: `unity_catalog://dmodap/finance/core/${asset.name}`,
    asset_type_name: types.find((type) => type.id === asset.asset_type_id).name,
    ...asset,
    ...(longNames && [9, 10, 11].includes(asset.id)
      ? {
          name: `${asset.name}_extended_customer_reporting_and_regulatory_portfolio_metadata`,
          source_system_name:
            'Customer regulatory reporting and enterprise analytical source system',
        }
      : {}),
  }))
  const linked = new Set([5])
  const writes = []
  const searches = []
  const releases = []
  const validations = []
  await page.route('**/api/**', async (route) => {
    const request = route.request()
    const url = new URL(request.url())
    const path = url.pathname.replace('/api', '')
    let body = []
    if (path === '/auth/session') body = user
    else if (path === '/authorization/capabilities')
      body = { read: true, edit: true, create: true, manage_assets: true, certify: false }
    else if (path === '/authorization/capabilities/domains')
      body = { items: [{ resource_id: 10, capabilities: { create: true } }] }
    else if (path === '/authorization/capabilities/batch') body = { items: [] }
    else if (path === '/data-products/ui-creations' && request.method() === 'POST') {
      const change = request.postDataJSON()
      writes.push({ method: 'CREATE', ...change })
      change.exposed_asset_ids?.forEach((id) => linked.add(id))
      Object.assign(product, change)
      body = product
    } else if (path === '/data-products/30' || path === '/data-products/30/ui-updates') {
      if (request.method() === 'PUT') {
        const change = request.postDataJSON()
        writes.push({ method: 'PUT', ...change })
        Object.assign(product, change)
      }
      body = product
    } else if (path === '/data-products/predecessor-choices')
      body = {
        items: [{ ...product, domain_name: domain.name, proposed_version: '2.0.0' }],
        total: 1,
        offset: 0,
        limit: 20,
      }
    else if (path === '/domains/10') body = domain
    else if (path === '/data-quality/products/30/assessment')
      return route.fulfill({
        status: 404,
        json: { detail: 'No quality assessment in this fixture' },
      })
    else if (path === '/data-products/30/publication-detail')
      body = {
        permissions: { can_publish: canPublish },
        current_release: product.current_published_version
          ? {
              id: 1,
              data_product_id: product.id,
              version: product.current_published_version,
              published_at: product.last_updated,
              publisher: null,
              channel: 'steward_ui',
              provenance: null,
              compatibility: 'not_assessed',
            }
          : null,
        next_major: { available: true, version: '2.0.0' },
        siblings: [],
      }
    else if (path === '/data-products/30/ui-publications/validate') {
      const proposal = request.postDataJSON()
      validations.push(proposal)
      body = {
        valid: true,
        version: proposal.version,
        expected_revision: 'reviewed-revision',
        comparison: { minimum_version_category: 'minor' },
        membership_changes: { claim: [], retain: [5] },
        approval_requirements: { owner_acknowledgement_required: false },
        ready_to_publish: true,
        warnings: [],
        limitations: ['Physical runtime compatibility is not established.'],
      }
    } else if (path === '/data-products/30/ui-publications') {
      const proposal = request.postDataJSON()
      releases.push(proposal)
      proposal.exposed_asset_ids.forEach((id) => linked.add(id))
      Object.assign(product, {
        name: proposal.name,
        definition: proposal.purpose,
        status: 'published',
        current_published_version: proposal.version,
      })
      body = { data_product_id: product.id, version: proposal.version }
    } else if (path === '/domains') body = [domain]
    else if (path === '/users/identities') body = [user]
    else if (path === '/asset-types') body = { items: types, total: types.length }
    else if (path === '/source-systems')
      body = {
        items: [
          { id: 3, name: 'Customer DB' },
          { id: 11, name: 'Legacy DB' },
        ],
        total: 2,
      }
    else if (path === '/data-products/30/assets' && request.method() === 'POST') {
      const { asset_id: id } = request.postDataJSON()
      if (published || id === 7 || id === 8)
        return route.fulfill({ status: 409, json: { detail: 'Membership is protected.' } })
      writes.push({ method: 'POST', id })
      linked.add(id)
      body = { id, asset: assets.find((asset) => asset.id === id) }
    } else if (path.startsWith('/data-products/30/assets/') && request.method() === 'DELETE') {
      if (published)
        return route.fulfill({
          status: 409,
          json: { detail: 'Published membership is protected.' },
        })
      const id = Number(path.split('/').at(-1))
      writes.push({ method: 'DELETE', id })
      linked.delete(id)
      return route.fulfill({ status: 204 })
    } else if (path === '/data-products/30/assets')
      body = {
        items: assets
          .filter((asset) => linked.has(asset.id))
          .map((asset) => ({
            id: asset.id,
            asset,
            asset_type_name: asset.asset_type_name,
            source_system_name: asset.source_system_name,
          })),
        total: linked.size,
        removal_allowed: !published,
        publication_required: published,
        removal_blocked_reason: published
          ? 'Published assets cannot be removed because Data Use Contracts may depend on them.'
          : null,
      }
    else if (
      path === '/data-products/30/available-assets' ||
      path === '/data-products/available-assets'
    ) {
      searches.push(url.searchParams.toString())
      const creating = path === '/data-products/available-assets'
      const available = (asset) =>
        creating
          ? !linked.has(asset.id) && !asset.assigned_data_product_id
          : asset.membership_allowed
      const items = assets.filter(
        (asset) =>
          (path === '/data-products/available-assets' || !linked.has(asset.id)) &&
          (!dense || asset.asset_type_id === 4) &&
          (!url.searchParams.get('search') ||
            asset.external_qualified_name
              .toLowerCase()
              .includes(url.searchParams.get('search').toLowerCase())) &&
          (!url.searchParams.get('asset_type_id') ||
            asset.asset_type_id === Number(url.searchParams.get('asset_type_id'))) &&
          (!url.searchParams.get('source_system_id') ||
            asset.source_system_id === Number(url.searchParams.get('source_system_id'))) &&
          (!url.searchParams.get('available_only') || available(asset)),
      )
      // Include a legacy Column defensively: the UI still must not expose it as selectable.
      body = {
        items: (dense ? items.slice(0, 10) : items).map((asset) => ({
          ...asset,
          membership_allowed: available(asset),
        })),
        total: items.length,
        sources: [
          { id: 3, name: 'DMO Dap', source_type: 'unity_catalog' },
          { id: 11, name: 'Legacy DB', source_type: 'mysql' },
        ],
      }
    }
    await route.fulfill({ json: body })
  })
  await privateAccessMode(page)
  await page.goto(creating ? '/#products/create' : '/#products/30/edit')
  await expect(
    page.getByRole('heading', {
      name: creating ? 'Create a data product' : 'Edit data product',
      exact: true,
    }),
  ).toBeVisible()
  return { writes, searches, releases, validations }
}
async function begin(page) {
  await page.getByRole('button', { name: 'Manage data assets (1)', exact: true }).click()
  await page.getByRole('button', { name: 'Add data assets', exact: true }).click()
  return page.getByRole('dialog', { name: 'Add data assets', exact: true })
}
async function complete(dialog) {
  await dialog.getByRole('button', { name: 'Next', exact: true }).click()
  await dialog.getByRole('button', { name: 'Next', exact: true }).click()
  await dialog
    .getByRole('textbox', { name: 'Why are you adding these assets?' })
    .fill('Extend the Data Product for portfolio reporting.')
  await dialog.getByRole('button', { name: 'Add assets', exact: true }).click()
  await expect(dialog.getByRole('heading', { name: 'Assets added', exact: true })).toBeVisible()
}
for (const width of [1440, 768, 390, 320]) {
  for (const theme of ['light', 'dark']) {
    test(`continuous creation form layout and blue icons at ${width}px in ${theme}`, async ({
      page,
    }) => {
      await page.setViewportSize({ width, height: 1000 })
      const { writes } = await editorFixture(page, { creating: true, longNames: true })
      await page.evaluate((value) => {
        document.documentElement.dataset.theme = value
      }, theme)
      const form = page.locator('#data-product-form')
      await expect(page.locator('.data-product-guide')).toHaveCount(1)
      await expect(form.locator('[role="tablist"], [role="tab"], aside')).toHaveCount(0)
      await expect(form.locator('.asset-manager__prerequisite')).toHaveText(
        'Select a data domain before adding data assets.',
      )
      await expect(form.getByRole('button', { name: 'Add data assets' })).toBeDisabled()
      const guide = page.locator('.data-product-guide')
      const disclosure = guide.getByText('More design guidance', { exact: true })
      const extraTip = guide.getByText('Shield consumers', { exact: false })
      await expect(extraTip).toBeHidden()
      await disclosure.focus()
      await page.keyboard.press('Enter')
      await expect(extraTip).toBeVisible()
      await page.keyboard.press('Enter')
      await expect(extraTip).toBeHidden()
      await expect(page.locator('#data-product-status')).toContainText('Ideation')
      await expect(page.locator('#data-product-name')).toHaveValue('')
      await expect(page.locator('#data-product-definition')).toHaveValue('')
      const independent = page.getByRole('radio', {
        name: 'New independent data product',
        exact: true,
      })
      const successor = page.getByRole('radio', {
        name: 'New major version of an existing data product',
        exact: true,
      })
      await independent.focus()
      await page.keyboard.press('ArrowRight')
      await expect(successor).toBeChecked()
      await expect(successor.locator('..')).toHaveClass(/--selected/)
      await expect(page.locator('#data-product-predecessor')).toBeVisible()
      await page.keyboard.press('ArrowLeft')
      await expect(independent).toBeChecked()
      await expect(independent.locator('..')).toHaveClass(/--selected/)
      await expect(independent.locator('..')).toHaveCSS('outline-style', 'solid')
      // Measure both choices together so focus scrolling cannot move the page between observations.
      const [first, second] = await form
        .locator('.data-product-creation-card')
        .evaluateAll((cards) => cards.map((card) => ({ y: card.getBoundingClientRect().y })))
      expect(width > 700 ? first.y === second.y : second.y > first.y).toBe(true)
      await page.getByRole('button', { name: 'Create data product', exact: true }).click()
      await expect(page.locator('#data-product-name-error')).toHaveText(
        'Enter a data product name.',
      )
      await expect(page.locator('#data-product-definition-error')).toHaveText('Enter a definition.')
      await expect(page.locator('#data-product-name')).toHaveAttribute('aria-invalid', 'true')
      await page.locator('#data-product-name').fill('Long-name asset presentation')
      await expect(page.locator('#data-product-name-error')).toHaveCount(0)
      // Asset discovery is bounded to the selected Product domain before membership can be staged.
      await page.locator('#data-product-domain').click()
      await page.getByRole('option', { name: /^Customer/ }).click()
      await page.getByRole('button', { name: 'Add data assets', exact: true }).click()
      const dialog = page.getByRole('dialog', { name: 'Add data assets', exact: true })
      for (const name of ['prd_dw', 'reporting_extended', 'Customer reporting table'])
        await dialog
          .locator('.asset-choices li')
          .filter({ hasText: name })
          .getByRole('checkbox')
          .check()
      await complete(dialog)
      await dialog.getByRole('button', { name: 'Continue', exact: true }).click()
      await expect(form.locator('.asset-manager__pending')).toHaveText('3 pending')
      const icons = form.locator('tbody .technical-asset-icon')
      await expect(icons).toHaveCount(3)
      const blue = await form
        .locator('.asset-manager__information')
        .evaluate((element) => getComputedStyle(element).color)
      for (const icon of await icons.all()) {
        await expect(icon).toHaveCSS('color', blue)
        await expect(icon).toHaveAttribute('aria-hidden', 'true')
      }
      await expect(form.locator('tbody .technical-asset-icon--table svg')).toHaveCount(3)
      // Basic information fields use the same frame when comparing responsive row alignment.
      const [nameBox, domainBox] = await page
        .locator('#data-product-name, #data-product-domain')
        .evaluateAll((fields) => fields.map((field) => ({ y: field.getBoundingClientRect().y })))
      expect(width > 700 ? nameBox.y === domainBox.y : domainBox.y > nameBox.y).toBe(true)
      expect(
        await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
      ).toBe(true)
      await form.getByRole('heading', { name: '2. Basic information' }).click()
      await form.screenshot({
        path: `${evidence}/create-form-refinement-${width}-${theme}.png`,
      })
      await form.getByRole('button', { name: /^Remove prd_dw/ }).click()
      await expect(form.locator('.asset-manager__pending')).toHaveText('2 pending')
      await form.getByRole('button', { name: /^Remove reporting/ }).click()
      await expect(form.locator('.asset-manager__pending')).toHaveText('1 pending')
      await expect(form.locator('tbody tr')).toHaveCount(1)
      await form.getByRole('button', { name: /^Remove Customer reporting table/ }).click()
      await expect(form.locator('.asset-manager__empty')).toBeVisible()
      await expect(form.locator('.asset-manager__information svg')).toBeVisible()
      expect(writes).toEqual([])
    })
  }
}

test('creation loading, save-disabled and API error states preserve the existing draft', async ({
  page,
}) => {
  // Hold existing reads and writes to inspect their real pending presentation without persistence.
  let releaseDomains
  await editorFixture(page, { creating: true })
  await page.route('**/api/domains?*', async (route) => {
    await new Promise((resolve) => {
      releaseDomains = resolve
    })
    await route.fallback()
  })
  await page.reload()
  await expect(page.locator('.data-product-state[role="status"]')).toContainText(
    'Loading data product choices...',
  )
  releaseDomains()
  await expect(page.locator('#data-product-name')).toBeVisible()
  await page.locator('#data-product-name').fill('Retained draft')
  await page.locator('#data-product-definition').fill('Retained purpose')
  for (const [id, label] of [
    ['data-product-domain', 'Customer'],
    ['data-product-type', 'Subject-oriented'],
    ['data-product-frequency', 'Daily'],
  ]) {
    await page.locator(`#${id}`).click()
    await page.getByRole('option', { name: new RegExp(label, 'i') }).click()
  }
  let releaseSave
  await page.route('**/api/data-products/ui-creations', async (route) => {
    await new Promise((resolve) => {
      releaseSave = resolve
    })
    await route.fulfill({ status: 503, json: { detail: 'Creation temporarily unavailable.' } })
  })
  await page.getByRole('button', { name: 'Create data product', exact: true }).click()
  await expect(page.getByRole('button', { name: 'Creating...' })).toBeDisabled()
  await expect(page.locator('#data-product-form')).toHaveAttribute('aria-busy', 'true')
  await expect(page.locator('#data-product-name')).toBeDisabled()
  await expect(page.getByRole('radio', { name: 'New independent data product' })).toBeDisabled()
  releaseSave()
  await expect(page.getByRole('alert')).toContainText(
    'Data product could not be created. Please try again.',
  )
  await expect(page.locator('#data-product-name')).toHaveValue('Retained draft')
  await expect(page.getByRole('button', { name: 'Create data product', exact: true })).toBeEnabled()
})

for (const width of [1536, 390]) {
  for (const theme of ['light', 'dark']) {
    test(`predecessor name pre-fills the editable product name at ${width}px in ${theme}`, async ({
      page,
    }) => {
      await page.setViewportSize({ width, height: 1024 })
      const { writes } = await editorFixture(page, { creating: true })
      await page.evaluate((value) => {
        document.documentElement.dataset.theme = value
      }, theme)
      const name = page.locator('#data-product-name')
      const definition = page.locator('#data-product-definition')
      await definition.fill('Keep this independently authored purpose.')
      await page
        .getByRole('radio', { name: 'New major version of an existing data product' })
        .check()
      await page.locator('#data-product-predecessor').click()
      await page.getByRole('option', { name: /Customer 360/ }).click()
      await expect(name).toHaveValue('Customer 360')
      await expect(name).toBeEditable()
      await expect(definition).toHaveValue('Keep this independently authored purpose.')
      await expect(page.locator('#data-product-proposed-version')).toHaveValue('2.0.0')
      await page.screenshot({
        path: `${evidence}/predecessor-name-${width}-${theme}.png`,
        fullPage: true,
      })
      await name.fill('Customer reporting')
      await page.getByRole('button', { name: 'Create data product', exact: true }).click()
      await expect.poll(() => writes.length).toBe(1)
      expect(writes[0]).toMatchObject({
        method: 'CREATE',
        predecessor_id: 30,
        exposed_asset_ids: [5],
        name: 'Customer reporting',
        definition: 'Keep this independently authored purpose.',
        status: 'build',
      })
    })
  }
}
for (const width of [1536, 768, 390]) {
  for (const theme of ['light', 'dark']) {
    test(`product controls have subtle focus at ${width}px in ${theme}`, async ({ page }) => {
      await page.setViewportSize({ width, height: 1024 })
      const { writes } = await editorFixture(page, { creating: true, published: false })
      await page.evaluate((value) => {
        document.documentElement.dataset.theme = value
      }, theme)
      // Editing focus must not thicken fields, move their edges, or hide the active control.
      async function expectSubtle(control) {
        await expect(control).toBeEnabled()
        const before = await control.boundingBox()
        await page.keyboard.press('Tab')
        await control.focus()
        await expect(control).toBeFocused()
        await expect(control).toHaveCSS('outline-width', '1px')
        await expect(control).toHaveCSS('outline-style', 'solid')
        await expect(control).toHaveCSS('border-top-width', '1px')
        await expect(control).toHaveCSS('box-shadow', 'none')
        const after = await control.boundingBox()
        expect(after.width).toBe(before.width)
        expect(after.height).toBe(before.height)
      }
      await expectSubtle(page.locator('#data-product-name'))
      await expectSubtle(page.locator('#data-product-definition'))
      await page.locator('#data-product-definition').fill('Review the governed product definition.')
      await page.screenshot({
        path: `${evidence}/product-definition-focus-${width}-${theme}.png`,
        fullPage: true,
      })
      for (const id of [
        'data-product-domain',
        'data-product-type',
        'data-product-status',
        'data-product-frequency',
        'data-product-owner',
      ]) {
        const trigger = page.locator(`#${id}`)
        await expectSubtle(trigger)
        await trigger.press('ArrowDown')
        await expect(trigger).toHaveAttribute('aria-expanded', 'true')
        await expect(trigger).toHaveCSS('outline-width', '1px')
        await expect(trigger).toHaveCSS('box-shadow', 'none')
        await page.keyboard.press('Escape')
        await expect(trigger).toBeFocused()
      }
      await page.getByRole('button', { name: 'Create data product', exact: true }).click()
      const invalid = page.locator('#data-product-domain')
      await invalid.click()
      await expect(invalid).toHaveAttribute('aria-invalid', 'true')
      await expect(invalid).toHaveCSS('outline-width', '1px')
      await expect(invalid).toHaveCSS('box-shadow', 'none')
      await expect
        .poll(() =>
          invalid.evaluate((element) => {
            const style = getComputedStyle(element)
            return style.outlineColor === style.borderTopColor
          }),
        )
        .toBe(true)
      await page.screenshot({
        path: `${evidence}/product-select-focus-${width}-${theme}.png`,
        fullPage: true,
      })
      await page.keyboard.press('Escape')
      // Scope the picker to an authorized domain after checking the empty field's validation state.
      await page.locator('#data-product-domain').click()
      await page.getByRole('option', { name: /^Customer/ }).click()
      const add = page.getByRole('button', { name: 'Add data assets', exact: true })
      await add.focus()
      await expect(add).toHaveCSS('outline-width', '3px')
      await add.click()
      const dialog = page.getByRole('dialog', { name: 'Add data assets', exact: true })
      await expect(dialog.locator('.asset-search')).toHaveCSS('outline-width', '1px')
      for (const label of ['Filter by asset type', 'Filter by source system'])
        await expectSubtle(dialog.getByLabel(label))
      await page.keyboard.press('Escape')
      await expect(add).toBeFocused()
      expect(writes).toEqual([])
    })
  }
}
for (const [name, width, height, theme] of [
  ['desktop-light', 1440, 1000, 'light'],
  ['desktop-dark', 1440, 1000, 'dark'],
  ['mobile-light', 390, 844, 'light'],
  ['mobile-dark', 390, 844, 'dark'],
]) {
  test(`independent product asset selection: ${name}`, async ({ page }) => {
    await page.setViewportSize({ width, height })
    const { writes, searches, releases } = await editorFixture(page, {
      published: false,
      creating: true,
    })
    await page.evaluate((mode) => {
      document.documentElement.dataset.theme = mode
    }, theme)
    await expect(page.getByRole('radio', { name: 'New independent data product' })).toBeChecked()
    const add = page.getByRole('button', { name: 'Add data assets', exact: true })
    await expect(add).toBeVisible()
    // A missing domain never opens catalogue-wide discovery.
    await expect(add).toBeDisabled()
    await page.locator('#data-product-name').fill('Independent reporting')
    await page.locator('#data-product-definition').fill('An independently governed portfolio.')
    for (const [id, label] of [
      ['data-product-domain', 'Customer'],
      ['data-product-type', 'Subject-oriented'],
      ['data-product-frequency', 'Daily'],
    ]) {
      await page.locator(`#${id}`).click()
      await page.getByRole('option', { name: new RegExp(label, 'i') }).click()
    }
    const domainRequests = []
    page.on('request', (request) => {
      const url = new URL(request.url())
      if (url.pathname.endsWith('/data-products/available-assets')) domainRequests.push(url)
    })
    await expect(add).toBeEnabled()
    let discoveryAttempts = 0
    await page.route('**/api/data-products/available-assets?*', (route) =>
      ++discoveryAttempts === 1
        ? route.fulfill({ status: 503, json: { detail: 'Catalogue temporarily unavailable' } })
        : route.fallback(),
    )
    await add.hover()
    await add.click()
    const dialog = page.getByRole('dialog', { name: 'Add data assets', exact: true })
    await expect(dialog.getByRole('searchbox')).toBeFocused()
    await expect(dialog).toContainText('Data assets could not be searched')
    await dialog.getByRole('button', { name: 'Retry', exact: true }).click()
    await expect(dialog.locator('.asset-choices')).toBeVisible()
    expect(domainRequests.length).toBeGreaterThan(0)
    expect(domainRequests.every((url) => url.searchParams.get('domain_id') === '10')).toBe(true)
    await page.keyboard.press('Escape')
    await expect(dialog).toHaveCount(0)
    await expect(add).toBeFocused()
    expect(writes).toEqual([])
    await add.click()
    await dialog.getByLabel('Filter by asset type').selectOption('4')
    const unavailable = dialog
      .locator('.asset-choices li')
      .filter({ hasText: 'Customer transactions' })
    await expect(unavailable.getByRole('checkbox')).toBeDisabled()
    await expect(unavailable.locator('label')).toHaveClass(/is-unavailable/)
    await expect(unavailable).toContainText('Assigned elsewhere')
    await expect(dialog.getByRole('button', { name: 'Next', exact: true })).toBeDisabled()
    await dialog.getByRole('searchbox').fill('transactions')
    await expect(dialog.locator('.asset-choices li')).toHaveCount(1)
    // Use a real pointer click: Playwright's label action waits for its disabled checkbox.
    const nameBox = await unavailable
      .getByText('Customer transactions', { exact: true })
      .boundingBox()
    expect(nameBox).not.toBeNull()
    await page.mouse.click(nameBox.x + nameBox.width / 2, nameBox.y + nameBox.height / 2)
    await expect(dialog).toContainText('0 assets selected')
    await page.screenshot({ path: `${evidence}/allocated-search-${name}.png`, fullPage: true })
    await dialog.getByRole('searchbox').fill('missing-table')
    await expect(dialog).toContainText('No matching assets found')
    await dialog.getByRole('searchbox').fill('')
    await dialog.getByLabel('Filter by asset type').selectOption('')
    for (const asset of ['prd_dw', 'reporting'])
      await dialog
        .locator('.asset-choices li')
        .filter({ hasText: asset })
        .getByRole('checkbox')
        .check()
    await expect(dialog).toContainText('Customer transactions')
    await expect(dialog).toContainText('Unrelated family asset')
    await expect(dialog.locator('input[type="checkbox"]:disabled')).toHaveCount(3)
    await dialog.screenshot({ path: `${evidence}/allocated-assets-${name}.png` })
    await page.screenshot({ path: `${evidence}/independent-find-${name}.png`, fullPage: true })
    await complete(dialog)
    await expect(dialog.getByRole('button', { name: 'Continue', exact: true })).toBeEnabled()
    await dialog.getByRole('button', { name: 'Continue', exact: true }).click()
    await expect(page.locator('.asset-status--pending')).toHaveCount(2)
    await page.getByRole('radio', { name: 'New major version of an existing data product' }).check()
    await expect(add).toBeHidden()
    await page.getByRole('radio', { name: 'New independent data product' }).check()
    await expect(page.locator('.asset-status--pending')).toHaveCount(2)
    await expect(page.locator('#data-product-name')).toHaveValue('Independent reporting')
    expect(writes).toEqual([])
    expect(searches.some((query) => query.includes('asset_type_id=4'))).toBe(true)
    await page.screenshot({ path: `${evidence}/independent-selected-${name}.png`, fullPage: true })
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
    ).toBe(true)
    let creationAttempts = 0
    await page.route('**/api/data-products/ui-creations', (route) =>
      ++creationAttempts === 1
        ? route.fulfill({
            status: 409,
            json: { detail: 'An asset was claimed. Review and retry.' },
          })
        : route.fallback(),
    )
    await page.getByRole('button', { name: 'Create data product', exact: true }).click()
    await expect(page.getByRole('alert')).toContainText('An asset was claimed')
    await expect(page.locator('.asset-status--pending')).toHaveCount(2)
    await page.getByRole('button', { name: 'Create data product', exact: true }).click()
    await expect.poll(() => writes.length).toBe(1)
    expect(writes[0]).toMatchObject({
      method: 'CREATE',
      name: 'Independent reporting',
      exposed_asset_ids: [9, 10],
      status: 'ideation',
    })
    expect(writes[0]).not.toHaveProperty('predecessor_id')
    expect(releases).toEqual([])
  })
}
for (const [name, width, height, theme] of [
  ['desktop-light', 1440, 1000, 'light'],
  ['desktop-dark', 1440, 1000, 'dark'],
  ['tablet-light', 768, 1024, 'light'],
  ['mobile-light', 390, 844, 'light'],
  ['mobile-dark', 390, 844, 'dark'],
]) {
  test(`complete asset release workflow: ${name}`, async ({ page }) => {
    await page.setViewportSize({ width, height })
    const { writes, searches, releases, validations } = await editorFixture(page)
    await page.evaluate((mode) => {
      document.documentElement.dataset.theme = mode
    }, theme)
    await expect(page.locator('.data-product-editor__save')).toBeVisible()
    await expect(page.locator('.data-product-editor__asset-summary')).toContainText(
      '1 data asset is linked',
    )
    await expect(page.getByRole('searchbox', { name: 'Search data assets' })).toHaveCount(0)
    await expect(page.getByRole('button', { name: 'Manage outputs in a publication' })).toHaveCount(
      0,
    )
    await page.locator('#data-product-definition').fill('Unsaved portfolio definition.')
    await page.screenshot({ path: `${evidence}/asset-summary-${name}.png`, fullPage: true })
    await page.getByRole('button', { name: 'Manage data assets (1)', exact: true }).click()
    await expect(page.locator('.asset-manager__linked')).toContainText('Pinned')
    await expect(
      page.locator('.asset-manager__linked').getByRole('button', { name: 'Remove', exact: true }),
    ).toHaveCount(0)
    await expect(page.getByRole('searchbox', { name: 'Search data assets' })).toHaveCount(0)
    await page.screenshot({ path: `${evidence}/asset-linked-${name}.png`, fullPage: true })
    await page.getByRole('button', { name: 'Add data assets', exact: true }).click()
    const dialog = page.getByRole('dialog', { name: 'Add data assets', exact: true })
    const search = dialog.getByRole('searchbox', { name: 'Search data assets' })
    await expect(search).toBeFocused()
    await expect(dialog.getByLabel('Filter by asset type').locator('option')).toHaveText([
      'All asset types',
      'Table',
    ])
    for (const hidden of ['Legacy column', 'Hidden database', 'Hidden schema'])
      await expect(dialog).not.toContainText(hidden)
    await expect(dialog.getByRole('button', { name: 'Next', exact: true })).toBeDisabled()
    for (const query of ['prd_dw', 'reporting', 'Customer transactions']) {
      await search.fill(query)
      const row = dialog.locator('.asset-choices li').filter({ hasText: query })
      await expect(row.locator('.asset-result-type')).toHaveText('Table')
      await row.getByRole('checkbox').check()
    }
    await search.fill('')
    await dialog.getByLabel('Filter by source system').selectOption('11')
    await expect.poll(() => searches.at(-1)).toContain('source_system_id=11')
    await expect(dialog.getByRole('checkbox', { name: 'Unrelated family asset' })).toBeVisible()
    await dialog.getByLabel('Filter by source system').selectOption('')
    await expect(
      dialog
        .locator('.asset-choices li')
        .filter({ hasText: 'Unrelated family asset' })
        .getByRole('checkbox'),
    ).toBeDisabled()
    await expect(dialog).toContainText('3 assets selected')
    expect(writes).toEqual([])
    await page.screenshot({ path: `${evidence}/asset-find-${name}.png`, fullPage: true })
    await dialog.getByRole('button', { name: 'Next', exact: true }).click()
    await expect(dialog.getByRole('heading', { name: '2. Review selection' })).toBeFocused()
    await dialog
      .getByRole('button', { name: 'Remove Customer transactions from selection' })
      .click()
    await expect(dialog).toContainText('2 assets selected')
    await page.screenshot({ path: `${evidence}/asset-review-${name}.png`, fullPage: true })
    await dialog.getByRole('button', { name: 'Back', exact: true }).click()
    await expect(
      dialog.locator('.asset-choices li').filter({ hasText: 'prd_dw' }).getByRole('checkbox'),
    ).toBeChecked()
    await dialog.getByRole('button', { name: 'Next', exact: true }).click()
    await dialog.getByRole('button', { name: 'Next', exact: true }).click()
    await expect(dialog.getByRole('button', { name: 'Add assets', exact: true })).toBeDisabled()
    const motivation =
      'Extend the Data Product with the curated tables required by the new portfolio reporting use case.'
    await dialog.getByRole('textbox', { name: 'Why are you adding these assets?' }).fill(motivation)
    await expect(dialog).toContainText(`${motivation.length} / 500`)
    await page.screenshot({ path: `${evidence}/asset-motivation-${name}.png`, fullPage: true })
    await dialog.getByRole('button', { name: 'Add assets', exact: true }).click()
    await expect(dialog.getByRole('heading', { name: 'Assets added', exact: true })).toBeFocused()
    await expect(dialog).toContainText('2 assets have been added to the pending changes')
    expect(writes).toEqual([])
    await page.screenshot({ path: `${evidence}/asset-confirmation-${name}.png`, fullPage: true })
    await dialog.getByRole('button', { name: 'Add more assets' }).click()
    await expect(dialog).toContainText('0 assets selected')
    await expect(dialog).not.toContainText('prd_dw')
    await dialog
      .locator('.asset-choices li')
      .filter({ hasText: 'Customer transactions' })
      .getByRole('checkbox')
      .check()
    await complete(dialog)
    await dialog.getByRole('button', { name: 'Close Add data assets' }).click()
    await expect(page.getByRole('button', { name: 'Add data assets', exact: true })).toBeFocused()
    await expect(page.locator('.asset-status--pending')).toHaveCount(3)
    await page.getByRole('tab', { name: 'Details', exact: true }).click()
    await expect(page.locator('#data-product-definition')).toHaveValue(
      'Unsaved portfolio definition.',
    )
    await page.getByRole('tab', { name: 'Data assets', exact: true }).click()
    await page.getByRole('button', { name: 'Publish new release' }).click()
    const release = page.getByRole('dialog', { name: 'Publish a Data Product release' })
    await expect(release.getByLabel('Semantic version')).toHaveValue('1.1.0')
    await expect(release.getByLabel('Purpose / description')).toHaveValue(
      'Unsaved portfolio definition.',
    )
    await expect(release.getByLabel('Asset change motivation')).toHaveValue(
      'Extend the Data Product for portfolio reporting.',
    )
    await release.getByRole('button', { name: 'Validate publication' }).click()
    await expect(release.getByRole('heading', { name: 'Publication preview' })).toBeVisible()
    expect(validations[0].exposed_asset_ids).toEqual([5, 9, 10, 6])
    await release.getByRole('checkbox').check()
    await release.getByRole('button', { name: 'Publish validated release' }).click()
    await expect(release).toHaveCount(0)
    expect(releases).toHaveLength(1)
    expect(releases[0]).toMatchObject({
      version: '1.1.0',
      confirmed: true,
      expected_revision: 'reviewed-revision',
    })
    await expect(page.locator('.asset-status--pending')).toHaveCount(0)
    await expect(page.locator('.asset-manager__linked')).toContainText('prd_dw')
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  })
}

test('cancel and Escape retain edits without creating relationships', async ({ page }) => {
  const { writes, releases } = await editorFixture(page)
  await page.locator('#data-product-name').fill('Retain unsaved name')
  const dialog = await begin(page)
  await dialog
    .locator('.asset-choices li')
    .filter({ hasText: 'prd_dw' })
    .getByRole('checkbox')
    .check()
  await dialog.getByRole('button', { name: 'Next', exact: true }).click()
  await page.keyboard.press('Escape')
  await expect(dialog).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Add data assets', exact: true })).toBeFocused()
  await page.getByRole('tab', { name: 'Details', exact: true }).click()
  await expect(page.locator('#data-product-name')).toHaveValue('Retain unsaved name')
  expect(writes).toEqual([])
  expect(releases).toEqual([])
})
test('protected membership and publication permissions stay authoritative', async ({ page }) => {
  await editorFixture(page, { canPublish: false })
  await page.getByRole('button', { name: 'Manage data assets (1)' }).click()
  await expect(page.getByRole('button', { name: 'Add data assets', exact: true })).toBeDisabled()
  await expect(page.getByRole('button', { name: 'Publish new release' })).toBeDisabled()
  await expect(page.locator('.asset-manager')).toContainText('Data Use Contracts')
  await expect(page.locator('.asset-manager__linked').getByRole('button')).toHaveCount(0)
})
for (const [width, height, theme] of [
  [1280, 768, 'light'],
  [390, 844, 'dark'],
]) {
  test(`compact domain asset picker at ${width}px in ${theme}`, async ({ page }) => {
    await page.setViewportSize({ width, height })
    await editorFixture(page, { dense: true, creating: true })
    await page.locator('#data-product-domain').click()
    await page.getByRole('option', { name: 'Customer Customer data', exact: true }).click()
    await page.evaluate((mode) => {
      document.documentElement.dataset.theme = mode
    }, theme)
    await page.getByRole('button', { name: 'Add data assets', exact: true }).click()
    const dialog = page.getByRole('dialog', { name: 'Add data assets', exact: true })
    await expect(dialog.getByText('Select assets from the Customer domain.')).toBeVisible()
    const source = dialog.getByLabel('Filter by source system')
    await expect(source.locator('option')).toHaveText([
      'All domain sources',
      'DMO Dap · Unity Catalog',
      'Legacy DB · MySQL',
    ])
    await expect(dialog.getByRole('checkbox', { name: 'Unrelated family asset' })).toBeDisabled()
    await expect(dialog.getByText('finance › core › prd_dw', { exact: true })).toBeVisible()
    await expect(dialog.getByText('Unity Catalog', { exact: true }).first()).toBeVisible()
    const results = dialog.locator('.asset-results')
    expect(await results.evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(true)
    await dialog.screenshot({ path: `${evidence}/compact-${width}-${theme}.png` })
    if (width > 600) {
      expect((await dialog.boundingBox()).width).toBeGreaterThan(880)
      const visible = await results.evaluate((el) => {
        const bounds = el.getBoundingClientRect()
        return [...el.querySelectorAll('li')].filter(
          (row) => row.getBoundingClientRect().bottom <= bounds.bottom,
        ).length
      })
      expect(visible).toBeGreaterThanOrEqual(8)
    }
    await source.selectOption('3')
    await expect(dialog.getByRole('checkbox', { name: 'Unrelated family asset' })).toHaveCount(0)
    await source.selectOption('')
    await expect(dialog.getByRole('checkbox', { name: 'Unrelated family asset' })).toBeDisabled()
    await source.selectOption('3')
    await dialog.getByLabel('Filter by asset type').selectOption('4')
    await dialog.getByRole('checkbox', { name: 'Available only' }).check()
    await dialog.getByRole('searchbox').fill('finance_table_')
    await dialog.getByRole('checkbox', { name: 'finance_table_0', exact: true }).check()
    await dialog.getByRole('checkbox', { name: 'finance_table_1', exact: true }).check()
    await expect(dialog.getByText('2 assets selected', { exact: true })).toBeVisible()
    await dialog.getByRole('button', { name: 'Next', exact: true }).click()
    await expect(dialog.getByRole('heading', { name: '2. Review selection' })).toBeFocused()
    const review = dialog.locator('.asset-review-row')
    await expect(review).toHaveCount(2)
    await expect(review.first()).toContainText('finance › core › finance_table_0')
    await expect(review.first()).toContainText('DMO Dap')
    await expect(review.first()).toContainText('Unity Catalog')
    await expect(review.first().locator('.asset-result-type')).toHaveText('Table')
    expect(await dialog.evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(true)
    await dialog.screenshot({ path: `${evidence}/compact-review-${width}-${theme}.png` })
  })
}

test('loading, failed discovery, retry, and empty states remain distinct', async ({ page }) => {
  await editorFixture(page)
  await page.route('**/api/data-products/30/available-assets?*', (route) =>
    route.fulfill({ status: 503, json: { detail: 'Unavailable' } }),
  )
  const dialog = await begin(page)
  await expect(dialog).toContainText('Data assets could not be searched')
  await page.route('**/api/data-products/30/available-assets?*', (route) =>
    route.fulfill({ json: { items: [], total: 0 } }),
  )
  await dialog.getByRole('button', { name: 'Retry' }).click()
  await expect(dialog).toContainText('No matching assets found')
})
test('draft additions retain existing link and removal semantics', async ({ page }) => {
  const { writes } = await editorFixture(page, { published: false })
  const dialog = await begin(page)
  await dialog
    .locator('.asset-choices li')
    .filter({ hasText: 'Customer transactions' })
    .getByRole('checkbox')
    .check()
  await complete(dialog)
  expect(writes).toEqual([{ method: 'POST', id: 6 }])
  await dialog.getByRole('button', { name: 'Close Add data assets' }).click()
  await expect(page.locator('.asset-manager__linked')).toContainText('Customer transactions')
  await page
    .locator('.asset-manager__linked tr')
    .filter({ hasText: 'Customer transactions' })
    .getByRole('button', { name: 'Remove', exact: true })
    .click()
  await page.getByRole('dialog').getByRole('button', { name: 'Remove link', exact: true }).click()
  await expect(page.locator('.asset-manager__linked')).not.toContainText('Customer transactions')
  expect(writes).toEqual([
    { method: 'POST', id: 6 },
    { method: 'DELETE', id: 6 },
  ])
})
test('Go to publish hands off and rejected validation preserves the proposal', async ({ page }) => {
  const { writes, releases } = await editorFixture(page)
  const dialog = await begin(page)
  await dialog
    .locator('.asset-choices li')
    .filter({ hasText: 'Customer transactions' })
    .getByRole('checkbox')
    .check()
  await complete(dialog)
  await dialog.getByRole('button', { name: 'Go to publish' }).click()
  const release = page.getByRole('dialog', { name: 'Publish a Data Product release' })
  await page.route('**/api/data-products/30/ui-publications/validate', (route) =>
    route.fulfill({
      status: 409,
      json: { detail: 'Release changed concurrently. Revalidate the proposal.' },
    }),
  )
  await release.getByRole('button', { name: 'Validate publication' }).click()
  await expect(release.getByRole('alert')).toContainText('Release changed concurrently')
  await expect(release.getByRole('button', { name: 'Publish validated release' })).toBeDisabled()
  await expect(release.getByLabel('Asset change motivation')).toHaveValue(
    'Extend the Data Product for portfolio reporting.',
  )
  expect(writes).toEqual([])
  expect(releases).toEqual([])
})

test('mixed metadata, Business Term and asset edits retain the normal global save', async ({
  page,
}) => {
  const { writes, releases } = await editorFixture(page)
  let termLinked = false
  const term = {
    id: 20,
    name: 'Portfolio',
    definition: 'A portfolio of customer holdings.',
    glossary_id: 2,
    business_term_owner_id: 1,
    archived: false,
    published_revision_id: 1,
    status: 'published',
  }
  const link = {
    id: 40,
    business_term_id: 20,
    business_term_name: term.name,
    business_term_definition: term.definition,
    glossary_id: 2,
    state: 'published',
    pending_retirement: false,
    created_at: '2026-11-02T12:00:00Z',
  }
  await page.route('**/api/data-products/30/available-business-terms?*', (route) =>
    route.fulfill({ json: [term] }),
  )
  await page.route('**/api/glossaries?*', (route) =>
    route.fulfill({ json: [{ id: 2, name: 'Customer glossary' }] }),
  )
  await page.route('**/api/authorization/capabilities/batch?*', (route) =>
    route.fulfill({
      json: {
        items: [{ resource_id: 20, capabilities: { manage_relationships: true } }],
      },
    }),
  )
  await page.route('**/api/data-products/30/business-terms*', (route) => {
    if (route.request().method() === 'POST') {
      termLinked = true
      return route.fulfill({ json: link })
    }
    return route.fulfill({ json: termLinked ? [link] : [] })
  })
  await page.locator('#data-product-definition').fill('Mixed portfolio edits.')
  await page.getByRole('tab', { name: 'Business context', exact: true }).click()
  await page.getByRole('button', { name: 'Link', exact: true }).click()
  await expect(
    page.getByRole('heading', { name: 'Linked business terms (1)', exact: true }),
  ).toBeVisible()
  await page.getByRole('tab', { name: 'Data assets', exact: true }).click()
  await page.getByRole('button', { name: 'Add data assets', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Add data assets', exact: true })
  await dialog
    .locator('.asset-choices li')
    .filter({ hasText: 'Customer transactions' })
    .getByRole('checkbox')
    .check()
  await complete(dialog)
  await dialog.getByRole('button', { name: 'Close Add data assets' }).click()
  for (const tab of [
    'Quality',
    'Lineage',
    'Usage',
    'Access & governance',
    'Related content',
    'Business context',
  ]) {
    await page.getByRole('tab', { name: tab, exact: true }).click()
    await expect(page.getByRole('tab', { name: tab, exact: true })).toHaveAttribute(
      'aria-selected',
      'true',
    )
  }
  await expect(
    page.getByRole('heading', { name: 'Linked business terms (1)', exact: true }),
  ).toBeVisible()
  await page.getByRole('tab', { name: 'Details', exact: true }).click()
  await expect(page.locator('#data-product-definition')).toHaveValue('Mixed portfolio edits.')
  await page.locator('.data-product-editor__save').click()
  await expect(page.locator('#data-product-save-warning')).toContainText(
    'Changes saved. Your pending assets still need a validated release.',
  )
  expect(writes).toEqual([
    expect.objectContaining({ method: 'PUT', definition: 'Mixed portfolio edits.' }),
  ])
  expect(releases).toEqual([])
  await page.getByRole('tab', { name: 'Data assets', exact: true }).click()
  await expect(page.locator('.asset-status--pending')).toHaveCount(1)
  await page.getByRole('button', { name: 'Publish new release' }).click()
  const release = page.getByRole('dialog', { name: 'Publish a Data Product release' })
  await release.getByRole('button', { name: 'Validate publication' }).click()
  await release.getByRole('checkbox').check()
  await release.getByRole('button', { name: 'Publish validated release' }).click()
  await expect(release).toHaveCount(0)
  expect(termLinked).toBe(true)
  expect(releases).toHaveLength(1)
})

test('asset summary never shows a zero count while loading or on failure', async ({ page }) => {
  await editorFixture(page)
  let releaseRead
  const read = new Promise((resolve) => {
    releaseRead = resolve
  })
  let attempts = 0
  await page.route('**/api/data-products/30/assets?*', async (route) => {
    if (++attempts === 1) {
      await read
      return route.fulfill({ status: 503, json: { detail: 'Unavailable' } })
    }
    return route.fulfill({
      json: {
        items: [],
        total: 0,
        removal_allowed: true,
        publication_required: false,
        removal_blocked_reason: null,
      },
    })
  })
  await page.reload()
  const summary = page.locator('.data-product-editor__asset-summary')
  await expect(summary.getByRole('status')).toHaveText('Loading linked data assets...')
  await expect(summary).not.toContainText('No data assets')
  releaseRead()
  await expect(summary).toContainText('Linked data assets could not be loaded')
  await expect(summary).not.toContainText('No data assets')
  await summary.getByRole('button', { name: 'Retry' }).click()
  await expect(summary).toContainText('No data assets are currently linked')
})

test('review progress follows a submission across navigation and hiding', async ({ page }) => {
  // Serve progress for the saved revision so the real editor and shell share one job identity.
  await page.setViewportSize({ width: 1440, height: 960 })
  await editorFixture(page, { creating: true, published: false })
  let prompts = 2
  const revision = '2026-10-13T10:00:00Z'
  const summary = () => ({
    id: 81,
    product_revision: revision,
    product_status: 'build',
    published_version: null,
    status: prompts === 5 ? 'completed' : 'running',
    average_score: prompts === 5 ? 7.8 : null,
    completed_at: prompts === 5 ? revision : null,
    dimensions_completed: prompts,
    provisional: false,
  })
  const lookups = []
  await page.route('**/api/data-products/30/reviews?*', async (route) => {
    const query = new URL(route.request().url()).searchParams
    lookups.push(query)
    const matched = query.get('submitted_revision') === revision || query.get('review_id') === '81'
    await route.fulfill({
      json: {
        product_name: 'Customer 360',
        product_revision: revision,
        latest_submission: summary(),
        latest_completed: prompts === 5 ? summary() : null,
        history: [],
        total: 1,
        selected: matched ? summary() : null,
        dimensions: [],
      },
    })
  })
  const launcher = page.getByRole('button', { name: 'Data Product review progress' })
  const panel = page.locator('#review-progress-panel')
  await expect(launcher).toHaveCount(0)
  await page.locator('#data-product-name').fill('Customer 360')
  await page.locator('#data-product-definition').fill('Trusted customer records.')
  for (const [id, label] of [
    ['data-product-domain', 'Customer'],
    ['data-product-type', 'Subject-oriented'],
    ['data-product-status', 'Build'],
    ['data-product-frequency', 'Daily'],
  ]) {
    await page.locator(`#${id}`).click()
    await page.getByRole('option', { name: new RegExp(label, 'i') }).click()
  }
  await page.getByRole('button', { name: 'Create data product', exact: true }).click()
  await expect(panel.getByRole('status')).toHaveText('2 of 5 prompts complete')
  expect(lookups.some((query) => query.get('submitted_revision') === revision)).toBe(true)
  await page
    .getByRole('navigation', { name: 'Primary navigation' })
    .getByRole('link', { name: 'Home', exact: true })
    .click()
  await expect(page.getByRole('heading', { name: 'Discover trusted data' })).toBeVisible()
  await expect(panel.locator('li').nth(2)).toContainText('Running')
  expect(await panel.locator('progress').getAttribute('value')).toBe('2')
  if (process.env.E2E_ARTIFACT_DIR) {
    await page.screenshot({ path: `${evidence}/home-review-progress.png`, animations: 'disabled' })
  }

  await panel.getByRole('button', { name: 'Hide', exact: true }).click()
  await expect(panel).toBeHidden()
  await expect(launcher).toBeFocused()
  const pollsBefore = lookups.filter((query) => query.get('review_id') === '81').length
  prompts = 3
  await expect
    .poll(() => lookups.filter((query) => query.get('review_id') === '81').length)
    .toBeGreaterThan(pollsBefore)
  await launcher.click()
  await expect(panel.getByRole('status')).toHaveText('3 of 5 prompts complete')
  await panel.getByRole('button', { name: 'Hide review progress' }).press('Escape')
  await expect(panel).toBeHidden()
  await expect(launcher).toBeFocused()

  for (const [theme, width] of [
    ['dark', 1440],
    ['light', 390],
    ['dark', 390],
  ]) {
    await page.setViewportSize({ width, height: width === 390 ? 844 : 960 })
    await page.evaluate((mode) => {
      document.documentElement.dataset.theme = mode
    }, theme)
    await launcher.click()
    await expect(panel).toBeVisible()
    const box = await panel.boundingBox()
    expect(box.x).toBeGreaterThanOrEqual(0)
    expect(box.x + box.width).toBeLessThanOrEqual(width)
    if (process.env.E2E_ARTIFACT_DIR) {
      await page.screenshot({
        path: `${evidence}/review-progress-${theme}-${width}.png`,
        animations: 'disabled',
      })
    }
    await panel.getByRole('button', { name: 'Hide review progress' }).click()
  }

  prompts = 5
  await launcher.click()
  await expect(panel.getByText('Review complete.')).toBeVisible()
  await panel.getByRole('link', { name: 'View review' }).click()
  await expect(page).toHaveURL(/#products\/30\/review\?review=81/)
  await expect(page.getByRole('heading', { name: 'Agent review' })).toBeVisible()
  expect(
    lookups.some((query) => !query.has('summary_only') && query.get('review_id') === '81'),
  ).toBe(true)
})

test('review progress opens for the published release and reports a failed review', async ({
  page,
}) => {
  // Publication and provider failure are independent. The release still succeeds.
  await editorFixture(page)
  const lookups = []
  await page.route('**/api/data-products/30/reviews?*', async (route) => {
    const query = new URL(route.request().url()).searchParams
    lookups.push(query)
    return route.fulfill({
      json: {
        product_name: 'Customer 360',
        selected:
          query.get('published_version') === '1.0.1'
            ? {
                id: 82,
                status: 'failed',
                dimensions_completed: 1,
              }
            : null,
      },
    })
  })
  await page.goto('/#products/30')
  await page.getByRole('button', { name: 'Actions', exact: true }).click()
  await page.getByRole('menuitem', { name: 'Publish a release' }).click()
  const release = page.getByRole('dialog', { name: 'Publish a Data Product release' })
  await release.getByRole('button', { name: 'Validate publication' }).click()
  await release.getByRole('checkbox').check()
  await release.getByRole('button', { name: 'Publish validated release' }).click()
  await expect(release).toBeHidden()
  const panel = page.locator('#review-progress-panel')
  await expect(panel.getByText('The review could not be completed.')).toBeVisible()
  await expect(panel.getByText('1 of 5 prompts complete')).toBeVisible()
  expect(lookups.some((query) => query.get('published_version') === '1.0.1')).toBe(true)
  await expect(panel.getByRole('link', { name: 'View review' })).toHaveAttribute(
    'href',
    '#products/30/review?review=82',
  )
})
