import { readFile, mkdir } from 'node:fs/promises'
import path from 'node:path'
import { test, expect } from '../fixtures/browser.mjs'
const fixturePath = process.env.MARKETPLACE_CDE_FIXTURE
const output = path.resolve(
  process.env.MARKETPLACE_CDE_SCREENSHOTS ?? '../docs/design/implemented/cde',
)
let fixture
test.skip(!fixturePath, 'requires isolated prepare_cde_ui fixture')
test.beforeAll(async () => {
  // Real identities and catalogue references come only from the guarded development fixture.
  if (fixturePath) fixture = JSON.parse(await readFile(fixturePath, 'utf8'))
  await mkdir(output, { recursive: true })
})
async function session(
  browser,
  role = 'admin',
  viewport = { width: 1440, height: 1000 },
  dark = false,
) {
  // Server sessions and scoped responsibilities remain authoritative for every interaction.
  const context = await browser.newContext({ viewport, colorScheme: dark ? 'dark' : 'light' })
  await context.addCookies([
    {
      name: 'marketplace_session',
      value: fixture.sessions[role],
      domain: '127.0.0.1',
      path: '/',
      httpOnly: true,
      sameSite: 'Lax',
    },
  ])
  const page = await context.newPage()
  await page.addInitScript(
    (theme) => localStorage.setItem('marketplace-appearance', theme),
    dark ? 'dark' : 'light',
  )
  const errors = []
  page.on('pageerror', (e) => errors.push(e.message))
  return { context, page, errors }
}
async function shot(page, name) {
  // Capture original browser pixels after data settles, without changing reference designs.
  await page.evaluate(() => window.scrollTo(0, 0))
  await page.screenshot({
    path: path.join(output, name),
    fullPage: (await page.locator('dialog[open]').count()) === 0,
  })
}
async function select(page, id, label) {
  // The shared searchable selector uses a native accessible combobox and bounded remote results.
  await page.locator(`#${id}`).click()
  const search = page.locator(`#${id}-search`)
  if (await search.isVisible().catch(() => false)) await search.fill(label)
  await page.getByRole('option', { name: label, exact: false }).first().click()
}
async function overview(page) {
  // Wait for actual rows and counts, never a screenshot of a loading placeholder.
  await page.goto('/#critical-data-elements')
  await expect(page.getByRole('table')).toBeVisible()
}
async function detail(page, index = 0) {
  // A stable API identifier opens the existing designation independently of current sort order.
  await page.goto(`/#critical-data-elements/${fixture.cdes[index]}`)
  await expect(page.getByRole('heading', { name: 'Business Term definition' })).toBeVisible()
}
test('overview, filters, sorting, pagination and preserved navigation', async ({ browser }) => {
  const { context, page, errors } = await session(browser)
  try {
    await overview(page)
    await shot(page, 'cde-overview-implemented.png')
    await page.getByRole('button', { name: 'Next', exact: true }).click()
    await expect(page).toHaveURL(/offset=10/)
    await expect(page.getByText(/Showing 11/)).toBeVisible()
    await page.getByRole('button', { name: 'Previous', exact: true }).click()
    await page.locator('#cde-search').fill('Policy')
    await expect(page.locator('tbody tr')).toHaveCount(1)
    await page.getByRole('link', { name: 'View CDE Policy Number' }).click()
    await expect(page.getByRole('heading', { name: 'Business Term definition' })).toBeVisible()
    await page.getByRole('link', { name: 'Back to CDEs' }).click()
    await expect(page.locator('#cde-search')).toHaveValue('Policy')
    await page.locator('#cde-search').fill('no-such-business-term')
    await expect(page.getByText('No Critical Data Elements match your filters.')).toBeVisible()
    await page.getByRole('button', { name: 'Clear all', exact: true }).click()
    await expect(page.getByRole('table')).toBeVisible()
    await select(page, 'cde-sort', 'Business term (A–Z)')
    await expect(page).toHaveURL(/sort=name-asc/)
    await page.getByRole('radio', { name: 'Enterprise', exact: true }).check()
    await expect(page.locator('tbody tr')).toHaveCount(2)
    expect(errors).toEqual([])
  } finally {
    await context.close()
  }
})
test('administrator creates domain and enterprise proposals and sees duplicate conflicts', async ({
  browser,
}) => {
  const { context, page, errors } = await session(browser)
  try {
    await overview(page)
    await page.getByRole('button', { name: 'Designate CDE', exact: true }).click()
    await select(page, 'cde-term', 'Policy Number')
    await select(page, 'cde-domain', 'Customer Analytics')
    await page
      .locator('#cde-justification')
      .fill(
        'Policy identifiers must be reliable across customer servicing and regulatory reporting.',
      )
    await page
      .locator('#cde-impact')
      .fill('Incorrect identifiers could delay claims and cause customer privacy breaches.')
    await page.locator('#cde-review').fill('2027-01-15')
    await shot(page, 'cde-create-domain-implemented.png')
    await page.getByRole('button', { name: 'Save as proposed', exact: true }).click()
    await expect(page.getByRole('dialog')).toHaveCount(0)
    await expect(page.locator('.tag-notice')).toContainText('designated')
    await page.getByRole('button', { name: 'Designate CDE', exact: true }).click()
    await select(page, 'cde-term', 'Customer Identifier')
    await page.getByRole('radio', { name: /Enterprise CDE/ }).check()
    await page
      .locator('#cde-justification')
      .fill('Enterprise customer identity supports consistent governed reporting across domains.')
    await shot(page, 'cde-create-enterprise-implemented.png')
    await page.getByRole('button', { name: 'Save as proposed', exact: true }).click()
    await expect(page.getByRole('dialog')).toHaveCount(0)
    await page.getByRole('button', { name: 'Designate CDE', exact: true }).click()
    await select(page, 'cde-term', 'Policy Number')
    await page.getByRole('radio', { name: /Enterprise CDE/ }).check()
    await page.locator('#cde-justification').fill('Duplicate designation should be rejected.')
    await page.getByRole('button', { name: 'Save as proposed', exact: true }).click()
    await expect(page.getByRole('alert')).toContainText('already exists')
    await expect(page.locator('#cde-justification')).toHaveValue(
      'Duplicate designation should be rejected.',
    )
    await page.getByRole('button', { name: 'Cancel', exact: true }).click()
    expect(errors).toEqual([])
  } finally {
    await context.close()
  }
})
test('detail edit preserves scope and lifecycle operations require confirmation and reapproval', async ({
  browser,
}) => {
  const { context, page, errors } = await session(browser)
  try {
    await detail(page)
    await shot(page, 'cde-detail-implemented.png')
    await page.getByRole('button', { name: 'Edit CDE', exact: true }).click()
    await expect(page.locator('#cde-term')).toHaveCount(0)
    await expect(page.getByRole('radio')).toHaveCount(0)
    await shot(page, 'cde-edit-implemented.png')
    await page
      .locator('#cde-impact')
      .fill('Reporting controls and customer trust depend on this information.')
    await page.getByRole('button', { name: 'Save changes', exact: true }).click()
    await expect(page.getByRole('dialog')).toHaveCount(0)
    await page.getByRole('button', { name: 'Retire', exact: true }).click()
    await shot(page, 'cde-retire-confirmation.png')
    await page.getByRole('button', { name: 'Confirm retire', exact: true }).click()
    await expect(page.getByRole('button', { name: 'Reactivate', exact: true })).toBeVisible()
    await expect(page.getByRole('button', { name: 'Edit CDE', exact: true })).toHaveCount(0)
    await page.getByRole('button', { name: 'Reactivate', exact: true }).click()
    await page.getByRole('button', { name: 'Confirm reactivate', exact: true }).click()
    await expect(page.getByRole('button', { name: 'Approve', exact: true })).toBeVisible()
    await page.getByRole('button', { name: 'Approve', exact: true }).click()
    await page.getByRole('button', { name: 'Confirm approve', exact: true }).click()
    await expect(page.getByRole('button', { name: 'Approve', exact: true })).toHaveCount(0)
    expect(errors).toEqual([])
  } finally {
    await context.close()
  }
})
test('domain stewards edit their scope but cannot approve or write enterprise CDEs', async ({
  browser,
}) => {
  const { context, page } = await session(browser, 'steward')
  try {
    await overview(page)
    await page.getByRole('button', { name: 'Designate CDE', exact: true }).click()
    await expect(page.getByRole('radio', { name: /Enterprise CDE/ })).toBeDisabled()
    await page.getByRole('button', { name: 'Cancel', exact: true }).click()
    await detail(page, 1)
    await expect(page.getByRole('button', { name: 'Edit CDE', exact: true })).toBeVisible()
    await expect(page.getByRole('button', { name: 'Retire', exact: true })).toHaveCount(0)
    await page.getByRole('button', { name: 'Edit CDE', exact: true }).click()
    await page.locator('#cde-impact').fill('Domain-authorized stewardship update.')
    await page.getByRole('button', { name: 'Save changes', exact: true }).click()
    await expect(page.getByRole('dialog')).toHaveCount(0)
    await detail(page, 0)
    await expect(page.getByRole('button', { name: 'Edit CDE', exact: true })).toHaveCount(0)
    const status = await page.evaluate(
      async (id) =>
        (
          await fetch(`/api/critical-data-elements/${id}`, {
            method: 'PATCH',
            headers: {
              'Content-Type': 'application/json',
              'X-Marketplace-CSRF': '1',
              'If-Match': '"1"',
            },
            body: JSON.stringify({ justification: 'Unauthorized enterprise change' }),
          })
        ).status,
      fixture.cdes[0],
    )
    expect(status).toBe(403)
  } finally {
    await context.close()
  }
})
test('reader controls and responsive light/dark layouts', async ({ browser }) => {
  // The same Vue UI is checked at tablet/mobile widths and with dark theme tokens.
  for (const [name, viewport, dark] of [
    ['tablet', { width: 820, height: 1180 }, false],
    ['mobile', { width: 390, height: 844 }, false],
    ['dark', { width: 1440, height: 1000 }, true],
  ]) {
    const { context, page, errors } = await session(browser, 'reader', viewport, dark)
    try {
      await overview(page)
      await expect(page.getByRole('button', { name: 'Designate CDE', exact: true })).toHaveCount(0)
      await shot(page, `cde-overview-${name}.png`)
      expect(
        await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
      ).toBe(true)
      await detail(page, 0)
      await expect(page.getByRole('button', { name: 'Edit CDE', exact: true })).toHaveCount(0)
      await shot(page, `cde-detail-${name}.png`)
      expect(errors).toEqual([])
    } finally {
      await context.close()
    }
  }
})

test('creation dialog remains usable with keyboard, mobile and dark themes', async ({
  browser,
}) => {
  // Existing native dialogs trap focus and restore the launch control after cancellation.
  for (const [name, viewport, dark] of [
    ['mobile', { width: 390, height: 844 }, false],
    ['dark', { width: 1440, height: 1000 }, true],
  ]) {
    const { context, page, errors } = await session(browser, 'admin', viewport, dark)
    try {
      await overview(page)
      await page.getByRole('button', { name: 'Designate CDE', exact: true }).click()
      await expect(page.getByRole('dialog')).toBeVisible()
      await shot(page, `cde-create-${name}.png`)
      expect(
        await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
      ).toBe(true)
      await page.keyboard.press('Escape')
      await expect(page.getByRole('dialog')).toHaveCount(0)
      await expect(page.getByRole('button', { name: 'Designate CDE', exact: true })).toBeFocused()
      expect(errors).toEqual([])
    } finally {
      await context.close()
    }
  }
})

test('audit: clear stale pages, consistent badges and accessible validation feedback', async ({
  browser,
}) => {
  // Exercise recovery through the actual Vue application without modifying unrelated catalogue data.
  const { context, page, errors } = await session(browser)
  try {
    await page.goto('/#critical-data-elements?offset=10000')
    await expect(page.getByText('No Critical Data Elements match your filters.')).toBeVisible()
    await page.getByRole('button', { name: 'Clear all', exact: true }).click()
    await expect(page.locator('tbody tr').first()).toBeVisible()
    await expect(page).toHaveURL(/offset=0/)
    await shot(page, 'cde-overview-implemented.png')
    await page.getByRole('button', { name: 'Designate CDE', exact: true }).click()
    await expect(page.getByText('Proposed', { exact: true }).last()).toHaveClass(/badge--info/)
    await select(page, 'cde-term', 'Policy Number')
    await select(page, 'cde-domain', 'Customer Analytics')
    await page.locator('#cde-justification').fill('Keep this reasoning if validation fails.')
    // Deliberate API failure checks feedback; it never grants permissions or writes fixture records.
    await page.route('**/api/critical-data-elements', async (route) => {
      if (route.request().method() !== 'POST') return route.continue()
      await route.fulfill({
        status: 422,
        contentType: 'application/json',
        body: JSON.stringify({
          detail: [
            { loc: ['body', 'justification'], msg: 'Please clarify the governance justification.' },
          ],
        }),
      })
    })
    await page.getByRole('button', { name: 'Save as proposed', exact: true }).click()
    const field = page.locator('#cde-justification')
    await expect(field).toHaveAttribute('aria-invalid', 'true')
    await expect(field).toHaveAttribute('aria-describedby', 'cde-justification-error')
    const feedback = page.locator('#cde-justification-error')
    await expect(feedback).toBeVisible()
    expect(await feedback.evaluate((el) => getComputedStyle(el).color)).not.toBe(
      await page
        .locator('.cde-form small')
        .first()
        .evaluate((el) => getComputedStyle(el).color),
    )
    await feedback.scrollIntoViewIfNeeded()
    await shot(page, 'cde-field-validation.png')
    await expect(field).toHaveValue('Keep this reasoning if validation fails.')
    await page.getByRole('button', { name: 'Cancel', exact: true }).click()
    expect(errors).toEqual([])
  } finally {
    await context.close()
  }
})
