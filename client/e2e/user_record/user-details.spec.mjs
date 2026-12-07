import { privateAccessMode } from '../fixtures/browser.mjs'
import { mkdir } from 'node:fs/promises'
import { expect, test } from '@playwright/test'

const user = {
  id: 7,
  username: 'alex',
  firstname: 'Alex',
  lastname: 'Example',
  email: 'alex@example.test',
  role: 'admin',
  roles_and_responsibilities: [],
}

const productPreview = Array.from({ length: 5 }, (_, index) => ({
  id: 100 + index,
  name: `Owned product ${index + 1}`,
  domain: { id: 2, name: 'Customer' },
  type: 'subject-oriented',
  status: 'published',
  last_updated: '2026-10-18T00:00:00Z',
}))

function detailResponse(empty = false) {
  return {
    user: {
      ...user,
      display_name: 'Alex Example',
      updated_at: '2026-10-19T00:00:00Z',
    },
    roles_and_responsibilities: empty
      ? { items: [], total: 0 }
      : {
          items: [
            {
              id: 1,
              role: 'steward',
              role_label: 'Steward',
              description: 'Responsible for data stewardship within the domain.',
              domain: { id: 2, name: 'Customer' },
            },
          ],
          total: 1,
        },
    data_products: empty ? { items: [], total: 0 } : { items: productPreview, total: 26 },
    use_cases: empty
      ? { items: [], total: 0 }
      : {
          items: [
            {
              id: 200,
              name: 'Customer insights',
              ownership_role: 'owner',
              domain: { id: 2, name: 'Customer' },
              status: 'active',
              updated_at: '2026-10-18T00:00:00Z',
            },
          ],
          total: 1,
        },
    data_assets: { items: [], total: 0 },
    glossaries: { items: [], total: 0 },
    business_terms: { items: [], total: 0 },
    source_systems: { items: [], total: 0 },
  }
}

async function setup(page, { empty = false, guest = false } = {}) {
  const calls = []
  const pageErrors = []
  let detailStatus = 200
  page.on('pageerror', (error) => pageErrors.push(error.message))
  await page.route('**/api/**', async (route) => {
    const url = new URL(route.request().url())
    const path = url.pathname.replace('/api', '')
    calls.push(url)
    let body = []
    if (path === '/auth/session') body = guest ? { ...user, id: 8, role: 'guest' } : user
    // The directory route checks platform authority before rendering the user list.
    else if (path === '/authorization/capabilities') body = { edit: true }
    else if (path === '/admin/users')
      body = { items: [user], total: 1, catalogue_total: 1, offset: 0, limit: 25 }
    else if (path === '/users') body = [user]
    else if (path === '/domains') body = []
    else if (path === '/users/7') {
      const detail = detailResponse(empty)
      if (guest) {
        // Match the server projection for a reader viewing another person's profile.
        Object.assign(detail.user, {
          email: null,
          role: null,
          is_disabled: null,
          last_login_at: null,
        })
      }
      body = detailStatus === 200 ? detail : { detail: 'User details are temporarily unavailable.' }
    } else if (path === '/users/7/owned-entities') {
      const offset = Number(url.searchParams.get('offset'))
      const items =
        offset === 0
          ? productPreview.concat(
              Array.from({ length: 20 }, (_, index) => ({
                ...productPreview[0],
                id: 105 + index,
                name: `Owned product ${index + 6}`,
              })),
            )
          : [{ ...productPreview[0], id: 126, name: 'Owned product 26' }]
      body = {
        collection: url.searchParams.get('collection'),
        items,
        total: 26,
        offset,
        limit: 25,
      }
    }
    await route.fulfill({ status: path === '/users/7' ? detailStatus : 200, json: body })
  })
  return {
    calls,
    pageErrors,
    setDetailStatus(status) {
      detailStatus = status
    },
  }
}

test('opens profiles from the user directory and paginates the filtered ownership list', async ({
  page,
}) => {
  const { calls, pageErrors } = await setup(page)
  await privateAccessMode(page)
  await page.goto('/#users')
  await expect(page.getByRole('heading', { name: 'Marketplace users' })).toBeVisible()

  await page.getByRole('link', { name: "View alex's profile" }).click()
  await expect(page).toHaveURL(/#users\/7$/)
  await expect(page.getByRole('heading', { name: 'Alex Example' })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Roles and responsibilities' })).toBeVisible()
  await expect(page.getByRole('link', { name: 'View all' }).first()).toHaveAttribute(
    'href',
    '#users/7/data-products',
  )

  const artifacts = process.env.E2E_ARTIFACT_DIR
  if (artifacts) await mkdir(artifacts, { recursive: true })
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    await expect(page.locator('html')).toHaveAttribute('data-theme', theme)
    for (const width of [1440, 1024, 390]) {
      await page.setViewportSize({ width, height: 1000 })
      expect(
        await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
      ).toBeTruthy()
      if (artifacts)
        await page.screenshot({
          path: `${artifacts}/user-details-${theme}-${width}.png`,
          fullPage: true,
          animations: 'disabled',
        })
      await page.getByRole('tab', { name: 'Data products 26', exact: true }).click()
      await expect(page.getByRole('heading', { name: 'Owned data products (26)' })).toBeVisible()
      await expect(page.getByRole('heading', { name: 'About', exact: true })).toHaveCount(0)
      await expect(page.getByRole('heading', { name: 'Roles and responsibilities' })).toHaveCount(0)
      await expect(page.getByRole('heading', { name: 'Owned use cases (1)' })).toHaveCount(0)
      await expect(page.getByRole('tabpanel')).toHaveAttribute(
        'aria-labelledby',
        'user-data-products-tab',
      )
      if (artifacts)
        await page.screenshot({
          path: `${artifacts}/user-details-products-${theme}-${width}.png`,
          fullPage: true,
          animations: 'disabled',
        })
      await page.getByRole('tab', { name: 'Use cases 1', exact: true }).click()
      await expect(page.getByRole('link', { name: 'Customer insights' })).toBeVisible()
      await expect(page.locator('.user-card')).toHaveCount(1)
      await page.getByRole('tab', { name: 'Roles & responsibilities', exact: true }).click()
      await expect(page.getByRole('heading', { name: 'Roles and responsibilities' })).toBeVisible()
      await expect(page.locator('.user-card')).toHaveCount(1)
      await page.getByRole('tab', { name: 'Overview', exact: true }).click()
      await expect(page.getByRole('heading', { name: 'About', exact: true })).toBeVisible()
      await expect(page.getByRole('heading', { name: 'Owned use cases (1)' })).toBeVisible()
    }
  }

  await page.getByRole('link', { name: 'View all' }).first().click()
  await expect(page).toHaveURL(/#users\/7\/data-products$/)
  await expect(page.getByRole('heading', { name: 'All data products (26)' })).toBeVisible()
  await expect(page.locator('.user-card')).toHaveCount(1)
  const firstPageRequest = calls.find((url) => url.pathname === '/api/users/7/owned-entities')
  expect(firstPageRequest?.searchParams.get('collection')).toBe('data-products')
  expect(firstPageRequest?.searchParams.get('offset')).toBe('0')
  await page.getByRole('button', { name: 'Next' }).click()
  await expect(page.getByRole('link', { name: 'Owned product 26' })).toBeVisible()
  expect(
    calls.some(
      (url) =>
        url.pathname === '/api/users/7/owned-entities' && url.searchParams.get('offset') === '25',
    ),
  ).toBeTruthy()
  await page.getByRole('tab', { name: 'Overview', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'About', exact: true })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'All data products (26)' })).toHaveCount(0)
  await page.getByRole('tab', { name: 'Data products 26', exact: true }).focus()
  await page.keyboard.press('ArrowLeft')
  await expect(
    page.getByRole('tab', { name: 'Roles & responsibilities', exact: true }),
  ).toBeFocused()
  await page.keyboard.press('End')
  await expect(page.getByRole('tab', { name: 'Data issues', exact: true })).toBeFocused()
  await page.keyboard.press('Home')
  await expect(page.getByRole('tab', { name: 'Overview', exact: true })).toBeFocused()
  await page.getByRole('tab', { name: 'Data products 26', exact: true }).click()
  await expect(page.getByRole('link', { name: 'Owned product 26' })).toBeVisible()
  expect(pageErrors).toEqual([])
})

test('shows empty user sections without rendering empty role or ownership cards', async ({
  page,
}) => {
  await setup(page, { empty: true })
  await privateAccessMode(page)
  await page.goto('/#users/7')

  await expect(page.getByRole('heading', { name: 'Alex Example' })).toBeVisible()
  await expect(
    page.getByText('No Marketplace-owned entities are assigned to this user.'),
  ).toBeVisible()
  await expect(page.locator('#user-roles')).toHaveCount(0)
  await expect(page.locator('.user-ownership-grid')).toHaveCount(0)
})

test('shows the user-detail error and recovers when retry succeeds', async ({ page }) => {
  const { setDetailStatus } = await setup(page)
  setDetailStatus(503)
  await privateAccessMode(page)
  await page.goto('/#users/7')

  await expect(page.getByRole('heading', { name: 'User details unavailable' })).toBeVisible()
  await expect(page.getByRole('alert')).toContainText('User details are temporarily unavailable.')
  setDetailStatus(200)
  await page.getByRole('button', { name: 'Retry' }).click()

  await expect(page.getByRole('heading', { name: 'Alex Example' })).toBeVisible()
})

for (const [width, height, appearance] of [
  [1440, 1000, 'light'],
  [390, 844, 'dark'],
]) {
  test(`Guest profile excludes private account fields at ${width} ${appearance}`, async ({
    page,
  }, testInfo) => {
    await setup(page, { guest: true })
    await privateAccessMode(page)
    await page.setViewportSize({ width, height })
    await page.addInitScript(
      (value) => localStorage.setItem('marketplace-appearance', value),
      appearance,
    )
    await page.goto('/#users/7')
    await expect(page.getByRole('heading', { name: 'Alex Example' })).toBeVisible()
    await expect(page.locator('.user-about')).toContainText('Full name')
    await expect(page.locator('.user-about')).not.toContainText(
      /Email|Marketplace access|Account|Last login/,
    )
    await expect(page.locator('a[href^="mailto:"]')).toHaveCount(0)
    await page.screenshot({ path: testInfo.outputPath('guest-profile.png'), fullPage: true })
  })
}
