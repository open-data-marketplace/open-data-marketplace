import { mkdir } from 'node:fs/promises'
import { expect, privateAccessMode, test } from '../fixtures/browser.mjs'

const user = {
  id: 1,
  username: 'alice',
  firstname: 'Alice',
  lastname: 'Editor',
  role: 'admin',
  roles_and_responsibilities: [],
}
const original = {
  id: 30,
  name: 'Customer 360',
  definition: 'Original definition',
  type: 'subject-oriented',
  status: 'build',
  update_frequency: 'daily',
  data_product_owner_id: 1,
  domain_id: 10,
  certification_status: false,
  icon: 'database',
  last_updated: '2026-11-19T09:00:00.123456',
}

for (const overlapping of [false, true]) {
  test(`reviews ${overlapping ? 'overlapping' : 'unrelated'} Product edits before retrying`, async ({
    page,
  }) => {
    // Serve the winning editor's newest snapshot only after the first draft is open.
    const theme = overlapping ? 'dark' : 'light'
    await page.setViewportSize(
      overlapping ? { width: 390, height: 844 } : { width: 1440, height: 900 },
    )
    await page.addInitScript((mode) => localStorage.setItem('marketplace-appearance', mode), theme)
    const latest = {
      ...original,
      definition: 'Definition saved by editor A',
      name: overlapping ? 'Name saved by editor A' : original.name,
      last_updated: '2026-11-19T09:00:30.654321',
    }
    const writes = []
    let reads = 0
    await page.route('**/api/**', async (route) => {
      const request = route.request()
      const url = new URL(request.url())
      const path = url.pathname.replace('/api', '')
      if (path === '/data-products/30/ui-updates') {
        const body = request.postDataJSON()
        writes.push({ body, revision: request.headers()['if-match'] })
        if (writes.length === 1) {
          return route.fulfill({
            status: 412,
            json: { detail: 'This Data Product changed while you were editing.' },
          })
        }
        return route.fulfill({ json: { ...latest, ...body } })
      }
      const capability = {
        edit: true,
        create: true,
        manage_assets: true,
        manage_ownership: true,
        certify: true,
      }
      let body = []
      if (path === '/auth/session') body = user
      else if (path === '/authorization/capabilities') body = capability
      else if (path === '/authorization/capabilities/domains') {
        body = { items: [{ resource_id: 10, capabilities: capability }] }
      } else if (path === '/data-products/30') {
        reads++
        if (reads === 2) return route.fulfill({ status: 503, json: { detail: 'Try again' } })
        body = reads === 1 ? original : latest
      } else if (path === '/domains') {
        body = [{ id: 10, name: 'Customer', icon: 'users', functional_owner_id: 1 }]
      } else if (path === '/users/identities') body = [user]
      else if (path.startsWith('/data-products/30/assets')) body = { total: 0, items: [] }
      await route.fulfill({ json: body })
    })
    await privateAccessMode(page)
    await page.goto('/#products/30/edit')
    const draftName = page.locator('#data-product-name')
    const save = page.locator('.data-product-editor__save')
    await draftName.fill('Name drafted by editor B')
    await save.click()

    // A failed recovery read still leaves the draft intact and offers a read-only retry.
    const review = page.getByRole('region', { name: 'Review concurrent edits' })
    await expect(
      page.getByText('This Data Product changed while you were editing.', { exact: false }),
    ).toBeFocused()
    await expect(draftName).toHaveValue('Name drafted by editor B')
    await expect(save).toBeDisabled()
    await review.getByRole('button', { name: 'Retry loading latest values' }).click()
    const reapply = review.getByRole('button', { name: 'Reapply draft' })
    const choice = review.getByLabel('Choose value for Name')
    if (overlapping) {
      await expect(review).toContainText('Name saved by editor A')
      await expect(reapply).toBeDisabled()
      await choice.selectOption('draft')
    } else {
      await expect(choice).toHaveCount(0)
    }
    await expect(review).toContainText('Name drafted by editor B')
    await expect(review).toContainText('Definition saved by editor A')
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
    const output = process.env.E2E_ARTIFACT_DIR
    if (output) {
      await mkdir(output, { recursive: true })
      await review.scrollIntoViewIfNeeded()
      await page.screenshot({ path: `${output}/product-conflict-${theme}.png` })
    }
    await reapply.click()
    await expect(draftName).toBeFocused()
    await expect(draftName).toHaveValue('Name drafted by editor B')
    await expect(page.locator('#data-product-definition')).toHaveValue(
      'Definition saved by editor A',
    )
    expect(writes).toHaveLength(1)

    // Apply the explicitly retained field with the new revision and no stale fields.
    await save.click()
    await expect(page).toHaveURL(/#products$/)
    expect(writes).toEqual([
      { body: { name: 'Name drafted by editor B' }, revision: `"${original.last_updated}"` },
      { body: { name: 'Name drafted by editor B' }, revision: `"${latest.last_updated}"` },
    ])
  })
}
