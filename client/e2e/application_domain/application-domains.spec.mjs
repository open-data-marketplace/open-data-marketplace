import { mkdir, writeFile } from 'node:fs/promises'
import { test, expect, privateAccessMode } from '../fixtures/browser.mjs'

const directory =
  process.env.E2E_ARTIFACT_DIR ?? '../test-results/application-domain-table/screenshots'
const person = {
  id: 1,
  username: 'alice',
  firstname: 'Alice',
  lastname: 'Example',
  email: 'alice@example.test',
  role: 'admin',
  is_disabled: false,
  roles_and_responsibilities: [],
}
const bob = { ...person, id: 2, username: 'bob', firstname: 'Bob', role: 'guest' }
const initial = [
  {
    id: 10,
    name: 'Insurance',
    description:
      'Software supporting insurance activities, policy administration and customer service.',
    application_domain_owner_id: 1,
    parent_application_domain_id: null,
  },
  {
    id: 11,
    name: 'Claims',
    description: 'Applications supporting the handling and settlement of claims.',
    application_domain_owner_id: 2,
    parent_application_domain_id: 10,
  },
  {
    id: 12,
    name: 'Claims processing',
    description: 'Operational claims workflows.',
    application_domain_owner_id: 2,
    parent_application_domain_id: 11,
  },
  {
    id: 20,
    name: 'Banking',
    description: 'Software supporting banking activities and financial transactions.',
    application_domain_owner_id: 1,
    parent_application_domain_id: null,
  },
]

async function mockCatalogue(page, role = 'admin') {
  // Exercise the real application shell and API clients without changing the local development database.
  const state = {
    domains: initial.map((domain) => ({ ...domain })),
    failLoad: false,
    failSave: false,
    loading: false,
    writes: [],
  }
  await page.route('**/api/**', async (route) => {
    const request = route.request()
    const url = new URL(request.url())
    const path = url.pathname
    if (path === '/api/auth/session') return route.fulfill({ json: { ...person, role } })
    if (path === '/api/users/identities')
      return route.fulfill({
        json: [person, bob].filter((user) =>
          url.searchParams.getAll('ids').includes(String(user.id)),
        ),
      })
    if (path === '/api/users/search')
      return route.fulfill({
        json: {
          items: [person, bob].map((user) => ({
            id: user.id,
            display_name: `${user.firstname} ${user.lastname}`,
            email: user.email,
          })),
          total: 2,
        },
      })
    if (path.includes('/authorization/capabilities'))
      return route.fulfill({
        json: {
          resource_type: 'platform_administration',
          edit: role === 'admin',
          manage: role === 'admin',
          create: role === 'admin',
        },
      })
    if (path === '/api/source-systems')
      return route.fulfill({
        json: {
          items: [
            {
              id: 101,
              code: 'POLICY',
              name: 'Policy administration',
              source_type: 'database',
              environment: 'production',
              is_active: true,
              application_domain_id: 10,
              application_domain_name: 'Insurance',
              data_domain_id: null,
              data_domain_name: null,
              description: null,
              external_url: null,
              application_owner_id: null,
              asset_count: 0,
              created_at: '2025-01-01T00:00:00Z',
              updated_at: '2025-01-01T00:00:00Z',
            },
            {
              id: 102,
              code: 'CORE',
              name: 'Core banking',
              source_type: 'database',
              environment: 'production',
              is_active: true,
              application_domain_id: 20,
              application_domain_name: 'Banking',
              data_domain_id: null,
              data_domain_name: null,
              description: null,
              external_url: null,
              application_owner_id: null,
              asset_count: 0,
              created_at: '2025-01-01T00:00:00Z',
              updated_at: '2025-01-01T00:00:00Z',
            },
          ],
          total: 2,
        },
      })
    if (path.includes('/application-domains')) {
      if (request.method() === 'GET') {
        if (state.loading) await new Promise((resolve) => setTimeout(resolve, 700))
        return route.fulfill(
          state.failLoad
            ? { status: 503, json: { detail: 'Catalogue unavailable' } }
            : { json: state.domains },
        )
      }
      if (state.failSave)
        return route.fulfill({
          status: 409,
          json: { detail: 'The application domain could not be saved. Please retry.' },
        })
      if (request.method() === 'DELETE') {
        // Mirror branch deletion so overview refresh removes descendants as well.
        const deleted = new Set([Number(path.split('/').at(-1))])
        for (let level = 0; level < 3; level++)
          state.domains.forEach((domain) => {
            if (deleted.has(domain.parent_application_domain_id)) deleted.add(domain.id)
          })
        state.domains = state.domains.filter((domain) => !deleted.has(domain.id))
        return route.fulfill({ status: 204 })
      }
      const data = request.postDataJSON()
      state.writes.push(data)
      const id = request.method() === 'POST' ? 30 : Number(path.split('/').at(-1))
      const saved = { id, ...data }
      state.domains = [...state.domains.filter((domain) => domain.id !== id), saved]
      return route.fulfill({ status: request.method() === 'POST' ? 201 : 200, json: saved })
    }
    return route.fulfill({ json: [] })
  })
  return state
}

async function screenshot(page, name) {
  // Keep review artifacts separate from the reference designs under docs/design.
  await mkdir(directory, { recursive: true })
  // Capture the same document origin so fixed, offscreen skip links do not enter full-page images.
  await page.evaluate(() => window.scrollTo({ top: 0, left: 0, behavior: 'instant' }))
  await page.screenshot({ path: `${directory}/${name}.png`, fullPage: true })
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(
    true,
  )
}

for (const width of [390, 768, 1440, 1920]) {
  for (const theme of ['light', 'dark']) {
    test(`description column reading space: ${width} ${theme}`, async ({ page }, testInfo) => {
      // Narrative descriptions should receive more reading space than short ownership and count metadata.
      await page.setViewportSize({ width, height: 1000 })
      await page.addInitScript(
        (value) => localStorage.setItem('marketplace-appearance', value),
        theme,
      )
      const state = await mockCatalogue(page)
      const description =
        'Applications supporting policy administration, claims handling and customer service across life and non-life insurance. Teams use this domain to discover shared services, understand ownership and coordinate changes across customer-facing and operational systems.'
      state.domains[0].description = description
      await privateAccessMode(page)
      await page.goto('/#application-domains')
      await page.getByRole('button', { name: 'List view' }).click()
      const table = page.locator('.application-domain-table')
      await expect(table.locator('tbody tr')).toHaveCount(4)
      await expect(table.locator('tbody tr').first().locator('td').nth(2)).toHaveText(description)
      const geometry = await table.evaluate((element) => {
        const cells = [...element.querySelectorAll('thead th')].map(
          (cell) => cell.getBoundingClientRect().width,
        )
        const text = element.querySelector('.domain-description')
        return {
          columns: cells,
          descriptionHeight: text.getBoundingClientRect().height,
          rowHeight: element.querySelector('tbody tr').getBoundingClientRect().height,
          tableWidth: element.querySelector('table').getBoundingClientRect().width,
          viewport: innerWidth,
        }
      })
      await table.screenshot({ path: testInfo.outputPath('description-table.png') })
      await writeFile(testInfo.outputPath('geometry.json'), JSON.stringify(geometry, null, 2))
      expect(geometry.columns[2]).toBeGreaterThan(
        Math.max(geometry.columns[3], geometry.columns[4], geometry.columns[5]),
      )
      expect(geometry.columns[2]).toBeGreaterThan(geometry.columns[3] * 1.6)
      if (width >= 1440) {
        expect(geometry.columns[2]).toBeGreaterThan(400)
        expect(geometry.rowHeight).toBeLessThan(150)
      }
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
    })
  }
}

test('application-domain map visual states and contextual workflows', async ({ page }) => {
  // Capture the map against the supplied reference viewport while exercising its real controls.
  await page.setViewportSize({ width: 1365, height: 768 })
  await page.emulateMedia({ reducedMotion: 'no-preference' })
  await page.addInitScript(() => localStorage.setItem('marketplace-appearance', 'light'))
  await mockCatalogue(page)
  await privateAccessMode(page)
  await page.goto('/#application-domains')
  await expect(
    page.getByRole('heading', { name: 'Application domains at your organization', exact: true }),
  ).toBeVisible()
  const hero = page.locator('.marketplace-page-frame[data-page-frame] > .application-domains-hero')
  await expect(hero).toHaveAttribute('data-hero-family', 'application-domain')
  await expect(hero).toHaveCSS('background-image', /hero-application-domain/)
  await expect(hero.locator('.entity-hero-icon')).toBeVisible()
  await expect(hero.getByRole('button', { name: 'Create application domain' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Map view' })).toHaveAttribute(
    'aria-pressed',
    'true',
  )

  const capture = async (name) => {
    await mkdir(directory, { recursive: true })
    await page.locator('.application-domain-explorer__layout-status').waitFor({ state: 'hidden' })
    await expect(page.locator('.application-domain-explorer__layout-error')).toBeHidden()
    await page.evaluate(() => window.scrollTo({ top: 0, left: 0, behavior: 'instant' }))
    await page.screenshot({
      path: `${directory}/application-domain-explorer-${name}.png`,
      fullPage: false,
    })
  }

  await expect(page.getByRole('button', { name: /^Insurance\./ })).toBeVisible()
  await capture('map')
  const details = page.getByRole('complementary', {
    name: 'Selected application domain details',
  })
  const detailsSize = await details.evaluate((element) => ({
    content: element.scrollHeight,
    available: element.clientHeight,
  }))
  expect(detailsSize.content).toBeLessThanOrEqual(detailsSize.available)
  // Use the overview command before navigating to cards outside the initial readable focus.
  await page.getByRole('button', { name: 'Fit map to screen', exact: true }).click()
  await page.getByRole('button', { name: /^Banking\./ }).click()
  await capture('selected')
  await page.getByRole('button', { name: 'Collapse all' }).click()
  await capture('collapsed')
  await page.getByRole('button', { name: 'Expand all' }).click()
  await capture('expanded')

  await page.getByRole('button', { name: 'Actions for Insurance' }).click()
  await expect(page.getByRole('menu')).toBeVisible()
  await capture('context-menu')
  await page.getByRole('menuitem', { name: 'Edit domain' }).click()
  await expect(page.getByLabel('Name', { exact: false })).toHaveValue('Insurance')
  await capture('edit')
  await page.getByRole('button', { name: 'Cancel', exact: true }).click()

  // Returning from the editor remounts the map at its readable default around the selected Domain.
  await page.getByRole('button', { name: 'Fit map to screen', exact: true }).click()
  await page.getByRole('button', { name: 'Actions for Insurance' }).click()
  await page.getByRole('menuitem', { name: 'Add child domain' }).click()
  await expect(page.getByRole('heading', { name: 'Create application domain' })).toBeVisible()
  await page.locator('#application-domain-parent').click()
  await expect(page.getByRole('option', { name: 'Insurance', exact: true })).toHaveAttribute(
    'aria-selected',
    'true',
  )
  await capture('add-child')
  await page.getByRole('button', { name: 'Cancel', exact: true }).click()

  await page
    .getByRole('searchbox', { name: 'Search application domains' })
    .fill('Claims processing')
  await expect(page.getByRole('button', { name: /^Claims processing\./ })).toBeVisible()
  await capture('search')
  await page.getByRole('searchbox', { name: 'Search application domains' }).fill('')
  await page.getByRole('button', { name: 'List view' }).click()
  await expect(page.locator('tbody tr')).toHaveCount(4)
  await capture('list')
})

for (const viewport of [
  { width: 1920, height: 1080 },
  { width: 1440, height: 900 },
  { width: 1280, height: 800 },
  { width: 768, height: 1024 },
  { width: 390, height: 844 },
]) {
  for (const theme of ['light', 'dark']) {
    test(`${theme} ${viewport.width}: overview, create, edit, ownership and hierarchy`, async ({
      page,
    }) => {
      // Validate each layout and theme through the same business workflow.
      await page.setViewportSize(viewport)
      // Match the reference screenshots' standard motion preference independently of the host OS.
      await page.emulateMedia({ reducedMotion: 'no-preference' })
      await page.addInitScript(
        (appearance) => localStorage.setItem('marketplace-appearance', appearance),
        theme,
      )
      const errors = []
      page.on('pageerror', (error) => errors.push(error.message))
      const state = await mockCatalogue(page)
      await privateAccessMode(page)
      await page.goto('/#application-domains')
      await expect(
        page.getByRole('heading', {
          name: 'Application domains at your organization',
          exact: true,
        }),
      ).toBeVisible()
      await expect(page.getByRole('button', { name: 'Map view' })).toHaveAttribute(
        'aria-pressed',
        'true',
      )
      // The map lays out its hierarchy asynchronously before rendering the domain cards.
      await page.locator('.application-domain-explorer__layout-status').waitFor({ state: 'hidden' })
      await expect(page.getByRole('button', { name: /^Insurance\./ })).toBeVisible()
      // The toolbar should align with the shared hero spacing and clear both result views.
      const toolbar = page.getByRole('region', { name: 'Search and filter application domains' })
      await expect(toolbar).toHaveCSS('margin-block-start', '0px')
      const resultsGap = () =>
        toolbar.evaluate(
          (element) =>
            element.nextElementSibling.getBoundingClientRect().top -
            element.getBoundingClientRect().bottom,
        )
      await expect.poll(resultsGap).toBe(24)
      await screenshot(page, `${theme}-${viewport.width}-map`)
      await page.getByRole('button', { name: 'List view' }).click()
      await expect(page.locator('tbody tr')).toHaveCount(4)
      await expect.poll(resultsGap).toBe(24)
      // Keep the new catalogue reachable through both desktop and collapsed navigation.
      if (viewport.width <= 1250)
        await page.getByRole('button', { name: 'Toggle navigation' }).click()
      await page.getByRole('button', { name: 'More', exact: true }).click()
      await page.locator('.primary-navigation a[href="#application-domains"]').click()
      await expect(page.getByRole('link', { name: 'Insurance', exact: true })).toHaveAttribute(
        'href',
        '#application-domains/10',
      )
      await screenshot(page, `${theme}-${viewport.width}-overview`)
      await page.getByRole('button', { name: 'Create application domain', exact: true }).click()
      await expect(
        page.getByRole('heading', { name: 'Create application domain', exact: true }),
      ).toBeVisible()
      await expect(page.getByText('Domain icon', { exact: true })).toHaveCount(0)
      await page.getByLabel('Name', { exact: false }).fill('Pensions')
      await page
        .getByLabel('Description', { exact: true })
        .fill('Software supporting pension administration.')
      await page.locator('#application-domain-parent').click()
      await expect(page.getByRole('option', { name: /Claims processing/ })).toBeDisabled()
      await page.getByRole('option', { name: 'Insurance', exact: true }).click()
      await page.locator('#application-domain-owner').click()
      await page.getByRole('option', { name: /Bob Example/ }).click()
      await page.getByLabel('Name', { exact: false }).focus()
      await screenshot(page, `${theme}-${viewport.width}-create`)
      await page.getByRole('button', { name: 'Create application domain', exact: true }).click()
      await expect(page.locator('tbody tr')).toHaveCount(5)
      expect(state.writes[0]).toEqual({
        name: 'Pensions',
        description: 'Software supporting pension administration.',
        application_domain_owner_id: 2,
        parent_application_domain_id: 10,
      })
      await page.getByRole('button', { name: 'Edit Pensions', exact: true }).click()
      await expect(page.getByRole('heading', { name: 'Pensions', exact: true })).toBeVisible()
      await expect(page.getByRole('button', { name: 'Save changes' })).toBeDisabled()
      await page
        .getByLabel('Description', { exact: true })
        .fill('Updated pension administration responsibilities.')
      await screenshot(page, `${theme}-${viewport.width}-edit`)
      await page.getByRole('button', { name: 'Save changes' }).click()
      await expect(page.locator('tbody')).toContainText(
        'Updated pension administration responsibilities.',
      )
      await page.getByRole('button', { name: 'Delete Insurance', exact: true }).click()
      const dialog = page.getByRole('dialog')
      await expect(dialog.getByRole('button', { name: 'Cancel', exact: true })).toBeFocused()
      await screenshot(page, `${theme}-${viewport.width}-delete-dialog`)
      await page.keyboard.press('Escape')
      await expect(dialog).not.toBeVisible()
      await page.locator('summary[aria-label="alice\'s profile"]').click()
      await page.getByRole('link', { name: 'Manage application domains', exact: true }).click()
      await expect(page).toHaveURL(/#admin\/application-domains$/)
      await expect(
        page.getByRole('heading', {
          name: 'Application domains at your organization',
          exact: true,
        }),
      ).toBeVisible()
      expect(errors).toEqual([])
    })
  }
}

test('error, loading, empty, search, deletion retry and role states', async ({ page }) => {
  // Preserve drafts through failures and respect exact application-domain ownership.
  const state = await mockCatalogue(page)
  state.loading = true
  await privateAccessMode(page)
  await page.goto('/#application-domains')
  await page.getByRole('button', { name: 'List view' }).click()
  await expect(
    page.getByRole('status').filter({ hasText: 'Loading application domains' }),
  ).toBeVisible()
  await expect(page.locator('tbody tr')).toHaveCount(4)
  state.loading = false
  await page.getByRole('searchbox', { name: 'Search application domains' }).fill('nothing matches')
  await expect(
    page.getByRole('heading', { name: 'No application domains match your filters' }),
  ).toBeVisible()
  await page.getByRole('button', { name: 'Clear filters' }).click()
  await page.getByRole('button', { name: 'Edit Banking' }).click()
  await page.getByLabel('Description', { exact: true }).fill('An editable draft')
  state.failSave = true
  await page.getByRole('button', { name: 'Save changes' }).click()
  await expect(page.getByRole('alert')).toContainText('Please retry')
  await screenshot(page, 'save-error')
  await expect(page.getByLabel('Description', { exact: true })).toHaveValue('An editable draft')
  state.failSave = false
  await page.getByRole('button', { name: 'Save changes' }).click()
  await page.getByRole('button', { name: 'Delete Insurance', exact: true }).click()
  state.failSave = true
  await page
    .getByRole('dialog')
    .getByRole('button', { name: 'Delete application domain', exact: true })
    .click()
  await expect(page.getByRole('dialog').getByRole('alert')).toContainText('Please retry')
  state.failSave = false
  await page
    .getByRole('dialog')
    .getByRole('button', { name: 'Delete application domain', exact: true })
    .click()
  await expect(page.locator('tbody tr')).toHaveCount(1)
  state.failLoad = true
  await page.reload()
  await expect(page.getByRole('alert')).toContainText('could not be loaded')
  await screenshot(page, 'overview-error')
  state.failLoad = false
  state.domains = []
  await page.getByRole('button', { name: 'Retry loading application domains', exact: true }).click()
  await expect(
    page.getByRole('heading', { name: 'No application domains have been created' }),
  ).toBeVisible()
  await screenshot(page, 'empty')
  await page.unroute('**/api/**')
  await mockCatalogue(page, 'guest')
  await privateAccessMode(page)
  await page.reload()
  await expect(page.locator('tbody tr')).toHaveCount(4)
  await expect(
    page.getByRole('button', { name: 'Create application domain', exact: true }),
  ).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Edit Insurance', exact: true })).toBeEnabled()
  await expect(page.getByRole('button', { name: 'Edit Claims', exact: true })).toBeDisabled()
  await page.getByRole('button', { name: 'Edit Insurance', exact: true }).click()
  await expect(page.locator('#application-domain-owner')).toBeDisabled()
  await privateAccessMode(page)
  await page.goto('/#admin/application-domains')
  await expect(page.getByRole('heading', { name: 'Access denied' })).toBeVisible()
})
