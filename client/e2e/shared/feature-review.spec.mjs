import { readFile, mkdir } from 'node:fs/promises'
import path from 'node:path'
import { test, expect } from '../fixtures/browser.mjs'

const fixturePath = process.env.MARKETPLACE_FEATURE_REVIEW_FIXTURE
const output = path.resolve('../docs/design/implementation-review')
let fixture
const csrf = { 'X-Marketplace-CSRF': '1' }
test.skip(!fixturePath, 'requires an isolated prepare_classification_ui --discovery fixture')
test.beforeAll(async () => {
  // Only guarded, isolated fixtures provide users and catalogue records for these cross-feature checks.
  fixture = JSON.parse(await readFile(fixturePath, 'utf8'))
  await mkdir(output, { recursive: true })
})
async function session(browser, role = 'admin', width = 1440, dark = false) {
  // Real browser sessions leave all API authentication and governance policies active.
  const context = await browser.newContext({ viewport: { width, height: 1000 } })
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
  page.on('console', (message) => {
    if (message.type() === 'error') errors.push(`console: ${message.text()}`)
  })
  page.on('requestfailed', (request) => {
    if (request.url().includes('/api/') && request.failure()?.errorText !== 'net::ERR_ABORTED')
      errors.push(`network: ${request.failure()?.errorText}`)
  })
  page.on('response', (response) => {
    if (response.url().includes('/api/') && response.status() >= 400)
      errors.push(`${response.status()} ${new URL(response.url()).pathname}`)
  })
  return { context, page, errors }
}
async function open(page, route) {
  // Wait for the real entity heading and network-backed cards, rather than a loading shell.
  await page.goto(`/#${route}`)
  await expect(page.locator('main h1').first()).toBeVisible({ timeout: 15000 })
  if (route === 'assets')
    await expect(page.locator('.assets-browse__table [data-classification]').first()).toBeVisible()
  if (route === 'products')
    await expect(page.locator('.data-products-table [data-classification]').first()).toBeVisible()
  if (route === 'classifications')
    await expect(page.locator('.classification-definition')).toHaveCount(4)
  if (route === 'critical-data-elements')
    await expect(page.locator('.cde-results-card [data-classification]').first()).toBeVisible()
  if (route.startsWith('critical-data-elements/')) {
    await expect(page.locator('.cde-detail-layout')).toBeVisible()
    await expect(
      page.locator('.primary-navigation a[href="#critical-data-elements"]'),
    ).toHaveAttribute('aria-current', 'page')
  }
  await expect(page.locator('[aria-busy="true"]')).toHaveCount(0, { timeout: 15000 })
}
async function shot(page, name) {
  // Preserve original designs; final captures contain only the rendered application.
  if (!(await page.locator('dialog[open]').count()) && !name.includes('keyboard-focus'))
    await page.locator('main h1').first().click()
  await page.mouse.move(0, 0)
  await page.screenshot({
    path: path.join(output, name),
    fullPage: (await page.locator('dialog[open]').count()) === 0,
  })
}
async function effective(page, kind, id) {
  // Assertions use backend decisions, never reimplement the inheritance rules in the browser.
  const response = await page.request.get(`/api/classifications/effective/${kind}/${id}`)
  expect(response.ok()).toBe(true)
  return (await response.json()).effective_classification.code
}
async function selectTag(page, route, name, checked) {
  // Use the existing global assignment dialog for both CDE and Product relationships.
  await open(page, route)
  await page.locator('.tags-card').getByRole('button', { name: 'Manage tags', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Assign tags', exact: true })
  await dialog.getByRole('searchbox', { name: 'Search global tags' }).fill(name)
  const option = dialog.locator('.tag-option').filter({ hasText: name }).getByRole('checkbox')
  await option.setChecked(checked)
  await shot(
    page,
    checked ? `assignment-${route.split('/')[0]}.png` : `removal-${route.split('/')[0]}.png`,
  )
  await dialog.getByRole('button', { name: 'Save tags', exact: true }).click()
  await expect(dialog).toHaveCount(0)
}

test('CDE discussions support inline edits, replies and scoped soft deletion', async ({
  browser,
}) => {
  const { context, page, errors } = await session(browser)
  try {
    await open(page, `critical-data-elements/${fixture.classification.cde}`)
    const section = page.locator('.comments-section')
    await expect(section.getByRole('button', { name: 'Add comment', exact: true })).toBeVisible()
    await section.getByRole('button', { name: 'Add comment', exact: true }).click()
    const form = section.locator(':scope > form')
    await expect(form.getByRole('textbox')).toBeFocused()
    await form
      .getByRole('textbox')
      .fill('Which daily reconciliation checks support this designation?')
    await shot(page, 'cde-comment-composer.png')
    await form.getByRole('button', { name: 'Post comment', exact: true }).click()
    const root = section.locator('.comment-roots > article').first()
    await expect(root).toContainText('Which daily reconciliation')
    await root
      .locator('.comment-item__actions')
      .first()
      .getByRole('button', { name: 'Reply', exact: true })
      .click()
    const reply = root.locator(':scope > form')
    await reply
      .getByRole('textbox')
      .fill('The reporting key is reconciled against the source ledger each morning.')
    await shot(page, 'cde-threaded-reply.png')
    await reply.getByRole('button', { name: 'Post reply', exact: true }).click()
    await expect(root).toContainText('source ledger each morning')
    await root
      .locator('.comment-item__actions')
      .first()
      .getByRole('button', { name: 'Edit', exact: true })
      .click()
    const edit = root.locator('.comment-item').first().locator('form')
    await edit
      .getByRole('textbox')
      .fill('Which daily reconciliation checks support the customer reporting key?')
    await edit.getByRole('button', { name: 'Save changes', exact: true }).click()
    await expect(root.locator('.comment-edited').first()).toBeVisible()
    await root.locator('summary').first().click()
    await root.getByRole('button', { name: 'Delete comment', exact: true }).first().click()
    const deletion = page.getByRole('dialog', { name: 'Delete comment', exact: true })
    await shot(page, 'cde-comment-moderation.png')
    await deletion.getByRole('button', { name: 'Delete comment', exact: true }).click()
    await expect(root).toContainText('This comment was deleted.')
    await expect(root).toContainText('source ledger each morning')
    await shot(page, 'cde-comments-preserved-replies.png')
    expect(errors).toEqual([])
  } finally {
    await context.close()
  }
  const reader = await session(browser, 'reader')
  try {
    await open(reader.page, `critical-data-elements/${fixture.classification.cde}`)
    await expect(reader.page.locator('.comments-section .comment-menu')).toHaveCount(0)
    await expect(
      reader.page.locator('.comments-section').getByRole('button', { name: 'Edit', exact: true }),
    ).toHaveCount(0)
    await expect(
      reader.page.getByRole('button', { name: 'Manage classification', exact: true }),
    ).toHaveCount(0)
    await expect(reader.page.getByRole('button', { name: 'Manage tags', exact: true })).toHaveCount(
      0,
    )
    await shot(reader.page, 'cde-reader-permissions.png')
    expect(reader.errors).toEqual([])
  } finally {
    await reader.context.close()
  }
})

test('tag changes recalculate CDE, Product and Asset confidentiality with provenance', async ({
  browser,
}) => {
  const { context, page, errors } = await session(browser)
  let tag
  try {
    await open(page, `critical-data-elements/${fixture.classification.cde}`)
    const name = 'Sensitive reporting review'
    const created = await page.request.post('/api/tags', {
      headers: csrf,
      data: {
        name,
        slug: `review-confidentiality-${Date.now()}`,
        color: '#DCEEE3',
        description: 'Restricted reporting metadata used to validate governance inheritance.',
      },
    })
    expect(created.status()).toBe(201)
    tag = await created.json()
    const assigned = await page.request.post('/api/classification-assignments', {
      headers: csrf,
      data: {
        target_type: 'TAG',
        target_id: tag.id,
        classification_id: fixture.classification.levels.HIGHLY_CONFIDENTIAL,
      },
    })
    expect(assigned.status()).toBe(201)
    await selectTag(page, `critical-data-elements/${fixture.classification.cde}`, name, true)
    await expect(
      page
        .locator('.classification-card .classification-levels')
        .getByLabel('Confidentiality: Highly Confidential', { exact: true }),
    ).toBeVisible()
    await page.getByRole('button', { name: 'View inheritance', exact: true }).click()
    await expect(page.locator('.classification-sources')).toContainText(name)
    await shot(page, 'cde-detail-inherited-classification.png')
    expect(await effective(page, 'DATA_ASSET', fixture.classification.table)).toBe(
      'HIGHLY_CONFIDENTIAL',
    )
    await selectTag(page, `products/${fixture.targets.data_product}`, name, true)
    await selectTag(page, `critical-data-elements/${fixture.classification.cde}`, name, false)
    expect(await effective(page, 'CRITICAL_DATA_ELEMENT', fixture.classification.cde)).toBe(
      'CONFIDENTIAL',
    )
    expect(await effective(page, 'DATA_ASSET', fixture.classification.table)).toBe(
      'HIGHLY_CONFIDENTIAL',
    )
    await open(page, `tags/${tag.id}`)
    await expect(page.locator('.universal-result-row')).toContainText('Customer 360')
    await shot(page, 'tag-detail-classification-impact.png')
    await page.getByRole('button', { name: 'Manage classification', exact: true }).click()
    const dialog = page.getByRole('dialog', { name: 'Manage classification', exact: true })
    await dialog.getByRole('radio', { name: /^Internal/ }).check()
    await expect(
      dialog.getByRole('button', { name: 'Save classification', exact: true }),
    ).toBeEnabled()
    expect(await effective(page, 'DATA_PRODUCT', fixture.targets.data_product)).toBe(
      'HIGHLY_CONFIDENTIAL',
    )
    await shot(page, 'classification-preview-dialog.png')
    await dialog.getByRole('button', { name: 'Remove direct classification', exact: true }).click()
    await expect(dialog.getByRole('button', { name: 'Confirm removal', exact: true })).toBeEnabled()
    await dialog.getByText('View affected entities', { exact: true }).click()
    await expect(dialog.locator('.classification-impact')).toContainText('Table: Customers')
    await expect(dialog.locator('.classification-impact')).toContainText(
      'Highly Confidential → Confidential',
    )
    expect(await effective(page, 'DATA_PRODUCT', fixture.targets.data_product)).toBe(
      'HIGHLY_CONFIDENTIAL',
    )
    await shot(page, 'classification-removal-preview.png')
    await dialog.getByRole('button', { name: 'Cancel removal', exact: true }).click()
    await expect(
      dialog.getByRole('button', { name: 'Save classification', exact: true }),
    ).toBeEnabled()
    await dialog.getByRole('button', { name: 'Save classification', exact: true }).click()
    await expect(dialog).toHaveCount(0)
    expect(await effective(page, 'DATA_PRODUCT', fixture.targets.data_product)).toBe('CONFIDENTIAL')
    expect(await effective(page, 'DATA_ASSET', fixture.classification.table)).toBe('CONFIDENTIAL')
    await page.getByRole('button', { name: 'Manage classification', exact: true }).click()
    await dialog.getByRole('button', { name: 'Remove direct classification', exact: true }).click()
    await expect(dialog.getByRole('button', { name: 'Confirm removal', exact: true })).toBeEnabled()
    await dialog.getByText('View affected entities', { exact: true }).click()
    await expect(dialog.locator('.classification-impact')).toContainText(name)
    await expect(dialog.locator('.classification-impact')).toContainText('Unclassified')
    await shot(page, 'classification-removal-confirmation.png')
    await dialog.getByRole('button', { name: 'Confirm removal', exact: true }).click()
    await expect(dialog).toHaveCount(0)
    expect(await effective(page, 'TAG', tag.id)).toBe('UNCLASSIFIED')
    expect(await effective(page, 'DATA_ASSET', fixture.classification.table)).toBe('CONFIDENTIAL')
    await selectTag(page, `products/${fixture.targets.data_product}`, name, false)
    expect(errors).toEqual([])
  } finally {
    if (tag)
      expect((await page.request.delete(`/api/tags/${tag.id}`, { headers: csrf })).status()).toBe(
        204,
      )
    await context.close()
  }
})

test('governance dialogs preserve immutable scope and lifecycle operations', async ({
  browser,
}) => {
  const { context, page, errors } = await session(browser)
  try {
    await open(page, `critical-data-elements/${fixture.classification.cde}`)
    await page.getByRole('button', { name: 'Edit CDE', exact: true }).click()
    const dialog = page.getByRole('dialog', { name: 'Edit Critical Data Element', exact: true })
    await expect(dialog).toContainText('Scope and Data Domain cannot be changed.')
    await shot(page, 'cde-edit-dialog.png')
    await dialog.getByRole('button', { name: 'Cancel', exact: true }).click()
    for (const action of ['Approve', 'Retire', 'Reactivate']) {
      await page.getByRole('button', { name: action, exact: true }).click()
      const confirm = page.getByRole('dialog', { name: `${action} CDE`, exact: true })
      await confirm
        .getByRole('button', { name: `Confirm ${action.toLowerCase()}`, exact: true })
        .click()
      await expect(confirm).toHaveCount(0)
      await expect(
        page.getByRole('button', {
          name:
            action === 'Reactivate' ? 'Approve' : action === 'Approve' ? 'Retire' : 'Reactivate',
          exact: true,
        }),
      ).toBeVisible()
    }
    expect(errors).toEqual([])
  } finally {
    await context.close()
  }
})

test('overview and detail surfaces remain consistent at desktop, laptop and tablet widths', async ({
  browser,
}) => {
  test.setTimeout(180000)
  for (const width of [1440, 1280, 768]) {
    const { context, page, errors } = await session(browser, 'admin', width)
    try {
      for (const [name, route] of [
        ['assets-overview', 'assets'],
        ['products-overview', 'products'],
        ['cde-overview', 'critical-data-elements'],
        ['classification-overview', 'classifications'],
        ['classification-detail', 'classifications/confidential'],
        ['asset-detail', `assets/${fixture.classification.table}`],
        ['column-detail', `assets/${fixture.classification.columns[0]}`],
        ['product-detail', `products/${fixture.targets.data_product}`],
        ['term-detail', `business-terms/${fixture.targets.business_term}`],
        ['use-case-detail', `use-cases/${fixture.targets.use_case}`],
        ['cde-detail', `critical-data-elements/${fixture.classification.cde}`],
        ['tag-detail', `tags/${fixture.tags.GDPR}`],
      ]) {
        await open(page, route)
        expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
          true,
        )
        if (name === 'cde-detail' && width === 768) {
          // Tablet context rails stack the two values so confidentiality names stay readable.
          const levels = page.locator('.classification-levels > div')
          const effective = await levels.nth(0).boundingBox()
          const direct = await levels.nth(1).boundingBox()
          expect(direct.x).toBe(effective.x)
          expect(direct.y).toBeGreaterThan(effective.y)
        }
        if (name === 'asset-detail') {
          // Parent table styles must not override the shared badge's semantic foreground color.
          const badge = page
            .locator('.asset-detail-columns [data-classification="HIGHLY_CONFIDENTIAL"]')
            .first()
          const expectedColor = await page.evaluate(() =>
            getComputedStyle(document.documentElement).getPropertyValue('--status-danger').trim(),
          )
          const actual = await badge.evaluate((node) => getComputedStyle(node).color)
          const normal = await page.evaluate((color) => {
            const node = document.createElement('span')
            node.style.color = color
            document.body.append(node)
            const value = getComputedStyle(node).color
            node.remove()
            return value
          }, expectedColor)
          expect(actual).toBe(normal)
        }
        await shot(page, `${name}-${width}.png`)
      }
      await open(page, 'admin/domains')
      await page.getByRole('button', { name: 'Manage tags', exact: true }).click()
      await expect(
        page.getByRole('dialog', { name: 'Manage tags', exact: true }).getByRole('table'),
      ).toContainText('GDPR')
      await shot(page, `tags-management-${width}.png`)
      expect(errors).toEqual([])
    } finally {
      await context.close()
    }
  }
  const { context, page, errors } = await session(browser, 'admin', 1280, true)
  try {
    await open(page, `critical-data-elements/${fixture.classification.cde}`)
    await shot(page, 'cde-detail-dark.png')
    await open(page, `assets/${fixture.classification.columns[0]}`)
    await shot(page, 'classification-column-dark.png')
    expect(errors).toEqual([])
  } finally {
    await context.close()
  }
})

test('long inheritance names wrap and management retains hover contrast and keyboard focus', async ({
  browser,
}) => {
  const { context, page, errors } = await session(browser, 'admin', 768)
  let tag
  try {
    await open(page, `critical-data-elements/${fixture.classification.cde}`)
    // Imported metadata can contain long unbroken names; neither the source nor its path may widen the card.
    const created = await page.request.post('/api/tags', {
      headers: csrf,
      data: {
        name: 'CustomerReporting' + 'A'.repeat(83),
        slug: `long-source-review-${Date.now()}`,
        color: '#165C3E',
      },
    })
    expect(created.status()).toBe(201)
    tag = await created.json()
    expect(
      (
        await page.request.post('/api/classification-assignments', {
          headers: csrf,
          data: {
            target_type: 'TAG',
            target_id: tag.id,
            classification_id: fixture.classification.levels.HIGHLY_CONFIDENTIAL,
          },
        })
      ).status(),
    ).toBe(201)
    expect(
      (
        await page.request.post(
          `/api/tags/entities/critical_data_element/${fixture.classification.cde}`,
          { headers: csrf, data: { tag_id: tag.id } },
        )
      ).status(),
    ).toBe(201)
    await page.reload()
    await expect(page.locator('.classification-sources')).toContainText(tag.name)
    await page.getByRole('button', { name: 'View inheritance', exact: true }).click()
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
    await shot(page, 'long-inheritance-source-768.png')
    const manage = page.getByRole('button', { name: 'Manage classification', exact: true })
    await manage.hover()
    const ratio = await manage.evaluate((node) => {
      // Compute the rendered foreground/background contrast rather than assuming the theme token values.
      const luminance = (color) => {
        const channels = color
          .match(/[\d.]+/g)
          .slice(0, 3)
          .map((value) => {
            const channel = Number(value) / 255
            return channel <= 0.04045 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4
          })
        return channels[0] * 0.2126 + channels[1] * 0.7152 + channels[2] * 0.0722
      }
      const style = getComputedStyle(node)
      const values = [luminance(style.color), luminance(style.backgroundColor)].sort(
        (a, b) => b - a,
      )
      return (values[0] + 0.05) / (values[1] + 0.05)
    })
    expect(ratio).toBeGreaterThanOrEqual(4.5)
    await manage.focus()
    await page.keyboard.press('Tab')
    await page.keyboard.press('Shift+Tab')
    await expect(manage).toBeFocused()
    expect(await manage.evaluate((node) => getComputedStyle(node).outlineStyle)).not.toBe('none')
    await shot(page, 'classification-keyboard-focus-768.png')
    await manage.click()
    const dialog = page.getByRole('dialog', { name: 'Manage classification', exact: true })
    await expect(dialog).toBeVisible()
    await dialog.getByRole('button', { name: 'Cancel', exact: true }).click()
    await expect(manage).toBeFocused()
    expect(errors).toEqual([])
  } finally {
    if (tag)
      expect((await page.request.delete(`/api/tags/${tag.id}`, { headers: csrf })).status()).toBe(
        204,
      )
    await context.close()
  }
})

test('a revoked tagging grant preserves the selection and stops misleading retries', async ({
  browser,
}) => {
  const { context, page, errors } = await session(browser)
  const endpoint = `**/api/tags/entities/critical_data_element/${fixture.classification.cde}`
  try {
    await open(page, `critical-data-elements/${fixture.classification.cde}`)
    await page.getByRole('button', { name: 'Manage tags', exact: true }).click()
    const dialog = page.getByRole('dialog', { name: 'Assign tags', exact: true })
    const selectionHeading = dialog.getByRole('heading', { name: /Selected tags \(\d+\)/ })
    await expect(selectionHeading).toBeVisible()
    await dialog.getByRole('searchbox', { name: 'Search global tags' }).fill('Quality assured')
    await dialog.getByRole('checkbox', { name: /Quality assured/ }).check()
    const selectedBeforeDenial = await selectionHeading.innerText()
    // A denied transport response exercises recovery without granting any authorization or modifying stored assignments.
    await page.route(endpoint, (route) =>
      route.request().method() === 'PATCH'
        ? route.fulfill({
            status: 403,
            contentType: 'application/json',
            body: JSON.stringify({ detail: 'Your assignment permission changed' }),
          })
        : route.continue(),
    )
    await dialog.getByRole('button', { name: 'Save tags', exact: true }).click()
    await expect(dialog.getByRole('alert')).toContainText('Your permission to manage tags changed')
    await expect(dialog.getByRole('button', { name: 'Save tags', exact: true })).toBeDisabled()
    await expect(dialog.getByRole('button', { name: 'Reload tags', exact: true })).toHaveCount(0)
    await expect(selectionHeading).toHaveText(selectedBeforeDenial)
    await expect(dialog.getByRole('checkbox', { name: /Quality assured/ })).toBeChecked()
    await shot(page, 'tags-revoked-permission-draft.png')
    await page.unroute(endpoint)
    await dialog.getByRole('button', { name: 'Cancel', exact: true }).click()
    expect(errors.filter((error) => !error.includes('403'))).toEqual([])
  } finally {
    await context.close()
  }
})
