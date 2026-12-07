import { expect, test, privateAccessMode } from '../fixtures/browser.mjs'

for (const [name, width, height, theme] of [
  ['desktop-light', 1536, 1024, 'light'],
  ['desktop-dark', 1536, 1024, 'dark'],
  ['tablet-light', 900, 1100, 'light'],
  ['mobile-dark', 390, 844, 'dark'],
]) {
  for (const certify of [false, true]) {
    test(`product header save and certification permissions: ${name}, certify=${certify}`, async ({
      page,
    }) => {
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
            return route.fulfill({ status: 503, json: { detail: 'Temporary save failure' } })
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
      const productForm = page.locator('form#data-product-form')
      await expect(productForm).toHaveCount(1)
      await expect(productForm.locator('input[type="radio"]')).toHaveCount(certify ? 2 : 0)
      await expect(page.locator('#data-product-status')).toContainText('Published')
      await page.locator('#data-product-status').click()
      // Published products can advance or retire while preserving their publication history.
      await expect(
        page.getByRole('listbox', { name: 'Lifecycle status', exact: true }).getByRole('option'),
      ).toHaveText([/^Published/, /^Contained/, /^Retired/])
      await page.keyboard.press('Escape')
      await expect(page.locator('#data-product-status')).toContainText('Published')
      await page.locator('#data-product-status').click()
      await page
        .getByRole('listbox', { name: 'Lifecycle status', exact: true })
        .getByRole('option', { name: /^Contained/ })
        .click()
      if (certify)
        await page.getByRole('radio', { name: 'Not certified (No)', exact: true }).check()
      else await expect(page.locator('.certification-field')).toContainText('Certified')
      await page.locator('#data-product-name').fill('Customer 360 curated')
      await page.locator('.certification-field').scrollIntoViewIfNeeded()
      await page.screenshot({
        path: `test-results/form-repair-${name}-${certify}.png`,
        fullPage: true,
      })
      const save = page.locator('.data-product-editor__save')
      await save.click()
      await expect(page.getByRole('alert')).toContainText('Data product could not be saved')
      await expect(page.locator('#data-product-name')).toHaveValue('Customer 360 curated')
      await save.click()
      await expect(page).toHaveURL(/#products$/)
      expect(writes).toHaveLength(2)
      expect(writes[1]).toMatchObject({
        name: 'Customer 360 curated',
        status: 'contained',
        ...(certify ? { certification_status: false } : {}),
      })
      expect(errors).toEqual([])
    })
  }
}

for (const [name, width, height, theme] of [
  ['desktop-light', 1536, 1024, 'light'],
  ['desktop-dark', 1536, 1024, 'dark'],
  ['tablet-light', 900, 1100, 'light'],
  ['mobile-dark', 390, 844, 'dark'],
]) {
  test(`parent domain recovery, clearing and creation: ${name}`, async ({ page }) => {
    // The hierarchy chooser must recover independently, exclude descendants and preserve edits on save failure.
    await page.setViewportSize({ width, height })
    const errors = []
    page.on('pageerror', (error) => errors.push(error.message))
    const user = {
      id: 1,
      username: 'alice',
      firstname: 'Alice',
      lastname: 'Example',
      email: 'alice@example.test',
      role: 'admin',
      roles_and_responsibilities: [],
    }
    const domain = {
      id: 10,
      name: 'Finance',
      description: 'Financial reporting',
      functional_owner_id: 1,
      icon: 'chart-no-axes-combined',
      parent_domain_id: 11,
    }
    const domains = [
      domain,
      { ...domain, id: 11, name: 'Business', parent_domain_id: null },
      { ...domain, id: 12, name: 'Child domain', parent_domain_id: 10 },
    ]
    const writes = []
    let failedLookup = false
    await page.route('**/api/**', async (route) => {
      const request = route.request()
      const url = new URL(request.url())
      const path = url.pathname.replace('/api', '')
      if (
        (path === '/domains/10' || path === '/domains') &&
        ['PUT', 'POST'].includes(request.method())
      ) {
        const body = request.postDataJSON()
        writes.push(body)
        if (writes.length === 1)
          return route.fulfill({ status: 503, json: { detail: 'Domain could not be saved' } })
        const result = { id: request.method() === 'POST' ? 20 : 10, ...body }
        if (request.method() === 'PUT') Object.assign(domain, result)
        else domains.push(result)
        return route.fulfill({ status: request.method() === 'POST' ? 201 : 200, json: result })
      }
      if (path === '/domains' && !failedLookup) {
        failedLookup = true
        return route.fulfill({ status: 503, json: { detail: 'Hierarchy unavailable' } })
      }
      let body = []
      if (path === '/auth/session') body = user
      else if (path === '/authorization/capabilities')
        body = { resource_type: url.searchParams.get('resource_type'), edit: true }
      else if (path === '/admin/domains' || path === '/domains') body = domains
      else if (path === '/users/identities')
        body = [user].filter((person) => url.searchParams.getAll('ids').includes(String(person.id)))
      else if (path === '/users/search')
        body = {
          items: [
            { id: user.id, display_name: `${user.firstname} ${user.lastname}`, email: user.email },
          ],
          total: 1,
        }
      await route.fulfill({ json: body })
    })
    await privateAccessMode(page)
    await page.goto('/#admin/domains')
    await page.getByRole('button', { name: 'Edit Finance', exact: true }).click()
    await page.evaluate((mode) => {
      document.documentElement.dataset.theme = mode
    }, theme)
    const parent = page.getByRole('combobox', { name: 'Parent domain', exact: true })
    await expect(parent).toBeDisabled()
    await expect(parent).toContainText('Domain #11')
    await page.getByRole('button', { name: 'Retry loading parent domains', exact: true }).click()
    await expect(parent).toBeEnabled()
    await expect(parent).toContainText('Business')
    await parent.click()
    await expect(page.getByRole('option', { name: 'Finance', exact: true })).toHaveCount(0)
    await expect(page.getByRole('option', { name: 'Child domain', exact: true })).toHaveCount(0)
    await page.getByRole('option', { name: 'No parent (top-level)', exact: true }).click()
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
    ).toBe(true)
    await parent.focus()
    await page.screenshot({ path: `test-results/parent-domain-${name}.png`, fullPage: true })
    const save = page.getByRole('button', { name: 'Save changes', exact: true })
    await save.click()
    await expect(page.getByRole('alert')).toContainText('Domain could not be saved')
    await expect(parent).toContainText('No parent')
    await save.click()
    await expect(
      page.getByRole('heading', { name: 'Business domains at your organization', exact: true }),
    ).toBeVisible()
    expect(writes[1].parent_domain_id).toBeNull()
    await page.getByRole('button', { name: 'Create new domain', exact: true }).click()
    await page.locator('#domain-name').fill('Claims')
    await page.getByRole('combobox', { name: 'Parent domain', exact: true }).click()
    await page.getByRole('option', { name: 'Business', exact: true }).click()
    await page.getByRole('button', { name: 'Create domain', exact: true }).click()
    await expect(
      page.getByRole('heading', { name: 'Business domains at your organization', exact: true }),
    ).toBeVisible()
    expect(writes[2]).toMatchObject({ name: 'Claims', parent_domain_id: 11 })
    expect(errors).toEqual([])
  })
}
