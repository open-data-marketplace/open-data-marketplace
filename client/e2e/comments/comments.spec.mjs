import { readFile, mkdir } from 'node:fs/promises'
import path from 'node:path'
import { test, expect } from '../fixtures/browser.mjs'
const fixturePath = process.env.MARKETPLACE_COMMENTS_FIXTURE
// Audit runs keep their screenshots separate from the original implementation artifacts.
const output = path.resolve(
  process.env.MARKETPLACE_COMMENTS_SCREENSHOTS ?? '../docs/design/implemented/comments',
)
const routes = {
  data_asset: 'assets',
  data_product: 'products',
  business_term: 'business-terms',
  use_case: 'use-cases',
}
let fixture

test.beforeAll(async () => {
  // Real sessions and catalogue IDs come from the guarded isolated-MySQL fixture helper.
  if (fixturePath) fixture = JSON.parse(await readFile(fixturePath, 'utf8'))
  await mkdir(output, { recursive: true })
})
test.skip(
  !fixturePath,
  'requires MARKETPLACE_COMMENTS_FIXTURE from isolated prepare_comments_ui helper',
)
async function session(
  browser,
  role = 'admin',
  viewport = { width: 1536, height: 1024 },
  dark = false,
) {
  // Native authentication and server authorization stay active throughout ordinary browser interactions.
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
async function detail(page, type = 'data_asset') {
  // Wait for actual entity information and the bounded root API before capturing rendered UI.
  await page.goto(`/#${routes[type]}/${fixture.targets[type]}`)
  await expect(page.locator('.comment-roots > article').first()).toBeVisible()
  if (type === 'business_term')
    await expect(page.getByText('Loading business term...', { exact: true })).toHaveCount(0)
  await expect(page.locator('.tags-card')).toContainText('GDPR')
}
async function shot(page, filename, panel = false) {
  // Browser pixels only: component captures retain readable interaction details without altering any image.
  const options = { path: path.join(output, filename) }
  // Clear incidental disclosure focus only for full-page layout captures; editor/focus checks keep their active control.
  if (!panel && !(await page.locator('dialog[open]').count()))
    await page.locator('h1').first().click()
  if (panel) await page.locator('.comments-section').screenshot(options)
  else
    await page.screenshot({
      ...options,
      fullPage: (await page.locator('dialog[open]').count()) === 0,
    })
}
function thread(page, id) {
  // Stable IDs select a conversation independently of its changing text or descendants.
  return page.locator(`[data-comment-id="${id}"]`)
}
function actions(article) {
  // Scope actions to the selected comment rather than similarly named controls in its replies.
  return article.locator(':scope > .comment-item')
}

test('all four detail overviews preserve Tags and place Comments in the primary column', async ({
  browser,
}) => {
  const { context, page, errors } = await session(browser)
  try {
    for (const [index, type] of Object.keys(routes).entries()) {
      await detail(page, type)
      await shot(page, `0${index + 1}-${type.replaceAll('_', '-')}-overview-desktop.png`)
      if (type === 'data_asset') {
        const columns = await page
          .getByRole('heading', { name: 'Columns', exact: true })
          .boundingBox()
        const comments = await page.locator('.comments-section').boundingBox()
        expect(comments.y).toBeGreaterThan(columns.y)
      }
    }
    expect(errors).toEqual([])
  } finally {
    await context.close()
  }
})

test('nested replies, inline creation, cancellation and child pagination work through real APIs', async ({
  browser,
}) => {
  const { context, page, errors } = await session(browser)
  try {
    await detail(page)
    const section = page.locator('.comments-section')
    await shot(page, '05-multiple-root-discussions-desktop.png', true)
    const root = thread(page, fixture.comments.data_asset.root)
    await root.getByRole('button', { name: 'View 1 reply', exact: true }).click()
    const reply = thread(page, fixture.comments.data_asset.reply)
    await reply.getByRole('button', { name: 'View 1 reply', exact: true }).click()
    await expect(section).toContainText('Thanks! Is that frequency guaranteed by an SLA?')
    await shot(page, '06-nested-replies-desktop.png', true)
    await actions(reply).getByRole('button', { name: 'Reply', exact: true }).click()
    const replyForm = reply.locator(':scope > form')
    await expect(replyForm.getByRole('textbox')).toBeFocused()
    await replyForm.getByRole('textbox').fill('Thanks! Where can I find the agreed refresh SLA?')
    await shot(page, '08-reply-composer-desktop.png', true)
    await replyForm.getByRole('button', { name: 'Post reply', exact: true }).click()
    await expect(reply).toContainText('Thanks! Where can I find the agreed refresh SLA?')
    await section.getByRole('button', { name: 'Add comment', exact: true }).click()
    const composer = section.locator(':scope > form')
    await expect(composer.getByRole('textbox')).toBeFocused()
    await composer
      .getByRole('textbox')
      .fill('Is the refresh frequency covered by an availability SLA?')
    await shot(page, '07-new-comment-composer-desktop.png', true)
    await composer.getByRole('button', { name: 'Cancel', exact: true }).click()
    await expect(section.getByRole('button', { name: 'Add comment', exact: true })).toBeFocused()
    const long = thread(page, fixture.comments.data_asset.long_root)
    await long.getByRole('button', { name: 'View 12 replies', exact: true }).click()
    await expect(long.locator(':scope > .comment-children > article')).toHaveCount(10)
    await long.getByRole('button', { name: 'Load more replies', exact: true }).click()
    await expect(long.locator(':scope > .comment-children > article')).toHaveCount(12)
    await shot(page, '17-load-more-replies-desktop.png', true)
    expect(errors).toEqual([])
  } finally {
    await context.close()
  }
})

test('author edits handle real concurrency and moderation preserves the replies', async ({
  browser,
}) => {
  const { context, page, errors } = await session(browser)
  const question = `Browser collaboration question ${Date.now()}`
  try {
    await detail(page, 'data_product')
    const section = page.locator('.comments-section')
    await section.getByRole('button', { name: 'Add comment', exact: true }).click()
    const composer = section.locator(':scope > form')
    await composer.getByRole('textbox').fill(question)
    await composer.getByRole('button', { name: 'Post comment', exact: true }).click()
    const own = section.locator('.comment-roots > article').filter({ hasText: question })
    await expect(own).toBeVisible()
    const id = Number(await own.getAttribute('data-comment-id'))
    // Retain a stable identity locator after the text itself changes.
    const saved = thread(page, id)
    await actions(saved).getByRole('button', { name: 'Edit', exact: true }).click()
    const editor = saved.locator('form')
    await editor.getByRole('textbox').fill('My retained draft during a concurrent edit.')
    await shot(page, '09-edit-comment-composer-desktop.png', true)
    const concurrent = await context.request.patch(`/api/comments/${id}`, {
      data: { body: 'Saved by another session.' },
      headers: { 'If-Match': '"1"', 'X-Marketplace-CSRF': '1' },
    })
    expect(concurrent.status()).toBe(200)
    await editor.getByRole('button', { name: 'Save changes', exact: true }).click()
    await expect(editor.getByRole('alert')).toContainText('Your draft is kept')
    await expect(editor.getByRole('textbox')).toHaveValue(
      'My retained draft during a concurrent edit.',
    )
    await shot(page, '18-concurrent-edit-conflict-desktop.png', true)
    await editor.getByRole('button', { name: 'Discard draft and reload saved version' }).click()
    await expect(saved).toContainText('Saved by another session.')
    await actions(saved).getByRole('button', { name: 'Edit', exact: true }).click()
    await saved.getByRole('textbox').fill('Confirmed refresh SLA question.')
    await saved.getByRole('button', { name: 'Save changes', exact: true }).click()
    await expect(saved).toContainText('(edited)')
    await actions(saved).getByRole('button', { name: 'Reply', exact: true }).click()
    await saved.getByRole('textbox').fill('This answer must remain after moderation.')
    await saved.getByRole('button', { name: 'Post reply', exact: true }).click()
    await expect(saved).toContainText('This answer must remain after moderation.')
    await actions(saved).locator('summary').click()
    await actions(saved).getByRole('button', { name: 'Delete comment', exact: true }).click()
    const dialog = page.getByRole('dialog', { name: 'Delete comment', exact: true })
    await expect(dialog.getByRole('button', { name: 'Cancel', exact: true })).toBeFocused()
    await dialog.getByRole('textbox').fill('Duplicate discussion already addressed.')
    await shot(page, '10-moderation-confirmation-desktop.png')
    await dialog.getByRole('button', { name: 'Delete comment', exact: true }).click()
    await expect(saved).toContainText('This comment was deleted.')
    await expect(saved).toContainText('This answer must remain after moderation.')
    await expect(saved).not.toContainText('Confirmed refresh SLA question.')
    await shot(page, '11-soft-deleted-parent-preserved-reply-desktop.png', true)
    expect(errors).toEqual([])
  } finally {
    await context.close()
  }
})

test('regular authors have no moderation, including direct HTTP attempts', async ({ browser }) => {
  const { context, page, errors } = await session(browser, 'reader')
  try {
    await detail(page)
    const root = thread(page, fixture.comments.data_asset.root)
    await expect(actions(root).getByRole('button', { name: 'Edit', exact: true })).toBeVisible()
    await expect(page.locator('.comments-section summary')).toHaveCount(0)
    const result = await context.request.delete(
      `/api/comments/${fixture.comments.data_asset.root}`,
      { data: {}, headers: { 'If-Match': '"1"', 'X-Marketplace-CSRF': '1' } },
    )
    expect(result.status()).toBe(403)
    await shot(page, '19-regular-author-no-moderation-desktop.png', true)
    expect(errors).toEqual([])
  } finally {
    await context.close()
  }
})

test('empty and failed request states allow recovery without losing a draft', async ({
  browser,
}) => {
  const { context, page, errors } = await session(browser)
  try {
    await page.goto(`/#products/${fixture.empty_product_id}`)
    const section = page.locator('.comments-section')
    await expect(section).toContainText('No comments yet. Start the conversation.')
    await shot(page, '12-empty-state-desktop.png', true)
    await section.getByRole('button', { name: 'Add comment', exact: true }).click()
    await section.getByRole('textbox').fill('Retain my question during service recovery.')
    const target = new RegExp(
      `/comments/entities/data_product/${fixture.empty_product_id}(?:\\?.*)?$`,
    )
    // Only explicit failure states intercept HTTP; ordinary interactions above use real persisted API writes.
    await page.route(target, (route) =>
      route.fulfill({ status: 503, json: { detail: 'Comments are temporarily unavailable.' } }),
    )
    await section.getByRole('button', { name: 'Post comment', exact: true }).click()
    await expect(section.getByRole('alert')).toContainText('Your draft is kept')
    await expect(section.getByRole('textbox')).toHaveValue(
      'Retain my question during service recovery.',
    )
    await shot(page, '20-submission-failure-draft-desktop.png', true)
    await page.reload()
    await expect(section.getByRole('alert')).toContainText('Comments are temporarily unavailable.')
    await shot(page, '21-read-failure-retry-desktop.png', true)
    await page.unroute(target)
    await section.getByRole('button', { name: 'Retry comments', exact: true }).click()
    await expect(section).toContainText('No comments yet. Start the conversation.')
    expect(errors).toEqual([])
  } finally {
    await context.close()
  }
})

test('desktop, tablet, mobile and dark layouts retain readable nesting and keyboard focus', async ({
  browser,
}) => {
  for (const [name, viewport, dark] of [
    ['desktop', { width: 1536, height: 1024 }, false],
    ['tablet', { width: 820, height: 1180 }, false],
    ['mobile', { width: 390, height: 844 }, false],
    ['dark', { width: 1536, height: 1024 }, true],
  ]) {
    const { context, page, errors } = await session(browser, 'steward', viewport, dark)
    try {
      await detail(page)
      const root = thread(page, fixture.comments.data_asset.root)
      await root.getByRole('button', { name: 'View 1 reply', exact: true }).click()
      await shot(page, `13-layout-${name}.png`)
      await actions(root).getByRole('button', { name: 'Reply', exact: true }).click()
      const form = root.locator(':scope > form')
      await expect(form.getByRole('textbox')).toBeFocused()
      await form.getByRole('textbox').fill('Can we confirm the availability SLA for this refresh?')
      await shot(page, `14-reply-composer-${name}.png`, true)
      await form.getByRole('button', { name: 'Cancel', exact: true }).click()
      await expect(actions(root).getByRole('button', { name: 'Reply', exact: true })).toBeFocused()
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
      expect(errors).toEqual([])
    } finally {
      await context.close()
    }
  }
})

test('governance roles receive scoped actions and mobile moderation restores keyboard focus', async ({
  browser,
}) => {
  for (const role of ['owner', 'lead', 'steward', 'custodian']) {
    const mobile = role === 'custodian'
    const { context, page, errors } = await session(
      browser,
      role,
      mobile ? { width: 390, height: 844 } : { width: 1536, height: 1024 },
    )
    try {
      // Exact Data Domain roles and inherited Application Domain custody use the same backend allowed actions.
      await detail(page)
      const root = thread(page, fixture.comments.data_asset.root)
      await expect(actions(root).locator('summary')).toBeVisible()
      await expect(actions(root).getByRole('button', { name: 'Edit', exact: true })).toHaveCount(0)
      if (mobile) {
        await actions(root).locator('summary').click()
        await actions(root).getByRole('button', { name: 'Delete comment', exact: true }).click()
        const dialog = page.getByRole('dialog', { name: 'Delete comment', exact: true })
        await expect(dialog.getByRole('button', { name: 'Cancel', exact: true })).toBeFocused()
        await shot(page, '22-moderation-confirmation-mobile.png')
        await page.keyboard.press('Escape')
        await expect(dialog).not.toBeVisible()
        await expect(actions(root).locator('summary')).toBeFocused()
        await detail(page, 'data_product')
        await expect(page.locator('.comments-section summary')).toHaveCount(0)
        const denied = await context.request.delete(
          `/api/comments/${fixture.comments.data_product.root}`,
          { data: {}, headers: { 'If-Match': '"1"', 'X-Marketplace-CSRF': '1' } },
        )
        expect(denied.status()).toBe(403)
        await shot(page, '23-custodian-product-no-moderation-mobile.png', true)
      }
      expect(errors).toEqual([])
    } finally {
      await context.close()
    }
  }
})
