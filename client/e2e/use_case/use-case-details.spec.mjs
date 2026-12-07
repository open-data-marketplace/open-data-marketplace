import { dataProductPage } from '../fixtures/data-products.mjs'
import { mkdir } from 'node:fs/promises'
import { test, expect, privateAccessMode } from '../fixtures/browser.mjs'

const user = {
  id: 7,
  username: 'laura',
  firstname: 'Laura',
  lastname: 'de Vries',
  email: 'laura@example.test',
  domain_id: null,
  roles_and_responsibilities: [],
  role: 'admin',
}
const domain = {
  id: 2,
  name: 'IT',
  description: 'Information Technology',
  functional_owner_id: 7,
  icon: 'database',
  parent_domain_id: null,
}
const useCase = {
  id: 42,
  name: 'Application Portfolio Optimisation',
  description:
    'Provide insight into the application landscape to identify simplification, consolidation and rationalisation opportunities.',
  business_objective:
    'Support data-driven decision making on application lifecycle management, cost optimisation and risk reduction.',
  type: 'defensive',
  status: 'active',
  domain_id: 2,
  use_case_owner_id: 7,
  created_at: '2025-01-01T10:00:00',
  updated_at: '2026-10-16T10:00:00',
  domain,
  owner: user,
  business_terms: [
    {
      id: 10,
      name: 'Application',
      definition: 'A software application',
      glossary_id: 1,
      status: 'published',
    },
  ],
}
const products = ['Application Inventory', 'Cost Data', 'Vulnerability Data', 'Asset Register'].map(
  (name, index) => ({
    id: index + 4,
    name,
    definition: `${name} supporting business decisions.`,
    type: index % 2 ? 'source-system aligned' : 'subject-oriented',
    update_frequency: index === 1 ? 'monthly' : index === 3 ? 'weekly' : 'daily',
    domain_id: 2,
    data_product_owner_id: 7,
    certification_status: true,
    icon: 'database',
    status: index === 2 ? 'build' : 'published',
    last_updated: '2026-10-16T10:00:00',
    domain,
    owner: user,
    contract_count: index < 2 ? 2 : 1,
  }),
)
const contracts = ['proposed', 'approved', 'implemented', 'rejected'].map((status, index) => ({
  id: [12, 8, 5, 3][index],
  reference: ['DUC-0012', 'DUC-0008', 'DUC-0005', 'DUC-0003'][index],
  purpose: [
    'Analyse application usage and rationalisation opportunities',
    'Cost allocation and efficiency analysis',
    'Application risk assessment',
    'Retired application review',
  ][index],
  status,
  use_case: useCase,
  data_products: (index === 0
    ? products.slice(0, 2)
    : index === 1
      ? products.slice(1, 2)
      : index === 2
        ? products.slice(2)
        : products.slice(0, 1)
  ).map(({ id, name, domain }) => ({ id, name, domain })),
  submitted_by: { id: 7, display_name: 'Laura de Vries' },
  submitted_at: [
    '2026-03-12T10:24:00Z',
    '2026-02-04T09:55:00Z',
    '2026-01-20T14:12:00Z',
    '2026-01-18T10:00:00Z',
  ][index],
  start_date: '2026-04-01',
  end_date: index === 1 ? '2026-12-31' : null,
  approval_summary: {
    total: 2,
    pending: status === 'proposed' ? 2 : 0,
    approved: status === 'approved' ? 2 : 0,
    rejected: status === 'rejected' ? 1 : 0,
  },
  pending_reviews: [],
}))

async function setup(page, options = {}) {
  const calls = []
  await page.route('**/api/**', async (route) => {
    const url = new URL(route.request().url())
    calls.push(url)
    const path = url.pathname.replace('/api', '').replace(/^\/public/, '')
    let body
    if (path === '/config/public' && options.anonymous)
      body = { access_mode: 'public', authentication_enabled: true, registration_enabled: true }
    else if (path === '/auth/session' && options.anonymous) body = null
    else if (path === '/use-cases/42/explorer' && options.anonymous)
      body = {
        root_id: 'use_case:42',
        root_kind: 'use_case',
        root_object_id: 42,
        nodes: [
          {
            id: 'use_case:42',
            object_id: 42,
            kind: 'use_case',
            lane: 'use_case',
            name: useCase.name,
            definition: useCase.description,
            business_objective: useCase.business_objective,
            domain: domain.name,
            owner: 'Laura de Vries',
            status: useCase.status,
          },
        ],
        edges: [],
        counts: { business: 0, logical: 0, physical: 0, product: 0, use_case: 1 },
        counts_by_kind: { use_case: 1 },
      }
    else if (path === '/use-cases/42/activities' && options.anonymous)
      body = [
        {
          id: 22,
          name: 'Validate application records',
          description: 'Check application records.',
          activity_type: 'manual',
          owner: user,
          inherits_owner: true,
        },
      ]
    else if (path === '/auth/session') body = { ...user, role: options.guest ? 'guest' : 'admin' }
    else if (path === '/use-cases/42') body = useCase
    else if (path === '/use-cases/42/business-values' || path === '/use-cases/42/activities')
      body = []
    // Tags and Comments remain healthy while these scenarios isolate failures in governed relationships.
    else if (path === '/tags/entities/use_case/42') body = { items: [], total: 0 }
    else if (path === '/tags/entities/use_case/42/permissions')
      body = { can_assign: false, contexts: [] }
    else if (path === '/comments/entities/use_case/42')
      body = {
        items: [],
        total: 0,
        comment_count: 0,
        can_post: false,
        viewer_id: user.id,
        viewer_name: 'Reader',
      }
    else if (path === '/authorization/capabilities')
      body = {
        resource_type: url.searchParams.get('resource_type'),
        edit: !options.guest,
        create: !options.guest,
      }
    else if (path === '/use-cases') body = { items: [useCase], total: 1 }
    else if (path === '/domains') body = [domain]
    else if (path === '/domains/2') body = domain
    else if (path === '/users') body = [user]
    else if (path === '/data-products/discovery')
      body = dataProductPage(products, new URL(route.request().url()))
    else if (/^\/data-products\/\d+$/.test(path))
      body = products.find((product) => product.id === Number(path.split('/').at(-1)))
    else if (/^\/data-products\/\d+\/assets$/.test(path)) body = { items: [], total: 0 }
    else if (path === '/data-use-contracts') {
      if (options.contractsFailed)
        return route.fulfill({
          status: 503,
          json: { detail: 'Contracts are temporarily unavailable.' },
        })
      const all = options.empty
        ? []
        : options.many
          ? Array.from({ length: 9 }, (_, index) => ({
              ...contracts[index % contracts.length],
              id: 100 - index,
              reference: `DUC-${String(100 - index).padStart(4, '0')}`,
            }))
          : contracts
      const total = all.length
      const pageNumber = Number(url.searchParams.get('page') ?? 1)
      const size = Number(url.searchParams.get('page_size') ?? 5)
      body = {
        items: all.slice((pageNumber - 1) * size, pageNumber * size),
        total,
        page: pageNumber,
        page_size: size,
        total_pages: Math.ceil(total / size),
      }
    } else if (path === '/use-cases/42/contract-data-products') {
      if (options.productsFailed)
        return route.fulfill({
          status: 503,
          json: { detail: 'Governed products are temporarily unavailable.' },
        })
      body = options.empty ? { items: [], total: 0 } : { items: products, total: products.length }
    } else return route.fulfill({ status: 404, json: { detail: `No fixture for ${path}` } })
    await route.fulfill({ json: body })
  })
  return calls
}

test('populated detail, governed tables and visual comparison across themes and viewports', async ({
  page,
}) => {
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  const calls = await setup(page)
  await privateAccessMode(page)
  await page.goto('/#use-cases/42')
  await expect(page.getByRole('heading', { name: useCase.name })).toBeVisible()
  await expect(page.getByRole('navigation', { name: 'Primary navigation' })).toBeVisible()
  await expect(page.getByRole('navigation', { name: 'Breadcrumb' })).toContainText('Use cases')
  await expect(page.locator('.use-case-detail__description')).toHaveText(useCase.description)
  await expect(page.getByRole('heading', { name: 'Key information' })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Data use contracts (4)' })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Data products (4)' })).toBeVisible()
  const ducTable = page
    .getByRole('table')
    .filter({ has: page.getByRole('columnheader', { name: 'Purpose' }) })
  await expect(ducTable.locator('tbody tr')).toHaveCount(4)
  for (const contract of contracts) {
    await expect(
      ducTable.getByRole('cell', { name: contract.reference, exact: true }),
    ).toBeVisible()
    await expect(ducTable.getByText(contract.purpose, { exact: true })).toBeVisible()
  }
  for (const label of ['Pending', 'Approved', 'Implemented', 'Rejected'])
    await expect(ducTable.getByText(label, { exact: true })).toBeVisible()
  await expect(ducTable.getByRole('columnheader', { name: 'Use case', exact: true })).toHaveCount(0)
  await expect(ducTable.getByRole('link', { name: /DUC-/ })).toHaveCount(4)
  await expect(ducTable.getByRole('link', { name: 'DUC-0012', exact: true })).toHaveAttribute(
    'href',
    '#data-use-contracts/12',
  )
  const productTable = page
    .getByRole('table')
    .filter({ has: page.getByRole('columnheader', { name: 'Used in contracts' }) })
  await expect(productTable.locator('tbody tr')).toHaveCount(4)
  const inventory = productTable.getByRole('row').filter({ hasText: 'Application Inventory' })
  await expect(inventory).toHaveCount(1)
  await expect(inventory.locator('td').last()).toHaveText('2')
  await expect(
    page.locator('.use-case-detail__key-grid').getByText('Business value', { exact: true }),
  ).toHaveCount(0)
  await expect(page.getByRole('heading', { name: 'Recent activity' })).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Documents', exact: true })).toHaveCount(0)
  await page
    .getByRole('tabpanel', { name: 'Overview' })
    .getByText('Business terms', { exact: true })
    .click()
  await expect(page.getByRole('link', { name: 'Application', exact: true })).toHaveAttribute(
    'href',
    '#business-terms/10',
  )
  await page
    .getByRole('tabpanel', { name: 'Overview' })
    .getByText('Business terms', { exact: true })
    .click()
  const relatedCalls = calls.filter((url) =>
    /\/use-cases\/42$|contract-data-products$|\/data-use-contracts$/.test(url.pathname),
  )
  expect(relatedCalls).toHaveLength(3)
  expect(
    relatedCalls
      .find((url) => url.pathname === '/api/data-use-contracts')
      .searchParams.get('use_case_id'),
  ).toBe('42')
  expect(
    relatedCalls
      .find((url) => url.pathname === '/api/data-use-contracts')
      .searchParams.get('page_size'),
  ).toBe('5')
  const artifactDir = process.env.E2E_ARTIFACT_DIR
  if (artifactDir) await mkdir(artifactDir, { recursive: true })
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    await expect(page.locator('html')).toHaveAttribute('data-theme', theme)
    for (const width of [1440, 1024, 390]) {
      await page.setViewportSize({ width, height: 1000 })
      await page.getByRole('heading', { name: useCase.name }).click()
      expect(
        await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
      ).toBeTruthy()
      if (artifactDir)
        await page.screenshot({
          path: `${artifactDir}/use-case-detail-${theme}-${width}.png`,
          fullPage: true,
          animations: 'disabled',
        })
    }
  }
  const sectionNav = page.getByRole('tablist', { name: 'Use case sections' })
  await sectionNav.getByRole('tab', { name: 'Data use contracts', exact: true }).click()
  await expect(
    page.getByRole('tabpanel', { name: 'Data use contracts', exact: true }),
  ).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Data use contracts (4)' })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Data products (4)' })).not.toBeVisible()
  await expect(page.getByRole('heading', { name: 'Key information' })).not.toBeVisible()
  await expect(page.getByRole('heading', { name: 'Related information' })).not.toBeVisible()
  await sectionNav.getByRole('tab', { name: 'Data products', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Data products (4)' })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Data use contracts (4)' })).not.toBeVisible()
  await expect(page.getByRole('heading', { name: 'Key information' })).not.toBeVisible()
  await expect(sectionNav.getByRole('tab', { name: 'Data products', exact: true })).toHaveAttribute(
    'aria-selected',
    'true',
  )
  await expect(page).toHaveURL(/#use-cases\/42$/)
  const scroll = page.getByRole('region', { name: 'Use case contract data products', exact: true })
  expect(await scroll.evaluate((el) => el.scrollWidth > el.clientWidth)).toBeTruthy()
  await scroll.focus()
  await page.keyboard.press('ArrowRight')
  await expect.poll(() => scroll.evaluate((el) => el.scrollLeft)).toBeGreaterThan(0)
  await sectionNav.getByRole('tab', { name: 'Data products', exact: true }).focus()
  await page.keyboard.press('Home')
  await expect(sectionNav.getByRole('tab', { name: 'Overview', exact: true })).toBeFocused()
  await expect(page.getByRole('heading', { name: 'Key information' })).toBeVisible()
  await page.keyboard.press('ArrowRight')
  await expect(sectionNav.getByRole('tab', { name: 'Activities', exact: true })).toBeFocused()
  await page.keyboard.press('ArrowRight')
  await expect(
    sectionNav.getByRole('tab', { name: 'Data use contracts', exact: true }),
  ).toBeFocused()
  await expect(page.getByRole('heading', { name: 'Data products (4)' })).not.toBeVisible()
  expect(errors).toEqual([])
})

test('contract product glyphs stay centered inside compact badges', async ({ page }) => {
  await setup(page)
  await privateAccessMode(page)
  await page.goto('/#use-cases/42')
  const badges = page.locator('.uc-product-link .entity-icon-badge')
  await expect(badges).toHaveCount(products.length)
  // Compact product rows must not push glyphs outside their fixed-size badge.
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    for (const width of [1440, 1920, 768, 390]) {
      await page.setViewportSize({ width, height: 900 })
      const positions = await badges.evaluateAll((elements) =>
        elements.map((element) => {
          const badge = element.getBoundingClientRect()
          const glyph = element.querySelector('svg').getBoundingClientRect()
          return {
            x: glyph.x + glyph.width / 2 - (badge.x + badge.width / 2),
            y: glyph.y + glyph.height / 2 - (badge.y + badge.height / 2),
            fits: glyph.width <= badge.width && glyph.height <= badge.height,
          }
        }),
      )
      for (const position of positions) {
        expect(Math.abs(position.x)).toBeLessThanOrEqual(0.5)
        expect(Math.abs(position.y)).toBeLessThanOrEqual(0.5)
        expect(position.fits).toBeTruthy()
      }
    }
  }
})

test('create contract preselects this Use Case and product links navigate to valid detail', async ({
  page,
}) => {
  await setup(page)
  await privateAccessMode(page)
  await page.goto('/#use-cases/42')
  await page.getByRole('button', { name: 'Actions' }).click()
  await page.getByRole('menuitem', { name: 'Create Data Use Contract' }).click()
  await expect(page).toHaveURL(/#data-use-contracts\/request\?useCaseId=42$/)
  await expect(page.getByRole('complementary', { name: 'Request summary' })).toContainText(
    useCase.name,
  )
  await expect(page.getByRole('button', { name: 'Change use case', exact: true })).toBeVisible()
  await privateAccessMode(page)
  await page.goto('/#use-cases/42')
  await page
    .getByRole('region', { name: 'Use case contract data' })
    .getByRole('link', { name: 'Application Inventory', exact: true })
    .click()
  await expect(page).toHaveURL(/#products\/4$/)
  await expect(
    page.getByRole('heading', { name: 'Application Inventory', exact: true }),
  ).toBeVisible()
})

test('Actions reports an issue against this Use Case and its Data Domain', async ({ page }) => {
  // The browser sends the Use Case identity while domain triage remains authoritative.
  await setup(page)
  await privateAccessMode(page)
  const submissions = []
  await page.route('**/api/data-issues', async (route) => {
    submissions.push(route.request().postDataJSON())
    await route.fulfill({
      status: 201,
      json: { reference: 'DI-USE-CASE', data_domain: { id: domain.id, name: domain.name } },
    })
  })
  await page.goto('/#use-cases/42')
  await page.getByRole('button', { name: 'Actions' }).click()
  if (process.env.E2E_ARTIFACT_DIR) {
    await mkdir(process.env.E2E_ARTIFACT_DIR, { recursive: true })
    await page.setViewportSize({ width: 1440, height: 1000 })
    await page.screenshot({ path: `${process.env.E2E_ARTIFACT_DIR}/use-case-actions-light.png` })
    await page.emulateMedia({ colorScheme: 'dark' })
    await page.setViewportSize({ width: 390, height: 844 })
    await page.screenshot({
      path: `${process.env.E2E_ARTIFACT_DIR}/use-case-actions-dark-mobile.png`,
    })
  }
  await page.getByRole('menuitem', { name: 'Report an issue' }).click()
  const report = page.getByRole('dialog', { name: 'Report an issue' })
  await expect(report).toContainText(useCase.name)
  await expect(report).toContainText(domain.name)
  await report
    .getByRole('textbox', { name: 'What is wrong?' })
    .fill('Use Case definition is outdated')
  await report
    .getByRole('textbox', { name: 'Describe the issue' })
    .fill('The current objective no longer matches the approved plan.')
  await report.getByTestId('submit-product-issue').click()
  await expect(report).toHaveCount(0)
  expect(submissions).toHaveLength(1)
  expect(submissions[0]).toMatchObject({
    data_domain_id: domain.id,
    subjects: [{ subject_type: 'use_case', subject_id: useCase.id, role: 'PRIMARY' }],
  })
})

test('empty governed relationships retain useful create action without tables or synthetic data', async ({
  page,
}) => {
  await setup(page, { empty: true })
  await privateAccessMode(page)
  await page.goto('/#use-cases/42')
  await expect(page.getByRole('heading', { name: 'No data use contracts yet' })).toBeVisible()
  await expect(
    page.getByRole('heading', { name: 'No data products through contracts yet' }),
  ).toBeVisible()
  await expect(page.getByRole('table')).toHaveCount(0)
  await expect(
    page.getByRole('button', { name: 'Create Data Use Contract', exact: true }),
  ).toHaveCount(1)
})

test('related request failures are separate from empty states and independently retryable', async ({
  page,
}) => {
  const options = { contractsFailed: true, productsFailed: true }
  await setup(page, options)
  await privateAccessMode(page)
  await page.goto('/#use-cases/42')
  await expect(page.getByRole('heading', { name: useCase.name })).toBeVisible()
  await expect(page.getByRole('alert')).toHaveCount(2)
  await expect(page.getByText('No data use contracts yet', { exact: true })).toHaveCount(0)
  options.contractsFailed = false
  await page.getByRole('button', { name: 'Retry contracts', exact: true }).click()
  await expect(page.getByRole('table')).toHaveCount(1)
  await expect(page.getByRole('alert')).toHaveCount(1)
  options.productsFailed = false
  await page.getByRole('button', { name: 'Retry data products', exact: true }).click()
  await expect(page.getByRole('table')).toHaveCount(2)
  await expect(page.getByRole('alert')).toHaveCount(0)
})

test('embedded pagination remains usable for non-admins while admin View all applies Use Case filter', async ({
  page,
}) => {
  const options = { many: true }
  const calls = await setup(page, options)
  await privateAccessMode(page)
  await page.goto('/#use-cases/42')
  await expect(page.getByRole('link', { name: 'View all', exact: false })).toHaveAttribute(
    'href',
    '#data-use-contracts?use_case_id=42',
  )
  options.guest = true
  await page.reload()
  await expect(page.getByRole('link', { name: 'View all', exact: false })).toHaveCount(0)
  const pagination = page.getByRole('navigation', { name: 'Contract pages', exact: true })
  await pagination.getByRole('button', { name: 'Next', exact: true }).click()
  await expect
    .poll(() =>
      calls
        .filter((url) => url.pathname === '/api/data-use-contracts')
        .at(-1)
        .searchParams.get('page'),
    )
    .toBe('2')
})

// Removing the legacy value must preserve the surrounding detail content in every layout.
test('legacy narrative stays removed alongside the Business Value card across detail layouts and themes', async ({
  page,
}) => {
  await setup(page)
  await privateAccessMode(page)
  await page.goto('/#use-cases/42')
  const output = process.env.E2E_ARTIFACT_DIR
  if (output) await mkdir(output, { recursive: true })
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    for (const width of [1536, 768, 390]) {
      await page.setViewportSize({ width, height: 1000 })
      await expect(page.getByRole('heading', { name: useCase.name })).toBeVisible()
      await expect(page.getByText('Business objective', { exact: true })).toBeVisible()
      await expect(
        page.locator('.use-case-detail__key-grid').getByText('Business value', { exact: true }),
      ).toHaveCount(0)
      await expect(page.getByRole('table')).toHaveCount(2)
      if (output)
        await page.screenshot({
          path: `${output}/business-value-removed-detail-${theme}-${width}.png`,
          fullPage: true,
          animations: 'disabled',
        })
    }
  }
})

test('Activities opens a responsive creation dialog and shows saved ownership', async ({
  page,
}) => {
  await setup(page)
  await privateAccessMode(page)
  const items = []
  let listUnavailable = true
  let saveUnavailable = true
  await page.route('**/api/use-cases/42/activities', async (route) => {
    if (route.request().method() === 'GET') {
      if (listUnavailable) {
        listUnavailable = false
        return route.fulfill({ status: 503, json: { detail: 'Activities are unavailable.' } })
      }
      return route.fulfill({ json: items })
    }
    const data = route.request().postDataJSON()
    expect(data).toEqual({
      name: 'Verify customer consent',
      description: 'Check consent before using customer data.',
      activity_type: 'manual',
      owner_override_id: null,
    })
    if (saveUnavailable) {
      saveUnavailable = false
      return route.fulfill({ status: 409, json: { detail: 'The Activity could not be saved.' } })
    }
    items.push({ ...data, id: 1, owner: user, inherits_owner: true })
    return route.fulfill({ status: 201, json: items[0] })
  })
  await page.goto('/#use-cases/42')
  const tab = page.getByRole('tab', { name: 'Activities', exact: true })
  await tab.click()
  await expect(tab).toHaveAttribute('aria-selected', 'true')
  await expect(page).toHaveURL(/tab=activities$/)
  const panel = page.getByRole('tabpanel', { name: 'Activities', exact: true })
  await expect(panel.getByRole('alert')).toContainText('Activities are unavailable.')
  await panel.getByRole('button', { name: 'Retry activities' }).click()
  await expect(panel.getByText('No activities yet.')).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Key information' })).toBeHidden()

  const add = panel.getByRole('button', { name: 'Add activity' })
  await add.click()
  const dialog = page.getByRole('dialog', { name: 'Add activity' })
  const name = dialog.getByRole('textbox', { name: 'Name', exact: true })
  const description = dialog.getByRole('textbox', { name: 'Description', exact: true })
  const submit = dialog.getByRole('button', { name: 'Add activity', exact: true })
  await expect(name).toBeFocused()
  await expect(submit).toBeDisabled()
  await expect(dialog.getByText('Current owner: Laura de Vries')).toBeVisible()
  // The Owner helper must not stretch either dropdown when only one field has a hint.
  const type = dialog.getByRole('combobox', { name: 'Activity Type' })
  const owner = dialog.getByRole('combobox', { name: 'Owner' })
  await page.setViewportSize({ width: 1440, height: 900 })
  const typeBounds = await type.boundingBox()
  const ownerBounds = await owner.boundingBox()
  expect(typeBounds.y).toBeCloseTo(ownerBounds.y, 0)
  expect(typeBounds.height).toBeCloseTo(ownerBounds.height, 0)
  expect((await dialog.boundingBox()).width).toBeGreaterThanOrEqual(720)
  if (process.env.E2E_ARTIFACT_DIR)
    await page.screenshot({
      path: `${process.env.E2E_ARTIFACT_DIR}/add-activity-default-light-1440.png`,
    })
  await page.keyboard.press('Escape')
  await expect(dialog).toBeHidden()
  await expect(add).toBeFocused()

  await add.click()
  await name.fill('Verify customer consent')
  await description.fill('Check consent before using customer data.')
  await dialog.getByRole('combobox', { name: 'Activity Type' }).click()
  await dialog.getByRole('option', { name: 'Manual' }).click()
  await expect(dialog.getByText('Performed by a human.')).toBeVisible()
  await submit.click()
  await expect(dialog.getByRole('alert')).toContainText('The Activity could not be saved.')
  await expect(name).toHaveValue('Verify customer consent')

  // Inspect the form and selected tab in both themes and at desktop and mobile sizes.
  const artifactDir = process.env.E2E_ARTIFACT_DIR
  if (artifactDir) await mkdir(artifactDir, { recursive: true })
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    await expect(page.locator('html')).toHaveAttribute('data-theme', theme)
    for (const width of [1440, 390]) {
      await page.setViewportSize({ width, height: 900 })
      const bounds = await dialog.boundingBox()
      expect(bounds.x).toBeGreaterThanOrEqual(0)
      expect(bounds.x + bounds.width).toBeLessThanOrEqual(width)
      if (artifactDir)
        await page.screenshot({ path: `${artifactDir}/add-activity-${theme}-${width}.png` })
    }
  }
  await submit.click()
  await expect(dialog).toBeHidden()
  await expect(add).toBeFocused()
  const row = panel.getByRole('row', { name: /Verify customer consent/ })
  await expect(row).toContainText('Manual')
  await expect(row).toContainText('Inherited from Use Case')
  await expect(row).toContainText('Laura de Vries')
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    for (const width of [1440, 390]) {
      await page.setViewportSize({ width, height: 900 })
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
      if (artifactDir)
        await page.screenshot({ path: `${artifactDir}/activities-${theme}-${width}.png` })
    }
  }
  await page.reload()
  await expect(row).toBeVisible()
})

test('Activities edits a saved row and confirms before deleting it', async ({ page }) => {
  await setup(page)
  await privateAccessMode(page)
  const saved = {
    id: 9,
    name: 'Verify customer consent',
    description: 'Check consent before using customer data.',
    activity_type: 'hybrid',
    owner: user,
    inherits_owner: false,
  }
  const sibling = { ...saved, id: 10, name: 'Validate retention limits' }
  let deletes = 0
  await page.route('**/api/use-cases/42/activities', (route) =>
    route.fulfill({ json: [saved, sibling] }),
  )
  await page.route('**/api/use-cases/42/activities/9', async (route) => {
    if (route.request().method() === 'PUT') {
      expect(route.request().postDataJSON()).toEqual({
        name: 'Verify consent records',
        description: saved.description,
        activity_type: 'hybrid',
        owner_override_id: user.id,
      })
      return route.fulfill({ json: { ...saved, name: 'Verify consent records' } })
    }
    deletes++
    return route.fulfill({ status: 204 })
  })
  await page.goto('/#use-cases/42?tab=activities')
  const edit = page.getByRole('button', { name: 'Edit Verify customer consent', exact: true })
  await expect(edit).toHaveClass(/row-icon-button/)
  await expect(edit.locator('svg')).toHaveCSS('width', '19px')
  await edit.click()
  const editor = page.getByRole('dialog', { name: 'Edit activity' })
  const name = editor.getByRole('textbox', { name: 'Name', exact: true })
  const submit = editor.getByRole('button', { name: 'Save changes' })
  await expect(name).toHaveValue(saved.name)
  await expect(submit).toBeEnabled()
  await expect(editor.getByRole('textbox', { name: 'Description' })).toHaveValue(saved.description)
  await expect(editor.getByRole('combobox', { name: 'Activity Type' })).toContainText('Hybrid')
  await expect(editor.getByRole('combobox', { name: 'Owner' })).toContainText('Laura de Vries')
  if (process.env.E2E_ARTIFACT_DIR) {
    await page.setViewportSize({ width: 1440, height: 900 })
    await mkdir(process.env.E2E_ARTIFACT_DIR, { recursive: true })
    await page.screenshot({
      path: `${process.env.E2E_ARTIFACT_DIR}/edit-activity-light-1440.png`,
      animations: 'disabled',
    })
  }
  await name.fill('  VALIDATE retention limits  ')
  await expect(name).toHaveAttribute('aria-invalid', 'true')
  await expect(editor.getByRole('alert')).toHaveText(
    'An Activity with this name already exists in this Use Case.',
  )
  await expect(submit).toBeDisabled()
  if (process.env.E2E_ARTIFACT_DIR) {
    for (const [width, theme] of [
      [1440, 'light'],
      [390, 'dark'],
    ]) {
      await page.setViewportSize({ width, height: 900 })
      await page.emulateMedia({ colorScheme: theme })
      await expect(page.locator('html')).toHaveAttribute('data-theme', theme)
      await editor.screenshot({
        path: `${process.env.E2E_ARTIFACT_DIR}/duplicate-activity-${theme}-${width}.png`,
        animations: 'disabled',
      })
    }
  }
  await name.fill('Verify consent records')
  await expect(editor.getByRole('alert')).toHaveCount(0)
  await submit.click()
  await expect(editor).toBeHidden()
  const row = page.getByRole('row', { name: /Verify consent records/ })
  await expect(row.getByRole('button', { name: 'Edit Verify consent records' })).toBeFocused()
  const remove = row.getByRole('button', { name: 'Delete Verify consent records' })
  await remove.click()
  const confirm = page.getByRole('dialog', { name: 'Delete?' })
  await expect(confirm).toContainText('Delete Verify consent records? This cannot be undone.')
  await expect(confirm.getByRole('button', { name: 'Cancel' })).toBeFocused()

  // Check the destructive confirmation at desktop and mobile widths in both themes.
  const artifacts = process.env.E2E_ARTIFACT_DIR
  if (artifacts) await mkdir(artifacts, { recursive: true })
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    await expect(page.locator('html')).toHaveAttribute('data-theme', theme)
    for (const width of [1440, 390]) {
      await page.setViewportSize({ width, height: 900 })
      if (artifacts)
        await page.screenshot({
          path: `${artifacts}/delete-activity-${theme}-${width}.png`,
          animations: 'disabled',
        })
    }
  }
  await confirm.getByRole('button', { name: 'Cancel' }).click()
  expect(deletes).toBe(0)
  await expect(remove).toBeFocused()
  await remove.click()
  await confirm.getByRole('button', { name: 'Delete', exact: true }).click()
  await expect(row).toBeHidden()
  await expect(page.getByRole('row', { name: /Validate retention limits/ })).toBeVisible()
  expect(deletes).toBe(1)
})

test('anonymous readers browse Activities and Data Explorer without signing in', async ({
  page,
}) => {
  test.setTimeout(120000)
  // An absent session uses public read routes while keeping authoring controls unavailable.
  const calls = await setup(page, { anonymous: true })
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  const artifactDir = process.env.E2E_ARTIFACT_DIR
  if (artifactDir) await mkdir(artifactDir, { recursive: true })
  await page.addInitScript(() => localStorage.setItem('marketplace-appearance', 'system'))
  for (const [width, height, theme] of [
    [1440, 900, 'light'],
    [1920, 1080, 'light'],
    [768, 1024, 'dark'],
    [390, 844, 'dark'],
  ]) {
    await page.setViewportSize({ width, height })
    await page.emulateMedia({ colorScheme: theme })
    await page.goto('/#use-cases/42')
    await expect(
      page.getByRole('heading', { name: 'Application Portfolio Optimisation', exact: true }),
    ).toBeVisible()
    await expect(page.locator('html')).toHaveAttribute('data-theme', theme)
    for (const [tab, query] of [
      ['Activities', 'activities'],
      ['Data Explorer', 'explorer'],
    ]) {
      const tabControl = page.getByRole('tab', { name: tab, exact: true })
      await tabControl.focus()
      await tabControl.press('Enter')
      const panel = page.getByRole('tabpanel', { name: tab, exact: true })
      await expect(panel).toBeVisible()
      if (query === 'activities') {
        await expect(panel.getByText('Validate application records', { exact: true })).toBeVisible()
        await expect(panel.getByRole('button', { name: 'Add activity' })).toHaveCount(0)
      } else {
        await expect(panel.locator('[role="alert"]')).toHaveCount(0)
        await expect(
          panel.getByText('Application Portfolio Optimisation', { exact: true }).first(),
        ).toBeVisible()
      }
      await expect(page.getByRole('dialog')).toHaveCount(0)
      await expect(page).toHaveURL(new RegExp(`tab=${query}$`))
      if (artifactDir)
        await page.screenshot({
          path: `${artifactDir}/guest-${query}-${theme}-${width}.png`,
          fullPage: true,
        })
      await page.reload()
      await expect(page.getByRole('tab', { name: tab, exact: true })).toHaveAttribute(
        'aria-selected',
        'true',
      )
    }
  }
  expect(calls.some((url) => url.pathname === '/api/public/use-cases/42/activities')).toBe(true)
  expect(calls.some((url) => url.pathname === '/api/public/use-cases/42/explorer')).toBe(true)
  expect(errors).toEqual([])
})
