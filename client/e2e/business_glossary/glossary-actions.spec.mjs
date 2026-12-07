import { test, expect } from '../fixtures/browser.mjs'
import { businessTermsResponse } from '../fixtures/collection-members.mjs'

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
const domain = {
  id: 10,
  name: 'Life & Pensions',
  description: 'Pension data',
  functional_owner_id: 1,
  icon: 'database',
}
const glossary = {
  id: 34,
  name: 'Pensions',
  description: 'Pension arrangements, participation and retirement rights.',
  domain_id: 10,
  glossary_owner_id: 1,
  status: 'public',
}

for (const width of [1440, 1920, 768, 390])
  for (const theme of ['light', 'dark'])
    for (const collectionContext of [false, true])
      test(`${width} ${theme} Collection ${collectionContext}: Glossary Actions routes edits and reports`, async ({
        page,
      }) => {
        // Render the requested Glossary with normal client permissions and isolated API responses.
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
          if (apiPath === '/glossaries/34') return route.fulfill({ json: glossary })
          if (apiPath === '/domains') return route.fulfill({ json: [domain] })
          if (apiPath === '/users/identities') return route.fulfill({ json: [user] })
          if (apiPath === '/authorization/capabilities')
            return route.fulfill({
              json: {
                resource_type: url.searchParams.get('resource_type'),
                edit: url.searchParams.get('resource_type') === 'glossary',
                create: ['business_term', 'data_issue'].includes(
                  url.searchParams.get('resource_type'),
                ),
                manage_relationships: false,
              },
            })
          if (apiPath === '/business-terms')
            return route.fulfill({ json: businessTermsResponse(url, []) })
          if (apiPath === '/tags/entities/glossary/34')
            return route.fulfill({ json: { items: [], total: 0 } })
          if (apiPath === '/tags/entities/glossary/34/permissions')
            return route.fulfill({ json: { can_assign: false, contexts: [] } })
          if (apiPath === '/data-issues' && request.method() === 'POST') {
            reports.push(request.postDataJSON())
            return route.fulfill({
              status: 201,
              json: { reference: 'DI-GLOSSARY', data_domain: { id: 10, name: domain.name } },
            })
          }
          return route.fulfill({ status: 404, json: { detail: 'No fixture for this request.' } })
        })

        const detailRoute = collectionContext ? 'business-layer/collections/34' : 'glossary/34'
        await page.goto(`/#${detailRoute}`)
        await expect(page.getByRole('heading', { name: 'Pensions', exact: true })).toBeVisible()
        // Scoped inventories recover optional filters without leaving their Collection or glossary.
        const filters = page.locator('#glossary-term-filters')
        const disclosure = filters.locator('.marketplace-filter-panel__trigger')
        if (await disclosure.isVisible()) await disclosure.click()
        await expect(filters.locator('.marketplace-filter-panel__heading h2')).toHaveText('Filters')
        const clear = filters.getByRole('button', { name: 'Clear all', exact: true })
        await expect(clear).toHaveText('Clear all')
        await filters.locator('#glossary-term-sort').click()
        await page.getByRole('option', { name: 'Name (Z-A)', exact: true }).click()
        await filters.locator('#glossary-term-search').fill('No matching record')
        await clear.click()
        await expect(filters.locator('#glossary-term-search')).toHaveValue('No matching record')
        await expect(filters.locator('#glossary-term-sort')).toHaveText('Name (Z-A)')
        await expect(filters.locator('.marketplace-filter-panel__footer')).toContainText('in this')
        expect(new URL(page.url()).hash.split('?')[0]).toBe(`#${detailRoute}`)
        await page.screenshot({ path: test.info().outputPath('scoped-filter-panel.png') })
        if (await disclosure.isVisible()) await clear.press('Escape')
        const actions = page.getByRole('button', { name: 'Actions' }).first()
        await expect(actions).toBeVisible()
        await actions.click()
        const menu = page.getByRole('menu', {
          name: collectionContext ? 'Collection actions' : 'Glossary actions',
        })
        await expect(menu.getByRole('menuitem', { name: 'Edit Pensions' })).toBeVisible()
        await expect(menu.getByRole('menuitem', { name: 'Report an issue' })).toBeVisible()
        const menuBox = await menu.boundingBox()
        expect(menuBox.x).toBeGreaterThanOrEqual(0)
        expect(menuBox.x + menuBox.width).toBeLessThanOrEqual(width)
        await page.screenshot({ path: test.info().outputPath('glossary-actions-menu.png') })
        const termsActions = page
          .locator('[data-action-scope="collection"]')
          .getByRole('button', { name: 'Add / import', exact: true })
        await termsActions.click()
        const termsMenu = page.getByRole('menu', {
          name: collectionContext ? 'Objects & attributes actions' : 'Business terms actions',
          exact: true,
        })
        const singleItem = termsMenu.getByRole('menuitem', {
          name: collectionContext ? 'Add an object or attribute' : 'Add business term',
          exact: true,
        })
        await expect(singleItem).toBeVisible()
        await expect(
          termsMenu.getByRole('menuitem', {
            name: collectionContext ? 'Add objects & attributes (AI)' : 'Add multiple terms (AI)',
          }),
        ).toBeVisible()
        // Creation choices remain on one line without pushing the menu outside the viewport.
        const termsMenuBox = await termsMenu.boundingBox()
        expect(termsMenuBox.x).toBeGreaterThanOrEqual(0)
        expect(termsMenuBox.x + termsMenuBox.width).toBeLessThanOrEqual(width)
        for (const label of [
          termsActions.locator('span'),
          ...(await termsMenu.locator('.action-item > span').all()),
        ]) {
          const lines = await label.evaluate((element) => {
            const range = document.createRange()
            range.selectNodeContents(element)
            return range.getClientRects().length
          })
          expect(lines).toBe(1)
        }
        const transferTrigger = termsMenu.getByRole('menuitem', { name: 'Import / Export' })
        await expect(transferTrigger).toBeVisible()
        const addIcon = await singleItem.locator('svg').boundingBox()
        const transferIcon = await transferTrigger.locator('svg').first().boundingBox()
        expect(Math.abs(transferIcon.x - addIcon.x)).toBeLessThan(1)
        await transferTrigger.click()
        const transferMenu = page.getByRole('menu', { name: 'Glossary import and export' })
        await expect(transferMenu.getByRole('menuitem', { name: 'Import taxonomy' })).toBeVisible()
        await expect(
          transferMenu.getByRole('menuitem', { name: 'Export glossary to Excel' }),
        ).toBeVisible()
        await expect(
          transferMenu.getByRole('menuitem', { name: 'Import Excel glossary' }),
        ).toBeVisible()
        await page.screenshot({ path: test.info().outputPath('glossary-terms-actions-menu.png') })
        await page.keyboard.press('Escape')
        await page.keyboard.press('Escape')
        await expect(termsMenu).toBeHidden()
        await expect(termsActions).toBeFocused()

        await actions.click()
        await menu.getByRole('menuitem', { name: 'Report an issue' }).click()
        const dialog = page.getByRole('dialog', { name: 'Report an issue' })
        await expect(dialog).toContainText('Pensions')
        await expect(dialog).toContainText('Life & Pensions')
        await page.screenshot({ path: test.info().outputPath('glossary-issue-dialog.png') })
        await dialog.getByRole('textbox', { name: 'What is wrong?' }).fill('Outdated term')
        await dialog
          .getByRole('textbox', { name: 'Describe the issue' })
          .fill('The definition needs review.')
        await dialog.getByRole('button', { name: 'Submit issue' }).click()
        await expect(dialog).toBeHidden()
        await expect(page.getByRole('status').filter({ hasText: 'DI-GLOSSARY' })).toBeVisible()
        expect(reports[0].subjects).toEqual([
          { subject_type: 'glossary', subject_id: 34, role: 'PRIMARY' },
        ])
        expect(reports[0].data_domain_id).toBe(10)
        await actions.click()
        await menu.getByRole('menuitem', { name: 'Edit Pensions' }).click()
        await expect(page).toHaveURL(new RegExp(`#${detailRoute}/edit$`))
        expect(errors).toEqual([])
      })
