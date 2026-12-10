import { test, expect } from '../fixtures/browser.mjs'

const user = {
  id: 1,
  username: 'alice',
  firstname: 'Alice',
  lastname: 'Example',
  email: 'alice@example.test',
  is_disabled: false,
  roles_and_responsibilities: [],
  role: 'admin',
}
const glossary = {
  id: 34,
  name: 'Pensions',
  description: 'Pension vocabulary',
  domain_id: 10,
  glossary_owner_id: 1,
  status: 'public',
}
const domain = {
  id: 10,
  name: 'Life & Pensions',
  description: 'Pension data',
  functional_owner_id: 1,
  icon: 'database',
}
const baseTerm = {
  id: 261,
  kind: 'business_term',
  glossary_id: 34,
  name: 'Pension benefit',
  definition: 'An amount payable to a pension participant.',
  status: 'published',
  current: true,
  version: 1,
  archived: false,
  business_term_owner_id: 1,
  published_revision_id: 301,
  working_revision_id: 302,
  row_version: 3,
  created_at: '2026-10-20T10:00:00Z',
  updated_at: '2026-10-20T10:00:00Z',
  overview: {
    collection: { id: glossary.id, name: glossary.name },
    data_domain: { id: domain.id, name: domain.name },
    owner: { id: user.id, display_name: 'Alice Example' },
    related_terms: [{ id: 262, name: 'Pension contribution', glossary_id: glossary.id }],
    related_term_count: 2,
    usage: {
      business_object_count: 1,
      business_attribute_count: 0,
      data_product_count: 0,
      use_case_count: 2,
    },
  },
}

for (const width of [1440, 1920, 768, 390])
  for (const theme of ['light', 'dark'])
    test(`${width} ${theme}: Business Term Actions preserve archive, edit, and reporting`, async ({
      page,
    }) => {
      // Isolated API responses exercise the requested page without changing catalogue records.
      let term = { ...baseTerm }
      const reports = []
      const errors = []
      page.on('pageerror', (error) => errors.push(error.message))
      await page.setViewportSize({
        width,
        height: width === 390 ? 844 : width === 1920 ? 1080 : 900,
      })
      await page.addInitScript(
        (value) => localStorage.setItem('marketplace-appearance', value),
        theme,
      )
      await page.route('**/api/**', async (route) => {
        const request = route.request()
        const url = new URL(request.url())
        const apiPath = url.pathname.replace(/^\/api/, '')
        if (apiPath === '/config/public')
          return route.fulfill({
            json: {
              access_mode: 'private',
              authentication_enabled: true,
              registration_enabled: true,
            },
          })
        if (apiPath === '/auth/session') return route.fulfill({ json: user })
        if (apiPath === '/agent/readiness') return route.fulfill({ json: { ready: false } })
        if (apiPath === '/business-terms/261' && request.method() === 'GET')
          return route.fulfill({ json: term })
        if (apiPath === '/business-terms/261/linked-assets')
          return route.fulfill({
            json: {
              total: 3,
              items: [
                {
                  id: 501,
                  name: 'benefit_registry',
                  asset_type: 'Table',
                  asset_type_code: 'table',
                  qualified_name: 'catalogue.pensions.benefit_registry',
                },
                {
                  id: 502,
                  name: 'benefit_id',
                  asset_type: 'Column',
                  asset_type_code: 'column',
                  qualified_name: 'catalogue.pensions.benefit_registry.benefit_id',
                },
                {
                  id: 503,
                  name: 'pensions',
                  asset_type: 'Schema',
                  asset_type_code: 'schema',
                  qualified_name: 'catalogue.pensions',
                },
              ],
            },
          })
        if (apiPath === '/business-terms/261/published')
          return route.fulfill({ json: { id: 301, properties: [] } })
        if (apiPath === '/business-terms/261/revisions') return route.fulfill({ json: [] })
        if (apiPath === '/business-terms/261/reference-availability')
          return route.fulfill({ json: { can_create_virtual_reference: true } })
        if (apiPath === '/business-terms/261/reference-targets')
          return route.fulfill({
            json: {
              items: [
                {
                  id: 35,
                  name: 'Customer concepts',
                  domain_id: 10,
                  domain_name: domain.name,
                  owner_id: 1,
                  owner_name: 'Alice Example',
                  visibility: 'public',
                },
              ],
              total: 1,
            },
          })
        if (apiPath === '/business-terms/261/relationships')
          return route.fulfill({
            json: [
              {
                id: 100,
                direction: 'incoming',
                state: 'published',
                type_label: 'is related to',
                subject_term_id: 262,
                subject_name: 'Pension contribution',
                object_term_id: 261,
                object_name: baseTerm.name,
                is_critical: false,
              },
            ],
          })
        if (apiPath === '/business-terms/261/archive') {
          term = { ...term, archived: true, row_version: 4 }
          return route.fulfill({ json: term })
        }
        if (apiPath === '/glossaries/34') return route.fulfill({ json: glossary })
        if (apiPath === '/domains/10') return route.fulfill({ json: domain })
        if (apiPath === '/users/identities') return route.fulfill({ json: [user] })
        if (apiPath === '/authorization/capabilities')
          return route.fulfill({
            json: {
              resource_type: url.searchParams.get('resource_type'),
              create: true,
              edit: true,
              archive: true,
              restore: true,
              manage_relationships: false,
            },
          })
        if (apiPath === '/tags/entities/business_term/261')
          return route.fulfill({ json: { items: [], total: 0 } })
        if (apiPath === '/tags/entities/business_term/261/permissions')
          return route.fulfill({ json: { can_assign: false, contexts: [] } })
        if (apiPath === '/comments/entities/business_term/261')
          return route.fulfill({ json: { items: [], total: 0 } })
        if (apiPath === '/data-issues' && request.method() === 'POST') {
          reports.push(request.postDataJSON())
          return route.fulfill({
            status: 201,
            json: { reference: 'DI-TERM', data_domain: { id: 10, name: domain.name } },
          })
        }
        return route.fulfill({ status: 404, json: { detail: 'No fixture for this request.' } })
      })

      await page.goto('/#business-terms/261')
      await expect(page.getByRole('heading', { name: 'Pension benefit' })).toBeVisible()
      // The compact detail keeps its definition visible without the retired explanatory About card.
      await expect(page.getByRole('region', { name: 'Definition', exact: true })).toContainText(
        baseTerm.definition,
      )
      const actions = page.getByRole('button', { name: 'Actions' })
      const hero = page.locator('.marketplace-page-header')
      await expect(hero.locator('.domains-hero__description')).toHaveCount(0)
      await expect(page.getByRole('navigation', { name: 'Breadcrumb' })).toContainText(
        glossary.name,
      )
      // The concept glyph stays centered in its tile at every header width.
      const icon = hero.locator('.marketplace-page-header__leading .entity-hero-icon')
      const iconBox = await icon.boundingBox()
      const glyphBox = await icon.locator('svg').boundingBox()
      expect(glyphBox.x + glyphBox.width / 2).toBeCloseTo(iconBox.x + iconBox.width / 2)
      expect(glyphBox.y + glyphBox.height / 2).toBeCloseTo(iconBox.y + iconBox.height / 2)
      // Keep Actions at the catalogue edge and move the status onto the desktop title row.
      const heroBox = await hero.boundingBox()
      const actionBox = await actions.boundingBox()
      const titleBox = await hero.getByRole('heading', { level: 1 }).boundingBox()
      const badgesBox = await hero.locator('.business-term-hero-badges').boundingBox()
      expect(Math.abs(actionBox.x + actionBox.width - heroBox.x - heroBox.width)).toBeLessThan(2)
      if (width > 1023) expect(Math.abs(actionBox.y - heroBox.y)).toBeLessThan(2)
      if (width >= 768) {
        expect(badgesBox.x).toBeGreaterThan(titleBox.x + titleBox.width)
        expect(badgesBox.y + badgesBox.height / 2).toBeCloseTo(titleBox.y + titleBox.height / 2, 0)
      }
      const overview = page.locator('.business-term-overview-card')
      // Standard Terms belong to Glossaries, including the breadcrumb and Details label.
      if (width === 390) await page.locator('.app-breadcrumb__overflow summary').click()
      await expect(
        page.locator('.app-breadcrumb').getByRole('link', { name: 'Glossaries', exact: true }),
      ).toHaveAttribute('href', '#glossary')
      if (width === 390) await page.locator('.app-breadcrumb__overflow summary').click()
      await expect(page.locator('.app-breadcrumb a[href="#business-layer"]')).toHaveCount(0)
      await expect(page.locator('.business-term-overview-details dt')).toContainText(['Glossary'])
      await expect(
        page.locator('.business-term-overview-details dt').filter({ hasText: /^Collection$/ }),
      ).toHaveCount(0)
      await expect(overview.getByRole('region', { name: 'Details', exact: true })).toContainText(
        'Pension contribution',
      )
      await expect(overview.getByRole('status')).toContainText('A working draft exists.')
      await expect(page.getByRole('region', { name: 'Criticality by relationship' })).toContainText(
        'Not designated critical',
      )
      // Linked assets follow Details and expose catalogue links without edit controls.
      const linkedAssets = page.getByRole('region', { name: 'Linked data assets' })
      await expect(linkedAssets.getByRole('link', { name: 'benefit_registry' })).toHaveAttribute(
        'href',
        '#assets/501',
      )
      await expect(linkedAssets.getByRole('columnheader')).toHaveText([
        'Data asset',
        'Asset type',
        'Qualified path',
      ])
      await expect(linkedAssets.getByRole('row').nth(2)).toContainText('Column')
      await expect(linkedAssets.getByRole('row').nth(2)).toContainText(
        'catalogue.pensions.benefit_registry.benefit_id',
      )
      await expect(linkedAssets.getByRole('button')).toHaveCount(0)
      expect((await overview.boundingBox()).y).toBeLessThan((await linkedAssets.boundingBox()).y)
      expect((await linkedAssets.boundingBox()).y).toBeLessThan(
        (await page.getByRole('region', { name: 'Criticality by relationship' }).boundingBox()).y,
      )
      await expect(page.getByRole('region', { name: 'Usage' })).toContainText(
        'Linked to data products',
      )
      const history = page.locator('.business-term-history-card > summary')
      await expect(history).toContainText('Revision history')
      await history.click()
      await expect(page.getByText('No revision history available.')).toBeVisible()
      await history.click()
      await expect(page.getByText('No revision history available.')).toBeHidden()
      await expect(page.getByRole('region', { name: 'Comments' })).toBeVisible()
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(
        width,
      )
      await page.evaluate(() => window.scrollTo({ top: 0, behavior: 'instant' }))
      await page.screenshot({
        fullPage: true,
        path: test.info().outputPath('business-term-overview.png'),
      })
      await actions.click()
      const menu = page.getByRole('menu', { name: 'Business term actions' })
      await expect(menu.getByRole('menuitem', { name: 'Archive' })).toBeVisible()
      await expect(menu.getByRole('menuitem', { name: 'Edit business term' })).toBeVisible()
      await expect(menu.getByRole('menuitem', { name: 'Report an issue' })).toBeVisible()
      const box = await menu.boundingBox()
      expect(box.x).toBeGreaterThanOrEqual(0)
      expect(box.x + box.width).toBeLessThanOrEqual(width)
      await page.screenshot({ path: test.info().outputPath('business-term-actions-menu.png') })
      await page.keyboard.press('Escape')
      await expect(menu).toBeHidden()
      await expect(actions).toBeFocused()

      await actions.click()
      await menu.getByRole('menuitem', { name: 'Archive' }).click()
      await expect(page.getByText('This business term is archived.')).toBeVisible()
      await actions.click()
      await expect(menu.getByRole('menuitem', { name: 'Restore' })).toBeVisible()
      await menu.getByRole('menuitem', { name: 'Report an issue' }).click()
      const dialog = page.getByRole('dialog', { name: 'Report an issue' })
      await expect(dialog).toContainText('Pension benefit')
      await expect(dialog).toContainText('Life & Pensions')
      await page.screenshot({ path: test.info().outputPath('business-term-issue-dialog.png') })
      await dialog.getByRole('textbox', { name: 'What is wrong?' }).fill('Outdated definition')
      await dialog
        .getByRole('textbox', { name: 'Describe the issue' })
        .fill('The definition needs review.')
      await dialog.getByRole('button', { name: 'Submit issue' }).click()
      await expect(dialog).toBeHidden()
      await expect(page.getByRole('status').filter({ hasText: 'DI-TERM' })).toBeVisible()
      expect(reports[0].subjects).toEqual([
        { subject_type: 'business_term', subject_id: 261, role: 'PRIMARY' },
      ])
      expect(reports[0].data_domain_id).toBe(10)

      await actions.click()
      await menu.getByRole('menuitem', { name: 'Edit business term' }).click()
      await expect(page).toHaveURL(/#business-terms\/261\/edit$/)
      for (const kind of ['business_object', 'business_attribute']) {
        // The shared dialog keeps both concept kinds in their Collection context.
        term = { ...baseTerm, kind, overview: null, archived: false, working_revision_id: null }
        await page.goto('/#business-terms/261')
        await page.reload()
        if (width === 390) await page.locator('.app-breadcrumb__overflow summary').click()
        await expect(
          page
            .locator('.app-breadcrumb')
            .getByRole('link', { name: 'Business layer', exact: true }),
        ).toHaveAttribute('href', '#business-layer')
        if (width === 390) await page.locator('.app-breadcrumb__overflow summary').click()
        await page.getByRole('button', { name: 'Actions', exact: true }).click()
        await page.getByRole('menuitem', { name: 'Create virtual reference', exact: true }).click()
        const referenceDialog = page.getByRole('dialog', {
          name: 'Create virtual reference',
          exact: true,
        })
        await expect(
          referenceDialog.getByRole('heading', { name: 'Select target Collection', exact: true }),
        ).toBeVisible()
        await expect(referenceDialog).not.toContainText(/\bglossar(?:y|ies)\b/i)
        const search = referenceDialog.getByRole('searchbox', {
          name: 'Search Collections by name',
          exact: true,
        })
        await expect(search).toBeVisible()
        await search.focus()
        await expect(search).toBeFocused()
        await referenceDialog
          .getByRole('radio', { name: 'Select Customer concepts', exact: true })
          .check()
        await expect(
          referenceDialog.getByRole('button', { name: 'Import', exact: true }),
        ).toBeEnabled()
        await page.screenshot({ path: test.info().outputPath(`virtual-reference-${kind}.png`) })
        await page.keyboard.press('Escape')
        await expect(referenceDialog).toBeHidden()
      }
      expect(errors).toEqual([])
    })
