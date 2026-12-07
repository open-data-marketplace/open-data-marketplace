import { expect, test, privateAccessMode } from '../fixtures/browser.mjs'

for (const [name, width, height, theme] of [
  ['desktop-light', 1536, 1024, 'light'],
  ['desktop-dark', 1536, 1024, 'dark'],
  ['tablet-light', 900, 1100, 'light'],
  ['mobile-dark', 390, 844, 'dark'],
]) {
  for (const certify of [true]) {
    test(`publication requirements: ${name}, certify=${certify}`, async ({ page }) => {
      // Exercise actual controls and transport while isolating catalogue fixtures from the live database.
      await page.setViewportSize({ width, height })
      const errors = []
      page.on('pageerror', (error) => errors.push(error.message))
      const user = {
        id: 1,
        username: 'alice',
        firstname: 'Alice',
        lastname: 'Example',
        email: 'alice@example.test',
        role: certify ? 'admin' : 'guest',
        roles_and_responsibilities: [],
      }
      const domain = {
        id: 10,
        name: 'Customer',
        description: 'Customer data',
        functional_owner_id: 1,
        icon: 'users',
      }
      const product = {
        id: 30,
        name: 'Customer 360',
        definition: 'Trusted customer data.',
        type: 'subject-oriented',
        status: 'published',
        update_frequency: 'daily',
        data_product_owner_id: 1,
        domain_id: 10,
        certification_status: true,
        icon: 'database',
        last_updated: '2026-10-13T10:00:00Z',
      }
      const writes = []
      await page.route('**/api/**', async (route) => {
        const request = route.request()
        const url = new URL(request.url())
        const path = url.pathname.replace('/api', '')
        if (path === '/data-products/30/ui-updates' && request.method() === 'PUT') {
          const body = request.postDataJSON()
          writes.push(body)
          if (writes.length === 1)
            return route.fulfill({
              status: 422,
              json: {
                detail:
                  'Cannot publish this data product. Link at least one data asset to this data product. The assigned data product owner must acknowledge ownership through My tasks.',
              },
            })
          return route.fulfill({ json: { ...product, ...body } })
        }
        let body = []
        if (path === '/auth/session') body = user
        else if (path === '/authorization/capabilities')
          body = {
            resource_type: url.searchParams.get('resource_type'),
            edit: true,
            create: true,
            manage_ownership: false,
            manage_assets: true,
            certify,
          }
        else if (path === '/authorization/capabilities/domains')
          body = {
            resource_type: url.searchParams.get('resource_type'),
            items: url.searchParams.getAll('domain_ids').map((id) => ({
              resource_id: Number(id),
              capabilities: {
                resource_type: url.searchParams.get('resource_type'),
                create: true,
                manage_ownership: false,
                certify,
              },
            })),
          }
        else if (path === '/authorization/capabilities/batch')
          body = { resource_type: url.searchParams.get('resource_type'), items: [] }
        else if (path === '/data-products/30') body = product
        else if (path === '/domains') body = [domain]
        else if (path === '/users/identities')
          body = [user].filter((person) =>
            url.searchParams.getAll('ids').includes(String(person.id)),
          )
        else if (path === '/users/search')
          body = {
            items: [
              {
                id: user.id,
                display_name: `${user.firstname} ${user.lastname}`,
                email: user.email,
              },
            ],
            total: 1,
          }
        else if (
          path === '/asset-types' ||
          path === '/source-systems' ||
          path.startsWith('/data-products/30/assets') ||
          path === '/data-products/30/available-assets'
        )
          body = { items: [], total: 0 }
        await route.fulfill({ json: body })
      })
      await privateAccessMode(page)
      await page.goto('/#products/30/edit')
      await expect(
        page.getByRole('heading', { name: 'Edit data product', exact: true }),
      ).toBeVisible()
      await page.evaluate((mode) => {
        document.documentElement.dataset.theme = mode
      }, theme)
      await page.locator('#data-product-name').fill('Customer 360 ready for publication')
      await page.locator('.data-product-editor__save').click()
      const warning = page.getByRole('alert')
      await expect(warning).toContainText('Link at least one data asset')
      await expect(warning).toContainText('acknowledge ownership through My tasks')
      await expect(warning).toBeFocused()
      await expect(page.locator('#data-product-name')).toHaveValue(
        'Customer 360 ready for publication',
      )
      expect(writes).toHaveLength(1)
      expect(writes[0]).toEqual({ name: 'Customer 360 ready for publication' })
      expect(
        await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
      ).toBe(true)
      await page.screenshot({
        path: `test-results/publication-warning-${name}.png`,
        fullPage: false,
      })
      expect(errors).toEqual([])
    })
  }
}
