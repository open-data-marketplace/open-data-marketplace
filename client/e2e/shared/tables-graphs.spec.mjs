import { mkdir, readFile, writeFile } from 'node:fs/promises'
import path from 'node:path'
import { test, expect } from '../fixtures/browser.mjs'

// Reuse the real isolated login and catalogue shell; deterministic read projections stress long content without writes.
const fixture = process.env.TABLE_GRAPH_FIXTURE
  ? JSON.parse(await readFile(process.env.TABLE_GRAPH_FIXTURE, 'utf8'))
  : null
const before = process.env.TABLE_GRAPH_BASELINE === '1'
const output = process.env.E2E_ARTIFACT_DIR ?? 'test-results/tables-graphs'
test.skip(
  !fixture,
  'Requires the established isolated MySQL fixture; do not use production records.',
)
let session
async function login(page) {
  // Authentication remains real; only the audited table/graph reads below have explicit synthetic projections.
  if (session) await page.context().addCookies(session.cookies)
  await page.goto('/#discover')
  if (!session) {
    await page.getByRole('button', { name: 'Sign in / Register', exact: true }).click()
    await page.locator('#username').fill(fixture.username)
    await page.locator('#password').fill('Fixture-Password9!')
    await page.getByRole('button', { name: 'Sign in', exact: true }).click()
    await expect(page.locator('.profile-menu summary')).toBeVisible()
    session = await page.context().storageState()
  }
}
const names = [
  'Employee',
  'Employment Contract',
  'Work Assignment',
  'Work Location',
  'Absence',
  'Reward',
  'Working Hours',
  'Organisational Unit',
  'Manager',
  'Team',
  'Position',
  'Worker',
  'Customer Relationship Management Business Capability',
]
const topology = (id, count = 13) => ({
  mode: 'glossary_model',
  glossary_id: id,
  nodes: Array.from({ length: count }, (_, i) => ({
    id: 80000 + i,
    name: names[i % names.length] + (i >= 13 ? ` ${i}` : ''),
    definition_preview: 'Existing isolated graph projection for viewport verification.',
    glossary_id: id,
    glossary_name: 'Public knowledge glossary',
    published_revision_id: 90000 + i,
    distance_from_root: 0,
    is_root: false,
    more_neighbors: 0,
  })),
  edges: Array.from({ length: Math.max(0, count - 1) }, (_, i) => ({
    id: 10000 + i,
    source_term_id: 80000,
    target_term_id: 80001 + i,
    relationship_type_id: 7,
    type_key: 'related_to',
    type_label: 'is related to',
    type_inverse_label: 'is related to',
    owning_glossary_id: id,
    direction: 'outgoing',
  })),
  total_nodes: count,
  total_edges: Math.max(0, count - 1),
  page_size: 200,
  truncation: { truncated: false, reasons: [], next_cursor: null },
})
async function capture(page, name, selector) {
  // Record real CSS pixel budgets and distinguish local table overflow from document overflow.
  await mkdir(output, { recursive: true })
  const data = await page.locator(selector).evaluate((element) => {
    const rect = (e) => {
      const r = e.getBoundingClientRect()
      return { x: r.x, y: r.y, width: r.width, height: r.height, bottom: r.bottom }
    }
    const table = element.matches('table') ? element : element.querySelector('table')
    const canvas = element.matches('.relationship-graph')
      ? element
      : element.querySelector('.relationship-graph')
    return {
      viewport: { width: innerWidth, height: innerHeight },
      scrollY,
      documentWidth: document.documentElement.scrollWidth,
      region: rect(element),
      table: table
        ? {
            width: table.getBoundingClientRect().width,
            columns: [...table.querySelectorAll('thead th')].map((e) => ({
              label: e.textContent.trim(),
              ...rect(e),
            })),
            rows: [...table.querySelectorAll('tbody tr')].slice(0, 20).map(rect),
            cellPadding: getComputedStyle(table.querySelector('td')).padding,
            layout: getComputedStyle(table).tableLayout,
            localOverflow:
              (table.closest('.marketplace-table-scroll') ?? element).scrollWidth -
              (table.closest('.marketplace-table-scroll') ?? element).clientWidth,
          }
        : null,
      graph: canvas
        ? {
            ...rect(canvas),
            visibleHeight: Math.max(
              0,
              Math.min(innerHeight, canvas.getBoundingClientRect().bottom) -
                Math.max(0, canvas.getBoundingClientRect().top),
            ),
            nodes: [...canvas.querySelectorAll('.graph-node')].map(rect),
            transform: canvas.querySelector('.graph-viewport')?.getAttribute('transform'),
          }
        : null,
    }
  })
  expect(data.documentWidth).toBeLessThanOrEqual(data.viewport.width + 1)
  await page.screenshot({ path: path.join(output, `${name}.png`) })
  await page.locator(selector).screenshot({ path: path.join(output, `${name}-component.png`) })
  await writeFile(path.join(output, `${name}.json`), JSON.stringify(data, null, 2))
  return data
}
for (const [width, height, theme] of [
  [1440, 900, 'light'],
  [1920, 1080, 'light'],
  [2560, 1440, 'light'],
  [1440, 900, 'dark'],
  ...(before
    ? []
    : [
        [768, 1024, 'light'],
        [390, 844, 'light'],
      ]),
]) {
  test(`table budgets and graph viewport ${width} ${theme}`, async ({ page }) => {
    await page.setViewportSize({ width, height })
    const errors = [],
      consoleErrors = [],
      unexpectedWrites = []
    page.on('console', (message) => {
      if (message.type() === 'error') consoleErrors.push(message.text())
    })
    page.on('request', (request) => {
      // Login/session transitions and effective-classification batch reads are not catalogue mutations.
      if (
        !['GET', 'HEAD', 'OPTIONS'].includes(request.method()) &&
        !request.url().includes('/classifications/effective/batch') &&
        !request.url().includes('/auth/')
      )
        unexpectedWrites.push(request.method() + ' ' + new URL(request.url()).pathname)
    })
    page.on('pageerror', (error) => errors.push(error.message))
    await page.addInitScript(
      (theme) => localStorage.setItem('marketplace-appearance', theme),
      theme,
    )
    await login(page)
    await page.evaluate((theme) => (document.documentElement.dataset.theme = theme), theme)
    const relationshipTypes = [
      {
        id: 501,
        glossary_id: fixture.glossary,
        key: 'derived_from_governed_enterprise_data_product',
        label: 'is derived from a governed enterprise information source',
        inverse_label: 'is the trusted information source for',
        description:
          'Indicates that the subject originates from an approved enterprise information source and is based on the object. The relationship retains the detailed business meaning for reviewers.',
        hierarchical: true,
        acyclic: true,
        allow_self: false,
        state: 'active',
        row_version: 1,
      },
      {
        id: 502,
        glossary_id: fixture.glossary,
        key: 'related_to',
        label: 'is related to',
        inverse_label: 'is related to',
        description: 'Indicates a general association between the subject and the object.',
        hierarchical: false,
        acyclic: false,
        allow_self: false,
        state: 'active',
        row_version: 1,
      },
    ]
    await page.route(`**/api/glossaries/${fixture.glossary}/relationship-types?**`, (route) =>
      route.fulfill({ json: relationshipTypes }),
    )
    await page.goto(`/#glossary/${fixture.glossary}/relationship-types`)
    await page.evaluate((theme) => (document.documentElement.dataset.theme = theme), theme)
    const types = page.getByRole('region', { name: 'Relationship types table', exact: true })
    await expect(types.locator('tbody tr')).toHaveCount(2)
    const typesData = await capture(
      page,
      `types-${width}-${theme}`,
      '[aria-label="Relationship types table"]',
    )
    if (!before) {
      expect(typesData.table.columns.at(-1).width).toBeLessThanOrEqual(130)
      expect(typesData.table.columns[0].width).toBeGreaterThan(
        typesData.table.columns.at(-1).width * 2,
      )
      // The bounded preview never removes the complete relationship meaning.
      const description = types.locator('details').first()
      await description.locator('summary').click()
      await expect(description).toHaveAttribute('open', '')
      await expect(description.locator('p')).toContainText('detailed business meaning')
      await description.locator('summary').click()

      await expect(
        types.getByRole('button', { name: /Edit relationship type/ }).first(),
      ).toBeEnabled()
    }
    await page.route('**/api/application-domains/1', (route) =>
      route.fulfill({
        json: {
          id: 1,
          name: 'Enterprise technology',
          description: 'Application-domain fixture',
          application_domain_owner_id: fixture.user,
          parent_application_domain_id: null,
          icon: 'network',
        },
      }),
    )
    await page.route('**/api/application-domains/1/custodians', (route) =>
      route.fulfill({
        json: {
          application_domain_owner: {
            id: fixture.user,
            display_name: 'Alexandra van der Enterprise Information Architecture',
            email: 'alexandra.enterprise.architecture@example.test',
          },
          assignments: [
            {
              id: 71,
              user: {
                id: fixture.user + 1,
                display_name: 'Christopher van Enterprise Technology',
                email: 'christopher.technology@example.test',
              },
              role: 'data_custodian',
              created_at: '2026-10-22T12:00:00Z',
            },
          ],
          permissions: { can_manage_custodians: true },
        },
      }),
    )
    await page.goto('/#application-domains/1/custodians')
    await expect(page.locator('.custodian-table tbody tr')).toHaveCount(2)
    const contacts = await capture(page, `custodians-${width}-${theme}`, '.custodian-table')
    if (!before) {
      expect(contacts.table.columns.at(-1).width).toBeLessThanOrEqual(138)
      expect(contacts.table.columns[0].width).toBeGreaterThan(
        contacts.table.columns.at(-1).width * 2,
      )
    }
    await page.goto('/#critical-data-elements')
    await expect(page.locator('.cde-term-link').first()).toBeVisible()
    const cdeData = await capture(page, `cde-${width}-${theme}`, '.cde-results-card')
    if (!before && width >= 1440) expect(cdeData.table.localOverflow).toBe(0)
    if (!before) {
      const cde = page.getByRole('link', { name: /View CDE / }).first()
      await expect(cde).toContainText('View CDE')
      await cde.focus()
      await page.keyboard.press('Enter')
      await expect(page).toHaveURL(/#critical-data-elements\/\d+/)
    }
    let count = 13,
      release
    await page.route(`**/api/glossaries/${fixture.glossary}/graph**`, async (route) => {
      if (release === null)
        await new Promise((resolve) => {
          release = resolve
        })
      await route.fulfill({ json: topology(fixture.glossary, count) })
    })
    await page.goto(`/#glossary/${fixture.glossary}/graph`)
    await expect(page.locator('.graph-node')).toHaveCount(13)
    // Start with readable names, then explicitly request the entire network overview.
    await expect
      .poll(() =>
        page
          .locator('.graph-node__label')
          .evaluateAll((labels) =>
            Math.min(
              ...labels.map(
                (label) => parseFloat(getComputedStyle(label).fontSize) * label.getScreenCTM().a,
              ),
            ),
          ),
      )
      .toBeGreaterThanOrEqual(13)
    await page.getByRole('button', { name: 'Fit graph to view', exact: true }).click()
    await expect
      .poll(() =>
        page.locator('.relationship-graph').evaluate((element) => {
          const area = element.getBoundingClientRect()
          return [...element.querySelectorAll('.graph-node')].every((node) => {
            const r = node.getBoundingClientRect()
            return (
              r.left >= area.left - 2 &&
              r.right <= area.right + 2 &&
              r.top >= area.top - 2 &&
              r.bottom <= area.bottom + 2
            )
          })
        }),
      )
      .toBe(true)

    await page.evaluate(() => scrollTo(0, 0))
    const graph = await capture(page, `graph-${width}-${theme}`, '.relationship-graph')
    if (!before) {
      expect(
        graph.graph.nodes.every(
          (node) =>
            node.x >= graph.graph.x - 2 &&
            node.x + node.width <= graph.graph.x + graph.graph.width + 2 &&
            node.y >= graph.graph.y - 2 &&
            node.bottom <= graph.graph.bottom + 2,
        ),
      ).toBe(true)
      expect(graph.graph.height).toBeGreaterThanOrEqual(240)
      if (width >= 1440) expect(graph.graph.visibleHeight / graph.graph.height).toBeGreaterThan(0.8)
    }
    if (!before && width <= 540)
      await expect(page.locator('.relationship-graph__minimap')).not.toBeVisible()
    const viewport = page.locator('.graph-viewport')
    const original = await viewport.getAttribute('transform')
    await page.getByRole('button', { name: 'Zoom in', exact: true }).click()
    await expect(viewport).not.toHaveAttribute('transform', original)
    const zoomed = await viewport.getAttribute('transform')
    const area = await page.locator('.relationship-graph').boundingBox()
    await page.mouse.move(area.x + 20, area.y + 20)
    await page.mouse.down()
    await page.mouse.move(area.x + 70, area.y + 50, { steps: 4 })
    await page.mouse.up()
    await expect(viewport).not.toHaveAttribute('transform', zoomed)
    const panned = await viewport.getAttribute('transform')
    await page.locator('.graph-node').first().click()
    await expect(page.locator('.graph-selection')).toBeVisible()
    expect(await viewport.getAttribute('transform')).toBe(panned)
    await page.getByRole('button', { name: 'Show as list', exact: true }).click()
    await expect(page.getByRole('table').first()).toBeVisible()
    await page.getByRole('button', { name: 'Show as graph', exact: true }).click()
    expect(await viewport.getAttribute('transform')).toBe(panned)
    if (!before) {
      count = 0
      release = null
      await page.goto('/#discover')
      await page.goto(`/#glossary/${fixture.glossary}/graph`)
      await expect(
        page.getByRole('status').filter({ hasText: 'Loading relationship graph' }),
      ).toBeVisible()
      await capture(page, `graph-loading-${width}-${theme}`, '.graph-card')
      await expect.poll(() => typeof release).toBe('function')
      release()
      await expect(
        page.getByText('This glossary has no published business terms to show in a graph yet.'),
      ).toBeVisible()
      await capture(page, `graph-empty-${width}-${theme}`, '.graph-card')
      count = 40
      release = undefined
      await page.goto('/#discover')
      await page.goto(`/#glossary/${fixture.glossary}/graph`)
      await expect(page.locator('.graph-node')).toHaveCount(40)
      await page.getByRole('button', { name: 'Fit graph to view', exact: true }).click()
      await page.evaluate(() => scrollTo(0, 0))
      const dense = await capture(page, `graph-dense-${width}-${theme}`, '.relationship-graph')
      expect(
        dense.graph.nodes.every(
          (node) =>
            node.x >= dense.graph.x - 2 &&
            node.x + node.width <= dense.graph.x + dense.graph.width + 2 &&
            node.y >= dense.graph.y - 2 &&
            node.bottom <= dense.graph.bottom + 2,
        ),
      ).toBe(true)
      // The same D3 canvas serves Business Term neighborhoods without changing their route or topology contracts.
      await page.route(`**/api/business-terms/${fixture.term}/graph?**`, (route) => {
        const data = topology(fixture.glossary)
        return route.fulfill({
          json: {
            mode: 'term_neighborhood',
            root_id: fixture.term,
            nodes: data.nodes.map((node, index) => ({
              ...node,
              id: index === 0 ? fixture.term : node.id,
              is_root: index === 0,
              distance_from_root: index === 0 ? 0 : 1,
            })),
            edges: data.edges.map((edge) => ({ ...edge, source_term_id: fixture.term })),
            limits: {
              depth: 3,
              node_limit: 100,
              edge_limit: 200,
              direction: 'both',
              relationship_type_ids: [],
            },
            truncation: data.truncation,
          },
        })
      })
      await page.goto(`/#business-terms/${fixture.term}/relationships`)
      await expect(page.locator('.graph-node')).toHaveCount(13)
      await page.getByRole('button', { name: 'Fit graph to view', exact: true }).click()
      await page.evaluate(() => scrollTo(0, 0))
      await capture(page, `term-graph-${width}-${theme}`, '.relationship-graph')
    }
    expect(errors).toEqual([])
    expect(consoleErrors).toEqual([])
    expect(unexpectedWrites).toEqual([])
    await writeFile(
      path.join(output, `verification-${width ?? 'manual'}-${theme ?? 'light'}.json`),
      JSON.stringify({ errors, consoleErrors, unexpectedWrites }, null, 2),
    )
  })
}

if (!before) {
  test('manual lineage read-only canvas inspection at desktop widths', async ({ page }) => {
    // Inspect the starting node without adding nodes, connections or submitting the builder.
    await login(page)
    const errors = [],
      consoleErrors = [],
      unexpectedWrites = []
    page.on('console', (message) => {
      if (message.type() === 'error') consoleErrors.push(message.text())
    })
    page.on('request', (request) => {
      // Login/session transitions and effective-classification batch reads are not catalogue mutations.
      if (
        !['GET', 'HEAD', 'OPTIONS'].includes(request.method()) &&
        !request.url().includes('/classifications/effective/batch') &&
        !request.url().includes('/auth/')
      )
        unexpectedWrites.push(request.method() + ' ' + new URL(request.url()).pathname)
    })
    page.on('pageerror', (error) => errors.push(error.message))
    for (const [width, height] of [
      [1440, 900],
      [1920, 1080],
      [2560, 1440],
    ]) {
      await page.setViewportSize({ width, height })
      await page.goto(`/#assets/${fixture.asset}/lineage/create`)
      await expect(page.locator('.custom-lineage-preview .vue-flow__node')).toHaveCount(1)
      await page.getByRole('button', { name: 'Fit to canvas', exact: true }).click()
      await page.locator('.custom-lineage-preview .vue-flow__node').click()
      await capture(page, `manual-lineage-${width}`, '.custom-lineage-preview')
    }
    expect(errors).toEqual([])
    expect(consoleErrors).toEqual([])
    expect(unexpectedWrites).toEqual([])
  })
}
