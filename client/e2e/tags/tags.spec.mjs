import { readFile, mkdir } from 'node:fs/promises'
import path from 'node:path'
import { test, expect } from '../fixtures/browser.mjs'

const fixturePath = process.env.MARKETPLACE_TAGS_FIXTURE
// Review runs preserve previous implementation captures while using the same real workflows.
const output = path.resolve(
  process.env.MARKETPLACE_TAGS_SCREENSHOTS ?? '../docs/design/implemented/tags',
)
const routes = {
  data_product: 'products',
  use_case: 'use-cases',
  glossary: 'glossary',
  business_term: 'business-terms',
  data_asset: 'assets',
}
let fixture

test.beforeAll(async () => {
  // Opt-in live validation uses only the isolated fixtures prepared by the backend helper.
  if (fixturePath) fixture = JSON.parse(await readFile(fixturePath, 'utf8'))
  await mkdir(output, { recursive: true })
})
test.skip(!fixturePath, 'requires MARKETPLACE_TAGS_FIXTURE from isolated prepare_tags_ui script')

async function session(browser, role, viewport = { width: 1536, height: 1024 }, dark = false) {
  // Real signed cookies exercise authentication and the authoritative API instead of mocking role decisions.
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
  page.on('pageerror', (error) => errors.push(error.message))
  return { context, page, errors }
}
async function detail(page, type) {
  // Each screenshot opens the actual entity detail route and waits for its real Tag API responses.
  await page.goto(`/#${routes[type]}/${fixture.targets[type]}`)
  await expect(page.locator('.tags-card')).toContainText('GDPR')
  await expect(page.locator('.tags-card')).not.toContainText('Loading tags')
  if (type === 'business_term')
    await expect(page.getByText('Loading business term...', { exact: true })).toHaveCount(0)
}
async function shot(page, filename) {
  // Capture rendered browser pixels; no reference image is modified or synthesized.
  await page.screenshot({
    path: path.join(output, filename),
    fullPage: (await page.locator('dialog[open]').count()) === 0,
  })
}

test('all five detail pages display global Tags cards', async ({ browser }) => {
  const { context, page, errors } = await session(browser, 'admin')
  try {
    for (const [index, type] of Object.keys(routes).entries()) {
      await detail(page, type)
      await expect(
        page.locator('.tags-card').getByRole('button', { name: 'Manage tags' }),
      ).toBeVisible()
      await shot(page, `0${index + 1}-${type.replaceAll('_', '-')}-desktop.png`)
    }
    expect(errors).toEqual([])
  } finally {
    await context.close()
  }
})

test('loading, empty, retry and failed saves retain a usable Tags interface', async ({
  browser,
}) => {
  const { context, page, errors } = await session(browser, 'admin')
  const target = new RegExp(
    `/tags/entities/data_product/${fixture.targets.data_product}(?:\\?.*)?$`,
  )
  try {
    // Hold only the Tags read so the real detail page can expose its loading state.
    let release
    const pending = new Promise((resolve) => {
      release = resolve
    })
    await page.route(target, async (route) => {
      await pending
      await route.fulfill({ json: { items: [], total: 0 } })
    })
    await page.goto(`/#products/${fixture.targets.data_product}`)
    await expect(page.locator('.tags-card')).toContainText('Loading tags')
    release()
    await expect(page.locator('.tags-card')).toContainText('No tags assigned yet.')
    await shot(page, '18-empty-card-desktop.png')
    await page.unroute(target)
    await page.route(target, (route) =>
      route.fulfill({ status: 503, json: { detail: 'Tags are temporarily unavailable.' } }),
    )
    await page.reload()
    await expect(page.locator('.tags-card').getByRole('alert')).toBeVisible()
    await shot(page, '19-read-error-desktop.png')
    await page.unroute(target)
    await page.locator('.tags-card').getByRole('button', { name: 'Retry', exact: true }).click()
    await expect(page.locator('.tags-card')).toContainText('GDPR')
    await page.locator('.tags-card').getByRole('button', { name: 'Manage tags' }).click()
    const dialog = page.getByRole('dialog', { name: 'Assign tags', exact: true })
    await expect(dialog.getByRole('button', { name: 'Save tags', exact: true })).toBeDisabled()
    await dialog.getByRole('searchbox').fill('no-matching-tag-visual-validation')
    await expect(dialog).toContainText('No active tags match your search.')
    await shot(page, '20-assignment-empty-search-desktop.png')
    await dialog.getByRole('searchbox').fill('')
    await expect(dialog.getByRole('checkbox')).toHaveCount(6)
    await page.getByRole('button', { name: 'Remove GDPR', exact: true }).click()
    // Simulate the server's stale-edit response; backend integration tests cover the actual conflict.
    await page.route(target, (route) =>
      route.fulfill({
        status: 409,
        json: { detail: 'Tags changed since this dialog opened. Reload the tags and try again.' },
      }),
    )
    await dialog.getByRole('button', { name: 'Save tags', exact: true }).click()
    await expect(dialog.getByRole('alert')).toContainText('Your selection is kept')
    await expect(dialog.getByRole('heading', { name: 'Selected tags (2)' })).toBeVisible()
    await shot(page, '21-assignment-conflict-desktop.png')
    await dialog.getByRole('button', { name: 'Cancel', exact: true }).click()
    await expect(page.locator('.tags-card')).toContainText('GDPR')
    expect(errors).toEqual([])
  } finally {
    await context.close()
  }
})

test('global administration remains usable on mobile and in dark mode', async ({ browser }) => {
  for (const [name, viewport, dark] of [
    ['mobile', { width: 390, height: 844 }, false],
    ['dark', { width: 1536, height: 1024 }, true],
  ]) {
    const { context, page, errors } = await session(browser, 'admin', viewport, dark)
    try {
      // Narrow screens keep table overflow inside its existing accessible surface.
      await page.goto('/#admin/domains')
      await page.getByRole('button', { name: 'Manage tags', exact: true }).click()
      const manager = page.getByRole('dialog', { name: 'Manage tags', exact: true })
      await expect(manager.getByRole('table')).toContainText('GDPR')
      await expect(manager.getByRole('button', { name: 'Close', exact: true })).toBeInViewport()
      await shot(page, `22-management-${name}.png`)
      await manager.getByRole('button', { name: 'Create tag', exact: true }).click()
      const form = page.getByRole('dialog', { name: 'Create tag', exact: true })
      await expect(form.getByRole('textbox', { name: 'Name', exact: true })).toBeFocused()
      await shot(page, `23-create-tag-${name}.png`)
      expect(
        await page.locator('dialog[open]').evaluateAll((dialogs) =>
          dialogs.every((dialog) => {
            const bounds = dialog.getBoundingClientRect()
            return bounds.left >= 0 && bounds.right <= innerWidth
          }),
        ),
      ).toBe(true)
      expect(errors).toEqual([])
    } finally {
      await context.close()
    }
  }
})

test('Custodian, Steward and Domain Owner can review the same global catalogue', async ({
  browser,
}) => {
  for (const [role, number, type] of [
    ['custodian', '06', 'data_asset'],
    ['steward', '07', 'data_asset'],
    ['owner', '08', 'data_product'],
  ]) {
    const { context, page, errors } = await session(browser, role)
    try {
      await detail(page, type)
      await page.locator('.tags-card').getByRole('button', { name: 'Manage tags' }).click()
      const dialog = page.getByRole('dialog', { name: 'Assign tags', exact: true })
      await expect(dialog.getByRole('heading', { name: 'Selected tags (3)' })).toBeVisible()
      await expect(dialog.getByRole('checkbox').first()).toBeVisible()
      await expect(dialog).toContainText(
        role === 'custodian' ? 'Application domain: SEPA' : 'Data domain: Customer Analytics',
      )
      await shot(page, `${number}-assignment-${role}-desktop.png`)
      if (role === 'custodian') await shot(page, '09-assignment-multiple-selected-desktop.png')
      // Search is server-backed and does not discard selections from another page.
      await dialog.getByRole('searchbox', { name: 'Search global tags' }).fill('Regulatory')
      await expect(dialog.getByRole('checkbox')).toHaveCount(1)
      await dialog.getByRole('checkbox').check()
      await dialog.getByRole('button', { name: 'Save tags', exact: true }).click()
      await expect(page.locator('.tags-card')).toContainText('Regulatory')
      await page.locator('.tags-card').getByRole('button', { name: 'Manage tags' }).click()
      await page.getByRole('button', { name: 'Remove Regulatory', exact: true }).click()
      await page.getByRole('button', { name: 'Save tags', exact: true }).click()
      await expect(page.locator('.tags-card')).not.toContainText('Regulatory')
      expect(errors).toEqual([])
    } finally {
      await context.close()
    }
  }
})

test('both administration pages open one shared global manager and CRUD forms', async ({
  browser,
}) => {
  const { context, page, errors } = await session(browser, 'admin')
  const name = `Browser validation ${Date.now()}`
  try {
    for (const [route, file] of [
      ['admin/domains', '10-management-from-data-domains-desktop.png'],
      ['admin/application-domains', '11-management-from-application-domains-desktop.png'],
    ]) {
      await page.goto(`/#${route}`)
      await page.getByRole('button', { name: 'Manage tags', exact: true }).click()
      const manager = page.getByRole('dialog', { name: 'Manage tags', exact: true })
      await expect(manager.getByRole('table')).toContainText('GDPR')
      await expect(manager).not.toContainText('Available in this domain')
      await shot(page, file)
      await manager.getByRole('button', { name: 'Close', exact: true }).click()
    }
    await page.getByRole('button', { name: 'Manage tags', exact: true }).click()
    const manager = page.getByRole('dialog', { name: 'Manage tags', exact: true })
    await manager.getByRole('button', { name: 'Create tag', exact: true }).click()
    const create = page.getByRole('dialog', { name: 'Create tag', exact: true })
    await create.getByRole('textbox', { name: 'Name', exact: true }).fill(name)
    await create
      .getByRole('textbox', { name: 'Description', exact: true })
      .fill('Shared metadata for the Marketplace visual walkthrough.')
    await create.getByRole('textbox', { name: 'Color (optional)', exact: true }).fill('#dceee3')
    await shot(page, '12-create-tag-desktop.png')
    await create.getByRole('button', { name: 'Create tag', exact: true }).click()
    await expect(create).not.toBeVisible()
    await manager.getByRole('searchbox', { name: 'Search global tags' }).fill(name)
    await expect(manager.getByRole('button', { name: `Edit ${name}`, exact: true })).toBeVisible()
    await manager.getByRole('button', { name: `Edit ${name}`, exact: true }).click()
    const edit = page.getByRole('dialog', { name: 'Edit tag', exact: true })
    await edit
      .getByRole('textbox', { name: 'Description', exact: true })
      .fill('Reusable across products, terms, glossaries, use cases and assets.')
    await shot(page, '13-edit-tag-desktop.png')
    await edit.getByRole('button', { name: 'Save tag', exact: true }).click()
    await expect(edit).not.toBeVisible()
    await manager.getByRole('button', { name: `More actions for ${name}`, exact: true }).click()
    await manager.getByRole('menuitem', { name: `Deactivate ${name}`, exact: true }).click()
    await expect(manager).toContainText('Tag deactivated')
    await manager.getByRole('button', { name: `More actions for ${name}`, exact: true }).click()
    await manager.getByRole('menuitem', { name: `Activate ${name}`, exact: true }).click()
    await expect(manager).toContainText('Tag activated')
    await manager.getByRole('button', { name: `More actions for ${name}`, exact: true }).click()
    await manager.getByRole('menuitem', { name: `Delete ${name}`, exact: true }).click()
    const deletion = page.getByRole('dialog', { name: 'Delete tag', exact: true })
    await expect(deletion).toContainText('every assigned entity')
    await expect(deletion.getByRole('button', { name: 'Cancel', exact: true })).toBeFocused()
    await deletion.getByRole('button', { name: 'Delete tag', exact: true }).click()
    await expect(deletion).not.toBeVisible()
    await manager.getByRole('searchbox', { name: 'Search global tags' }).fill('')
    await expect(manager.getByRole('table')).toContainText('GDPR')
    await shot(page, '14-global-catalogue-desktop.png')
    expect(errors).toEqual([])
  } finally {
    await context.close()
  }
})

test('mobile, tablet and dark layouts retain keyboard and read-only behavior', async ({
  browser,
}) => {
  for (const [name, viewport, dark, role] of [
    ['mobile', { width: 390, height: 844 }, false, 'steward'],
    ['tablet', { width: 820, height: 1180 }, false, 'owner'],
    ['dark', { width: 1536, height: 1024 }, true, 'custodian'],
  ]) {
    const { context, page, errors } = await session(browser, role, viewport, dark)
    try {
      await detail(page, 'data_asset')
      await shot(page, `15-asset-${name}.png`)
      const manage = page.locator('.tags-card').getByRole('button', { name: 'Manage tags' })
      await manage.click()
      const dialog = page.getByRole('dialog', { name: 'Assign tags', exact: true })
      await expect(dialog.getByRole('searchbox')).toBeFocused()
      await shot(page, `16-assignment-${name}.png`)
      await page.keyboard.press('Escape')
      await expect(dialog).not.toBeVisible()
      await expect(manage).toBeFocused()
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
      expect(errors).toEqual([])
    } finally {
      await context.close()
    }
  }
  const { context, page, errors } = await session(browser, 'reader', { width: 390, height: 844 })
  try {
    await detail(page, 'data_product')
    await expect(
      page.locator('.tags-card').getByRole('button', { name: 'Manage tags' }),
    ).toHaveCount(0)
    const response = await context.request.patch(
      `/api/tags/entities/data_asset/${fixture.targets.data_asset}`,
      { data: { tag_ids: [], expected_tag_ids: [] }, headers: { 'X-Marketplace-CSRF': '1' } },
    )
    expect(response.status()).toBe(403)
    const management = await context.request.post('/api/tags', {
      data: { name: 'Denied', slug: 'denied' },
      headers: { 'X-Marketplace-CSRF': '1' },
    })
    expect(management.status()).toBe(403)
    await shot(page, '17-readonly-product-mobile.png')
    expect(errors).toEqual([])
  } finally {
    await context.close()
  }
})
