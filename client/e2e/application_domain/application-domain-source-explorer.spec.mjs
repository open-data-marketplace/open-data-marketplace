import { mkdir } from 'node:fs/promises'
import { test, expect } from '../fixtures/browser.mjs'

const directory = process.env.E2E_ARTIFACT_DIR ?? '/tmp/marketplace-source-explorer'
const user = {
  id: 1,
  username: 'owner',
  firstname: 'Alice',
  lastname: 'Owner',
  role: 'admin',
  email: 'owner@example.test',
  is_disabled: false,
  roles_and_responsibilities: [],
}
const domain = {
  id: 1,
  name: 'Data Management Domain',
  description: '',
  application_domain_owner_id: 1,
  parent_application_domain_id: null,
}
const source = (id, name) => ({
  id,
  code: `source_${id}`,
  name,
  source_type: 'mysql',
  is_active: true,
  application_domain_id: 1,
  application_domain_name: domain.name,
  data_domain_id: null,
  data_domain_name: null,
  application_owner_id: 1,
  asset_count: 0,
  description: 'Shared application data',
  environment: null,
  external_url: null,
  created_at: '2026-01-01T00:00:00Z',
  updated_at: '2026-01-01T00:00:00Z',
})

async function catalogue(page, { signedIn = false, canEdit = false, extra = [] } = {}) {
  // Mock catalogue identities, never mutate the running development database from UI tests.
  const state = {
    sources: [source(23, 'Customer Analytics Unity Catalog'), source(5, 'marketplace'), ...extra],
    failSave: false,
    writes: [],
  }
  await page.route('**/api/**', async (route) => {
    const request = route.request()
    const url = new URL(request.url())
    const path = url.pathname.replace('/api/public/', '/api/')
    const domains = [domain, ...(signedIn ? [{ ...domain, id: 2, name: 'Insurance' }] : [])]
    if (path === '/api/config/public')
      return route.fulfill({
        json: { access_mode: 'public', authentication_enabled: true, registration_enabled: true },
      })
    if (path === '/api/auth/session')
      return route.fulfill({
        json: signedIn ? { ...user, role: canEdit ? 'admin' : 'guest' } : null,
      })
    if (path === '/api/application-domains')
      return route.fulfill({
        json: domains.map((item) => ({
          ...item,
          source_system_count: state.sources.filter((s) => s.application_domain_id === item.id)
            .length,
        })),
      })
    if (path === '/api/application-domains/1') return route.fulfill({ json: domain })
    if (path === '/api/users/identities') return route.fulfill({ json: [user] })
    if (path === '/api/users/search')
      return route.fulfill({
        json: { items: [{ id: 1, display_name: 'Alice Owner', email: user.email }], total: 1 },
      })
    if (path === '/api/domains') return route.fulfill({ json: [] })
    if (path === '/api/source-systems/management-options')
      return route.fulfill({
        json: { can_create: true, allow_no_application_domain: true, application_domains: domains },
      })
    if (path === '/api/authorization/capabilities/batch')
      return route.fulfill({
        json: {
          resource_type: 'source_system',
          items: state.sources.map((s) => ({
            resource_id: s.id,
            capabilities: { resource_type: 'source_system', edit: canEdit },
          })),
        },
      })
    if (path === '/api/authorization/capabilities')
      return route.fulfill({
        json: { resource_type: 'source_system', edit: canEdit, manage: canEdit, create: canEdit },
      })
    if (path === '/api/application-domain-explorer/sources' || path === '/api/source-systems') {
      const offset = Number(url.searchParams.get('offset') ?? 0),
        limit = Number(url.searchParams.get('limit') ?? 100)
      return route.fulfill({
        json: { items: state.sources.slice(offset, offset + limit), total: state.sources.length },
      })
    }
    const match = /^\/api\/source-systems\/(\d+)$/.exec(path)
    if (match) {
      const existing = state.sources.find((item) => item.id === Number(match[1]))
      if (request.method() === 'PATCH') {
        if (state.failSave)
          return route.fulfill({ status: 409, json: { detail: 'Source update rejected. Retry.' } })
        const data = request.postDataJSON()
        state.writes.push(data)
        Object.assign(existing, data)
      }
      return route.fulfill({ json: existing })
    }
    return route.fulfill({ json: [] })
  })
  return state
}
async function capture(page, name) {
  await mkdir(directory, { recursive: true })
  await page.locator('.application-domain-explorer__layout-status').waitFor({ state: 'hidden' })
  await page.screenshot({
    path: `${directory}/${name}.png`,
    fullPage: true,
    animations: 'disabled',
  })
}

for (const [width, height] of [
  [1240, 768],
  [1440, 1000],
  [820, 1180],
  [390, 844],
])
  for (const theme of ['light', 'dark'])
    test(`source explorer ${width} ${theme}: four nodes, selection, navigation and search`, async ({
      page,
    }) => {
      await page.setViewportSize({ width, height })
      await page.addInitScript(
        (value) => localStorage.setItem('marketplace-appearance', value),
        theme,
      )
      await catalogue(page)
      await page.goto('/#application-domains')
      const nodes = page.locator('.vue-flow__node')
      await expect(nodes).toHaveCount(4)
      for (const node of await nodes.all()) await expect(node).toBeVisible()
      const menuTrigger = page.locator('.application-domain-node__menu-trigger').first()
      // Measure both boxes in one frame so a viewport animation cannot skew their offset.
      const menuIconOffset = await menuTrigger.evaluate((button) => {
        const trigger = button.getBoundingClientRect()
        const icon = button.querySelector('svg').getBoundingClientRect()
        return {
          x: Math.abs(trigger.x + trigger.width / 2 - icon.x - icon.width / 2),
          y: Math.abs(trigger.y + trigger.height / 2 - icon.y - icon.height / 2),
        }
      })
      expect(menuIconOffset.x).toBeLessThan(1)
      expect(menuIconOffset.y).toBeLessThan(1)
      const toggle = page.locator('.application-domain-node__toggle').first()
      // Generic button defaults must not distort the circular map control or displace its icon.
      async function expectCenteredToggle() {
        const offsets = await toggle.evaluate((button) => {
          // Measure both boxes in one frame while the map may be animating its viewport.
          const buttonBox = button.getBoundingClientRect()
          const chevronBox = button.querySelector('svg').getBoundingClientRect()
          return {
            shape: Math.abs(buttonBox.width - buttonBox.height),
            x: Math.abs(buttonBox.x + buttonBox.width / 2 - chevronBox.x - chevronBox.width / 2),
            y: Math.abs(buttonBox.y + buttonBox.height / 2 - chevronBox.y - chevronBox.height / 2),
          }
        })
        expect(offsets.shape).toBeLessThan(1)
        expect(offsets.x).toBeLessThan(1)
        expect(offsets.y).toBeLessThan(1)
      }
      await expect(toggle).toHaveAttribute('aria-expanded', 'true')
      await expectCenteredToggle()
      await toggle.hover()
      await expectCenteredToggle()
      await toggle.focus()
      await expect(toggle).toBeFocused()
      await toggle.press('Enter')
      await expect(nodes).toHaveCount(2)
      await expect(toggle).toHaveAttribute('aria-expanded', 'false')
      await expectCenteredToggle()
      await capture(page, `collapsed-toggle-${width}-${theme}`)
      await toggle.press('Enter')
      await expect(nodes).toHaveCount(4)
      await expect(toggle).toHaveAttribute('aria-expanded', 'true')
      await toggle.hover()
      await expectCenteredToggle()
      await expect(page.locator('.vue-flow__edge')).toHaveCount(3)
      // Whole-network bounds belong to the explicit overview; the default protects readable labels.
      await page.getByRole('button', { name: 'Fit map to screen', exact: true }).click()
      await expect
        .poll(() =>
          page.locator('.application-domain-explorer__canvas').evaluate((canvas) => {
            const bounds = canvas.getBoundingClientRect()
            return [...canvas.querySelectorAll('.vue-flow__node')].every((node) => {
              const box = node.getBoundingClientRect()
              return (
                box.left >= bounds.left &&
                box.top >= bounds.top &&
                box.right <= bounds.right + 1 &&
                box.bottom <= bounds.bottom + 1
              )
            })
          }),
        )
        .toBe(true)
      const canvas = await page.locator('.application-domain-explorer__canvas').boundingBox()
      for (const node of await nodes.all()) {
        const box = await node.boundingBox()
        expect(box.x).toBeGreaterThanOrEqual(canvas.x)
        expect(box.y).toBeGreaterThanOrEqual(canvas.y)
        expect(box.x + box.width).toBeLessThanOrEqual(canvas.x + canvas.width + 1)
        expect(box.y + box.height).toBeLessThanOrEqual(canvas.y + canvas.height + 1)
      }
      const rootBox = await page.locator('[data-id="virtual:enterprise-root"]').boundingBox()
      const domainBox = await page.locator('[data-id="domain:1"]').boundingBox()
      const sourceBoxes = await Promise.all(
        (await page.locator('.vue-flow__node-sourceSystem').all()).map((node) =>
          node.boundingBox(),
        ),
      )
      const center = (box) => box.x + box.width / 2
      expect(Math.abs(center(rootBox) - center(domainBox))).toBeLessThan(2)
      expect(
        Math.abs(center(domainBox) - (center(sourceBoxes[0]) + center(sourceBoxes[1])) / 2),
      ).toBeLessThan(2)
      await capture(page, `four-nodes-${width}-${theme}`)
      const card = page.getByRole('button', { name: 'marketplace. Source system.', exact: true })
      const viewport = page.locator('.vue-flow__transformationpane')
      const position = await viewport.getAttribute('style')
      await card.click()
      await expect(
        page.getByRole('complementary', { name: 'Selected source system details' }),
      ).toContainText('marketplace')
      await expect(viewport).toHaveAttribute('style', position)
      await capture(page, `source-selection-${width}-${theme}`)
      await page
        .getByRole('button', { name: 'Actions for source system marketplace', exact: true })
        .click()
      await expect(page.getByRole('menuitem', { name: 'Edit source system' })).toHaveCount(0)
      await expect(page.getByRole('menuitem', { name: 'View source system' })).toBeFocused()
      await capture(page, `source-menu-${width}-${theme}`)
      await page.getByRole('menuitem', { name: 'View source system' }).press('Escape')
      await expect(
        page.getByRole('button', { name: 'Actions for source system marketplace', exact: true }),
      ).toBeFocused()
      await page.getByRole('button', { name: 'View source-system details' }).click()
      await expect(page).toHaveURL(/#source-systems\/5$/)
      await expect(
        page.getByRole('heading', { name: 'marketplace', exact: true }).first(),
      ).toBeVisible()
      // Source breadcrumbs follow source identity; browser history returns to the originating map.
      await page.goBack()
      await expect(page).toHaveURL(/#application-domains$/)
      await page
        .getByRole('searchbox', { name: 'Search application domains' })
        .fill('Unity Catalog')
      await expect(page.locator('.source-system-node')).toHaveCount(1)
      await expect(
        page.getByRole('button', { name: 'Customer Analytics Unity Catalog. Source system.' }),
      ).toBeVisible()
      await capture(page, `source-search-${width}-${theme}`)
      await page.getByRole('searchbox', { name: 'Search application domains' }).fill('')
      await page.getByRole('button', { name: 'Collapse all', exact: true }).click()
      await expect(page.locator('.source-system-node')).toHaveCount(0)
      await capture(page, `collapsed-${width}-${theme}`)
      await page.getByRole('button', { name: 'Expand all', exact: true }).click()
      await expect(page.locator('.source-system-node')).toHaveCount(2)
      await page.getByRole('button', { name: 'List view', exact: true }).click()
      await expect(page.getByRole('columnheader', { name: 'Source systems' })).toBeVisible()
      await capture(page, `list-${width}-${theme}`)
      await page.getByRole('button', { name: 'Map view', exact: true }).click()
      await expect(page.locator('.source-system-node')).toHaveCount(2)
      await page.getByRole('button', { name: 'Zoom in', exact: true }).click()
      await page.getByRole('button', { name: 'Zoom out', exact: true }).click()
      await page.getByRole('button', { name: 'Fit map to screen', exact: true }).click()
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
    })

test('authorized source edit, domain reassignment, detach and retry use existing management APIs', async ({
  page,
}) => {
  await page.setViewportSize({ width: 1440, height: 1000 })
  const state = await catalogue(page, { signedIn: true, canEdit: true })
  await page.goto('/#application-domains')
  await page
    .getByRole('button', { name: 'Actions for Data Management Domain', exact: true })
    .click()
  await capture(page, 'domain-menu')
  await page.keyboard.press('Escape')
  await page
    .getByRole('button', { name: 'Actions for source system marketplace', exact: true })
    .click()
  await page.getByRole('menuitem', { name: 'Edit source system', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Edit source system' })
  await expect(dialog).toBeVisible()
  await capture(page, 'source-edit-dialog')
  await dialog.getByLabel('Name', { exact: false }).first().fill('Renamed marketplace')
  await dialog.getByRole('button', { name: 'Save changes', exact: true }).click()
  await expect(dialog).toHaveCount(0)
  await expect(
    page.getByRole('button', { name: 'Renamed marketplace. Source system.' }),
  ).toBeVisible()
  await page.getByRole('button', { name: 'Actions for source system Renamed marketplace' }).click()
  await page.getByRole('menuitem', { name: 'Change application domain' }).click()
  await dialog.getByRole('combobox', { name: 'Application Domain (optional)', exact: true }).click()
  await page.getByRole('option', { name: 'Insurance', exact: true }).click()
  await dialog.getByRole('button', { name: 'Save changes', exact: true }).click()
  await expect(dialog).toHaveCount(0)
  expect(state.writes.at(-1).application_domain_id).toBe(2)
  await expect(page.getByRole('button', { name: /^Data Management Domain\./ })).toHaveAttribute(
    'aria-label',
    /1 associated source system/,
  )
  await expect(
    page.getByRole('button', { name: 'Renamed marketplace. Source system.' }),
  ).toBeVisible()
  await page.getByRole('button', { name: 'Actions for source system Renamed marketplace' }).click()
  await page.getByRole('menuitem', { name: 'Remove from application domain' }).click()
  state.failSave = true
  await page.getByRole('button', { name: 'Remove association', exact: true }).click()
  await expect(page.getByRole('alert')).toContainText('Source update rejected')
  state.failSave = false
  await page.getByRole('button', { name: 'Actions for source system Renamed marketplace' }).click()
  await page.getByRole('menuitem', { name: 'Remove from application domain' }).click()
  await page.getByRole('button', { name: 'Remove association', exact: true }).click()
  await expect(
    page.getByRole('button', { name: 'Renamed marketplace. Source system.' }),
  ).toHaveCount(0)
  expect(state.writes.at(-1)).toEqual({ application_domain_id: null })
})

test('large groups expand progressively and unassigned search never creates a false association', async ({
  page,
}) => {
  await catalogue(page, {
    extra: [
      ...Array.from({ length: 15 }, (_, i) => source(100 + i, `Extra source ${i}`)),
      { ...source(999, 'Unassigned payments'), application_domain_id: null },
    ],
  })
  await page.goto('/#application-domains')
  await expect(page.locator('.source-system-node')).toHaveCount(8)
  // The bounded expansion card may sit beyond the initial readable focus in a wide source group.
  await page.getByRole('button', { name: 'Fit map to screen', exact: true }).click()
  await page.getByRole('button', { name: /Show 8 more/ }).click()
  await expect(page.locator('.source-system-node')).toHaveCount(16)
  await page
    .getByRole('searchbox', { name: 'Search application domains' })
    .fill('Unassigned payments')
  await expect(page.locator('.source-system-node')).toHaveCount(0)
  await page
    .getByRole('region', { name: 'Unassigned source search results' })
    .getByRole('button', { name: 'Unassigned payments' })
    .click()
  await expect(
    page.getByRole('complementary', { name: 'Selected source system details' }),
  ).toContainText('No Application Domain')
})
