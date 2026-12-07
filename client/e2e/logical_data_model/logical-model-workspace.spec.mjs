import { mkdir } from 'node:fs/promises'
import { test, expect } from '../fixtures/browser.mjs'
import { diagramFixture } from '../../src/components/logical_data_model/logicalDiagramFixtures.ts'
import brandingDefaults from '../../src/services/generated/branding_defaults.json' with { type: 'json' }

const directory = process.env.E2E_ARTIFACT_DIR ?? '/tmp/marketplace-logical-workspace'

async function modelCatalogue(page) {
  // Use real page components and diagram layout while keeping catalogue reads independent of local authentication.
  const diagram = diagramFixture(3)
  diagram.model.name = 'Claims Logical Data Model'
  const model = { ...diagram.model, entity_count: 2, attribute_count: 4 }
  const entities = diagram.nodes.map((node) => ({
    id: node.logical_entity_id,
    logical_data_model_id: 3,
    name: node.name,
    code: node.code,
    definition: 'A published entity in the shared logical structure.',
    status: 'published',
    ordinal: node.ordinal,
    attribute_count: node.attributes.length,
    primary_identifier_attribute_count: node.attributes.filter((item) => item.is_primary_identifier)
      .length,
    foreign_identifier_attribute_count: node.attributes.filter((item) => item.is_foreign_identifier)
      .length,
  }))
  const attributes = diagram.nodes.flatMap((node) =>
    node.attributes.map((attribute) => ({
      ...attribute,
      logical_entity_id: node.logical_entity_id,
      entity: {
        id: node.logical_entity_id,
        logical_data_model_id: 3,
        name: node.name,
        code: node.code,
      },
      status: 'published',
    })),
  )
  const state = { fail: false, empty: false, hold: null }
  await page.route('**/api/**', async (route) => {
    const url = new URL(route.request().url())
    const path = url.pathname.replace('/api', '')
    if (path === '/branding/public')
      return route.fulfill({ json: { ...brandingDefaults, revision: 1 } })
    if (path === '/config/public')
      return route.fulfill({
        json: { access_mode: 'public', authentication_enabled: true, registration_enabled: true },
      })
    if (path === '/auth/session')
      return route.fulfill({
        json: {
          id: 1,
          username: 'reader',
          firstname: 'Catalogue',
          lastname: 'Reader',
          email: 'reader@example.test',
          role: 'guest',
          is_disabled: false,
          roles_and_responsibilities: [],
        },
      })
    if (path.startsWith('/logical-data-models/3/')) {
      if (state.hold) await state.hold
      if (state.fail) return route.fulfill({ status: 503, json: { detail: 'Unavailable' } })
      if (path.endsWith('/diagram')) return route.fulfill({ json: diagram })
      const items = state.empty ? [] : path.endsWith('/attributes') ? attributes : entities
      return route.fulfill({
        json: { model, selected_entity: null, items, total: items.length, offset: 0, limit: 25 },
      })
    }
    return route.fulfill({ json: [] })
  })
  return state
}

for (const [width, height] of [
  [1536, 1024],
  [1440, 900],
  [1920, 1080],
  [768, 1024],
  [390, 844],
]) {
  for (const theme of ['light', 'dark']) {
    test(`model views share the Marketplace hero, navigation and content at ${width} ${theme}`, async ({
      page,
    }) => {
      // Each route uses the same header geometry and a single horizontal navigation above its content card.
      await page.setViewportSize({ width, height })
      await page.addInitScript(
        (value) => localStorage.setItem('marketplace-appearance', value),
        theme,
      )
      await modelCatalogue(page)
      const errors = []
      const diagramModules = []
      page.on('request', (request) => {
        if (request.url().includes('/LogicalDataModelDiagram')) diagramModules.push(request.url())
      })
      page.on('pageerror', (error) => errors.push(error.message))
      await page.goto('/#logical-data-models/3/entities')
      await mkdir(directory, { recursive: true })
      let headerBounds
      for (const [view, label] of [
        ['entities', 'Entities'],
        ['diagram', 'Entity relationship diagram'],
        ['attributes', 'Attributes'],
      ]) {
        const navigation = page.getByRole('navigation', { name: 'Logical Data Model views' })
        await navigation.getByRole('link', { name: label, exact: true }).click()
        await expect(
          page.getByRole('heading', { name: 'Claims Logical Data Model', exact: true }),
        ).toBeVisible()
        await expect(navigation.locator('[aria-current="page"]')).toHaveText(label)
        const hero = page.locator('.entity-hero--bleed')
        const panel = page.getByRole('region', {
          name: 'Logical Data Model workspace',
          exact: true,
        })
        await expect(hero.locator('[aria-label="Breadcrumb"]')).toHaveAttribute(
          'data-breadcrumb-placement',
          'integrated',
        )
        await expect(hero).toHaveAttribute('data-hero-family', 'logical-data-model')
        expect(
          await hero.evaluate((element) => getComputedStyle(element).backgroundImage),
        ).toContain('hero-logical-data-models')
        const heroBox = await hero.boundingBox()
        expect(heroBox.x).toBe(0)
        expect(heroBox.width).toBe(width)
        if (!headerBounds) headerBounds = heroBox
        else expect(heroBox).toEqual(headerBounds)
        const navBox = await navigation.boundingBox()
        const panelBox = await panel.boundingBox()
        const selectedBox = await navigation.locator('[aria-current="page"]').boundingBox()
        expect(selectedBox.x).toBeGreaterThanOrEqual(navBox.x - 1)
        expect(selectedBox.x + selectedBox.width).toBeLessThanOrEqual(navBox.x + navBox.width + 1)
        expect(navBox.y).toBeGreaterThanOrEqual(heroBox.y + heroBox.height)
        expect(panelBox.y).toBeGreaterThan(navBox.y + navBox.height)
        expect(panelBox.x).toBeCloseTo(navBox.x, 0)
        expect(panelBox.width).toBeCloseTo(navBox.width, 0)
        const links = await navigation
          .locator('a')
          .evaluateAll((elements) => elements.map((element) => element.getBoundingClientRect().top))
        expect(new Set(links).size).toBe(1)
        expect(
          await page.evaluate(() => document.documentElement.scrollWidth - innerWidth),
        ).toBeLessThanOrEqual(1)
        if (view === 'diagram') {
          expect(diagramModules.length).toBeGreaterThan(0)
          await expect(panel.locator('.vue-flow__node')).toHaveCount(2)
          await expect(page.getByRole('button', { name: 'Fit to view', exact: true })).toBeEnabled()
          await page.getByRole('button', { name: 'Fit to view', exact: true }).click()
          const fitBox = await page
            .getByRole('button', { name: 'Fit to view', exact: true })
            .boundingBox()
          const exportBox = await page
            .getByRole('button', { name: 'Export', exact: true })
            .boundingBox()
          expect(exportBox.height).toBe(fitBox.height)
        } else {
          await expect(panel.locator('tbody tr')).toHaveCount(view === 'entities' ? 2 : 4)
          if (view === 'entities') expect(diagramModules).toHaveLength(0)
        }
        await page.screenshot({
          path: `${directory}/${view}-${width}-${theme}.png`,
          fullPage: true,
        })
      }
      // Off-screen mobile links scroll locally, and keyboard focus retains the shared visible outline.
      const navigation = page.getByRole('navigation', { name: 'Logical Data Model views' })
      const entities = navigation.getByRole('link', { name: 'Entities', exact: true })
      await entities.focus()
      await page.keyboard.press('Tab')
      await page.keyboard.press('Shift+Tab')
      await expect(entities).toBeFocused()
      expect(await entities.evaluate((element) => getComputedStyle(element).outlineStyle)).not.toBe(
        'none',
      )
      await entities.press('Enter')
      await expect(navigation.locator('[aria-current="page"]')).toHaveText('Entities')
      expect(errors).toEqual([])
    })
  }
}

test('model hero and navigation remain available during loading, empty results and retry', async ({
  page,
}) => {
  // Loading and recovery stay inside the content card without displacing the page-level navigation.
  const state = await modelCatalogue(page)
  let release
  state.hold = new Promise((resolve) => {
    release = resolve
  })
  await page.goto('/#logical-data-models/3/entities')
  await expect(page.getByText('Loading entities…')).toBeVisible()
  await expect(page.getByRole('navigation', { name: 'Logical Data Model views' })).toBeVisible()
  release()
  state.hold = null
  await expect(page.locator('tbody tr')).toHaveCount(2)
  state.empty = true
  await page.getByRole('link', { name: 'Attributes', exact: true }).click()
  await expect(page.getByText('No attributes yet')).toBeVisible()
  state.fail = true
  await page.getByRole('link', { name: 'Entities', exact: true }).click()
  await expect(page.getByRole('alert')).toContainText('could not be loaded')
  state.fail = false
  state.empty = false
  await page.getByRole('button', { name: 'Retry', exact: true }).click()
  await expect(page.locator('tbody tr')).toHaveCount(2)
})
