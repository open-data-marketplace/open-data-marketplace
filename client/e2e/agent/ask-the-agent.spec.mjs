import { expect, test, privateAccessMode } from '../fixtures/browser.mjs'
import brandingDefaults from '../../src/services/generated/branding_defaults.json' with { type: 'json' }

const sources = [
  {
    entity_type: 'data_product',
    entity_id: 101,
    name: 'Customer 360',
    description: 'A current view of customer relationships.',
    domain: { id: 2, name: 'Customer' },
    status: 'published',
    url: '#products/101',
  },
  {
    entity_type: 'use_case',
    entity_id: 103,
    name: 'Customer Retention Analysis',
    description: 'Find churn risks.',
    domain: { id: 2, name: 'Customer' },
    status: 'active',
    url: '#use-cases/103',
  },
  {
    entity_type: 'business_term',
    entity_id: 203,
    name: 'Policyholder',
    description: 'The person holding a policy.',
    domain: { id: 2, name: 'Customer' },
    status: 'published',
    url: '#business-terms/203',
  },
]
const user = {
  id: 41,
  username: 'agent-user',
  firstname: 'Agent',
  lastname: 'User',
  email: 'agent@example.test',
  role: 'guest',
  roles_and_responsibilities: [],
}

async function prepare(page, lineageSources = null, customAnswer = null) {
  // Test fixtures emulate transport only; the backend suite exercises the real SDK and database.
  // Resolve installation identity locally before the conversation page is mounted.
  await page.route('**/api/branding/public', (route) =>
    route.fulfill({ json: { ...brandingDefaults, revision: 1 } }),
  )
  const conversations = new Map()
  let nextId = 0
  let failed = false
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  // Shell task counters use the same synthetic identity as the conversation transport.
  await page.route('**/api/data-products/ownership-tasks/me/summary', (route) =>
    route.fulfill({ json: { open: 0, completed: 0 } }),
  )
  await page.route('**/api/data-use-contracts/reviews/me/summary', (route) =>
    route.fulfill({ json: { pending: 0, approved: 0, rejected: 0, completed_by_me: 0 } }),
  )
  // A transport-only Guest has no live API session for the shell's source-management lookup.
  await page.route('**/api/authorization/capabilities?*', (route) =>
    route.fulfill({ json: { create: false } }),
  )
  await page.route('**/api/agent/readiness', (route) =>
    route.fulfill({ json: { ready: true, reason: 'ready' } }),
  )
  await page.route('**/api/auth/session', (route) => route.fulfill({ json: user }))
  await page.route('**/api/marketplace-activities/recent', (route) => route.fulfill({ json: [] }))
  await page.route('**/api/agent/conversations', (route) => {
    if (route.request().method() === 'DELETE') {
      conversations.clear()
      return route.fulfill({ status: 204 })
    }
    if (route.request().method() === 'GET')
      return route.fulfill({
        json: [...conversations.values()].reverse().map((item) => ({ ...item, turns: [] })),
      })
    const item = {
      id: `chat-${++nextId}`,
      title: 'New conversation',
      created_at: new Date().toISOString(),
      updated_at: new Date().toISOString(),
      turns: [],
    }
    conversations.set(item.id, item)
    return route.fulfill({ status: 201, json: item })
  })
  await page.route('**/api/agent/conversations/*', (route) => {
    const id = route.request().url().split('/').at(-1)
    if (route.request().method() === 'DELETE') {
      conversations.delete(id)
      return route.fulfill({ status: 204 })
    }
    return route.fulfill({ json: conversations.get(id) })
  })
  // Conversation restoration reads its server-owned investigation without contacting a live account.
  await page.route('**/api/agent/conversations/*/investigation', (route) =>
    route.fulfill({
      json: { context: { evidence_refs: [], continuation_state: {} }, revision: 1 },
    }),
  )
  await page.route('**/api/agent/conversations/*/messages', async (route) => {
    const id = route.request().url().split('/').at(-2)
    const item = conversations.get(id)
    const prompt = route.request().postDataJSON().message
    if (prompt === 'Retry the response' && !failed) {
      failed = true
      return route.fulfill({ status: 503, json: { detail: 'Provider unavailable' } })
    }
    const matches = prompt.includes('no matches') ? [] : (lineageSources ?? sources)
    const answer =
      customAnswer ??
      (lineageSources
        ? 'Source accounts contributes to Customer accounts [data_asset:501] [data_asset:502]. Recorded lineage coverage is incomplete.'
        : matches.length
          ? 'Customer 360 provides customer context [data_product:101]. Reuse Customer Retention Analysis [use_case:103]. Policyholder means the person holding a policy [business_term:203].'
          : 'I could not find suitable Marketplace records. Try a broader question.')
    const messageId = `message-${item.turns.length + 1}`
    const events = [
      { type: 'message_started' },
      { type: 'tool_started', tool: 'search_marketplace' },
      { type: 'tool_completed' },
      { type: 'sources_updated', sources: matches },
      { type: 'answer_delta', text: answer.slice(0, 40) },
      { type: 'answer_delta', text: answer.slice(40) },
      { type: 'message_completed', text: answer, sources: matches },
    ].map((event, index) => ({
      conversation_id: id,
      message_id: messageId,
      sequence: index + 1,
      text: '',
      sources: [],
      degraded: prompt.includes('partial'),
      ...event,
    }))
    item.title = item.turns.length ? item.title : prompt
    item.turns.push({
      id: messageId,
      prompt,
      answer,
      sources: matches,
      status: 'completed',
      degraded: prompt.includes('partial'),
      created_at: new Date().toISOString(),
    })
    await route.fulfill({
      contentType: 'text/event-stream',
      body: events
        .map((event) => `event: ${event.type}\ndata: ${JSON.stringify(event)}\n\n`)
        .join(''),
    })
  })
  await page.addInitScript(() => {
    // Deliver mocked SSE frames progressively so browser assertions observe active states.
    const original = window.fetch
    window.fetch = async (...args) => {
      const response = await original(...args)
      if (!response.headers.get('content-type')?.includes('text/event-stream')) return response
      const frames = (await response.text()).split('\n\n').filter(Boolean)
      const encoder = new TextEncoder()
      return new Response(
        new ReadableStream({
          async start(controller) {
            for (const frame of frames) {
              await new Promise((resolve) => setTimeout(resolve, 120))
              controller.enqueue(encoder.encode(`${frame}\n\n`))
            }
            controller.close()
          },
        }),
        { headers: { 'Content-Type': 'text/event-stream' } },
      )
    }
  })
  await privateAccessMode(page)
  await page.goto('/')
  const agentLink = page.getByRole('link', { name: 'Ask the Agent', exact: true })
  if (await agentLink.isVisible()) await agentLink.click()
  else await page.goto('/#ask-the-agent')
  await expect(page.getByRole('heading', { name: 'Ask your data marketplace' })).toBeVisible()
  return errors
}

async function openSavedConversation(page, title) {
  // Returning to a saved answer is deliberate; narrow layouts reveal history first.
  await expect(page.getByRole('heading', { name: 'Ask your data marketplace' })).toBeVisible()
  const history = page.getByRole('button', { name: 'History', exact: true })
  if (await history.isVisible()) await history.click()
  const rows = page.locator('.agent-history-row')
  await (title ? rows.filter({ hasText: title }).first() : rows.first()).click()
}

async function ask(page, question) {
  // Enter submits the existing accessible composer.
  await page.getByRole('textbox', { name: 'Ask about marketplace data' }).fill(question)
  await page.getByRole('textbox', { name: 'Ask about marketplace data' }).press('Enter')
}

for (const width of [390, 768, 1440]) {
  for (const theme of ['light', 'dark']) {
    test(`assistant hero artwork: ${width}-${theme}`, async ({ page }, testInfo) => {
      // The standalone hero stays decorative, responsive and separate from the live conversation controls.
      await page.setViewportSize({ width, height: 1000 })
      await page.route('**/api/**', (route) => route.fulfill({ json: [] }))
      const errors = await prepare(page)
      await page.evaluate((mode) => {
        document.documentElement.dataset.theme = mode
      }, theme)
      const hero = page.locator('.agent-page > .entity-hero')
      await expect(hero).toHaveAttribute('data-hero-variant', 'graphical')
      await expect(hero).toHaveAttribute('data-hero-artwork', 'calm')
      await expect(page.getByRole('heading', { name: 'Ask the Agent', exact: true })).toBeVisible()
      await expect(page.locator('.marketplace-page-frame__hero')).toHaveCSS(
        'border-bottom-width',
        '0px',
      )
      const background = await hero.evaluate((element) => getComputedStyle(element).backgroundImage)
      expect(background).toContain('hero-agent-calm.svg')
      expect(background).toContain('linear-gradient')
      if (theme === 'dark') expect(background).toContain('#dark')
      await page
        .getByRole('textbox', { name: 'Ask about marketplace data' })
        .fill('Find trusted data')
      await expect(page.getByRole('button', { name: 'Send question', exact: true })).toBeEnabled()
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
      await page.screenshot({ path: testInfo.outputPath('assistant-hero.png') })
      expect(errors).toEqual([])
    })
  }
}

for (const width of [1440, 390]) {
  test(`opening the agent starts fresh and preserves saved conversations at ${width}px`, async ({
    page,
  }) => {
    await page.setViewportSize({ width, height: 900 })
    const errors = await prepare(page)
    await ask(page, 'Previous conversation')
    await expect(page.locator('.agent-summary')).toHaveCount(1)
    await expect(page.getByRole('button', { name: 'Stop response' })).toHaveCount(0)
    await page.reload()
    await expect(page.getByRole('heading', { name: 'Ask your data marketplace' })).toBeVisible()
    await expect(page.locator('.agent-summary')).toHaveCount(0)
    await ask(page, 'New conversation question')
    await expect(page.locator('.agent-summary')).toHaveCount(1)
    await expect(page.getByRole('button', { name: 'Stop response' })).toHaveCount(0)
    await openSavedConversation(page, 'Previous conversation')
    await expect(page.locator('.agent-user-message')).toHaveText(/Previous conversation/)
    await expect(page.locator('.agent-summary')).toHaveCount(1)
    await expect(page.locator('.agent-history-row')).toHaveCount(2)
    expect(errors).toEqual([])
  })
}

for (const [width, height, theme] of [
  [1440, 900, 'light'],
  [1440, 900, 'dark'],
  [390, 844, 'light'],
  [390, 844, 'dark'],
]) {
  test(`issue evidence navigation and revoked history: ${width}-${theme}`, async ({ page }) => {
    // The browser renders server-authorized cards; backend tests prove the actual read policy.
    await page.setViewportSize({ width, height })
    // Keep shell lookups isolated too; no request may fall through to the local application database.
    await page.route('**/api/**', (route) => route.fulfill({ json: [] }))
    const issue = {
      entity_type: 'data_issue',
      entity_id: 23,
      name: 'Payment quality investigation',
      description: 'Synthetic checked issue details',
      status: 'IN_PROGRESS',
      url: '#data-issues/23',
    }
    const errors = await prepare(page, [issue], 'The issue is IN_PROGRESS [data_issue:23].')
    await page.evaluate((mode) => {
      document.documentElement.dataset.theme = mode
    }, theme)
    await ask(page, 'Show Data Issue 23')
    await expect(page.getByRole('button', { name: 'Stop response' })).toHaveCount(0)
    await expect(page.locator('.agent-summary')).toContainText('IN_PROGRESS')
    await expect(page.locator('.agent-source-references a[href="#data-issues/23"]')).toHaveText(
      '[1] Payment quality investigation',
    )
    await expect(page.locator('.agent-summary a[href="#data-issues/23"]')).toBeVisible()
    await page.screenshot({
      path: `../test-results/agent-fresh-chat/issue-evidence-${width}-${theme}.png`,
      fullPage: true,
    })
    await page.route('**/api/agent/conversations/*', (route) =>
      route.fulfill({
        json: {
          id: 'chat-1',
          title: 'Show Data Issue 23',
          created_at: '2026-10-30T12:00:00Z',
          updated_at: '2026-10-30T12:00:00Z',
          turns: [
            {
              id: 'message-1',
              prompt: 'Show Data Issue 23',
              answer:
                'This answer is no longer available because its evidence or source access changed. Please ask again.',
              sources: [],
              evidence_refs: [],
              status: 'completed',
              degraded: false,
              created_at: '2026-10-30T12:00:00Z',
            },
          ],
        },
      }),
    )
    await page.reload()
    await openSavedConversation(page, 'Show Data Issue 23')
    await expect(page.locator('.agent-summary')).toContainText('This answer is no longer available')
    await expect(page.getByText('Payment quality investigation', { exact: false })).toHaveCount(0)
    await expect(page.locator('.agent-source-references a[href="#data-issues/23"]')).toHaveCount(0)
    expect(errors).toEqual([])
  })
}

test('streams actual answer content, preserves cards, restores history and follows up', async ({
  page,
}) => {
  const errors = await prepare(page)
  await page.screenshot({
    path: '../test-results/agent-fresh-chat/agent-empty.png',
    fullPage: true,
  })
  await page.getByRole('textbox', { name: 'Ask about marketplace data' }).focus()
  await expect(page.getByRole('textbox', { name: 'Ask about marketplace data' })).toBeFocused()
  await ask(page, 'Which data products support customer churn?')
  await expect(page.getByText('Searching marketplace metadata...', { exact: true })).toBeVisible()
  await expect(page.getByRole('textbox', { name: 'Ask about marketplace data' })).toBeDisabled()
  await page.screenshot({
    path: '../test-results/agent-fresh-chat/agent-searching.png',
    fullPage: true,
  })
  await expect(page.locator('.agent-summary')).toContainText(
    'Customer 360 provides customer context',
  )
  await expect(page.getByRole('button', { name: 'Stop response' })).toBeVisible()
  await expect(page.locator('.agent-result-card')).toHaveCount(3)
  await expect(page.getByRole('button', { name: 'Stop response' })).toHaveCount(0)
  await expect(page.locator('.agent-source-references a[href="#business-terms/203"]')).toHaveText(
    '[3] Policyholder',
  )
  await page.getByRole('button', { name: 'Select Customer Retention Analysis use case' }).click()
  await expect(page.locator('.agent-context-source-select[aria-pressed="true"]')).toContainText(
    'Customer Retention Analysis',
  )
  await page.getByRole('link', { name: 'Source: Customer 360', exact: true }).hover()
  await page.getByRole('link', { name: 'Source: Customer 360', exact: true }).focus()
  await expect(page.getByRole('link', { name: 'Source: Customer 360', exact: true })).toBeFocused()
  await page.screenshot({
    path: '../test-results/agent-fresh-chat/agent-desktop-light.png',
    fullPage: true,
  })
  await page.getByRole('button', { name: 'New chat', exact: true }).click()
  await expect(page.locator('.agent-user-message')).toHaveCount(0)
  await page
    .locator('.agent-history-row')
    .filter({ hasText: 'Which data products support customer churn?' })
    .click()
  await expect(page.locator('.agent-summary')).toContainText('Customer 360')
  await ask(page, 'Are there existing use cases I can reuse?')
  await expect(page.locator('.agent-summary')).toHaveCount(2)
  await expect(page.getByRole('button', { name: 'Stop response' })).toHaveCount(0)
  await page.reload()
  await expect(page.locator('.agent-summary')).toHaveCount(0)
  await openSavedConversation(page, 'Which data products support customer churn?')
  await expect(page.locator('.agent-summary')).toHaveCount(2)
  await page.locator('.agent-source-references a[href="#products/101"]').first().click()
  await expect(page).toHaveURL(/#products\/101/)
  expect(errors).toEqual([])
})

for (const [name, width, height, theme] of [
  ['desktop-light', 1440, 900, 'light'],
  ['wide-light', 1920, 1080, 'light'],
  ['desktop-dark', 1536, 1024, 'dark'],
  ['tablet-light', 900, 1100, 'light'],
  ['tablet-dark', 1100, 900, 'dark'],
  ['mobile-light', 390, 844, 'light'],
  ['mobile-dark', 390, 844, 'dark'],
]) {
  test(`preserves responsive layout and source interaction: ${name}`, async ({ page }) => {
    await page.setViewportSize({ width, height })
    const errors = await prepare(page)
    await page.evaluate((mode) => {
      document.documentElement.dataset.theme = mode
      document.documentElement.style.colorScheme = mode
    }, theme)
    await ask(page, 'Welke dataproducten helpen klantverloop voorspellen?')
    await expect(page.locator('.agent-result-card')).toHaveCount(3)
    await expect(page.getByRole('button', { name: 'Stop response' })).toHaveCount(0)
    expect(
      await page.locator('.agent-page .marketplace-page-frame__content').evaluate((page) => {
        // The current shared container stays centered, bounded and padded at every viewport.
        const main = document.querySelector('#main-content')
        const pageBox = page.getBoundingClientRect()
        const mainBox = main.getBoundingClientRect()
        const probe = document.createElement('div')
        probe.style.paddingLeft = 'var(--app-page-padding)'
        page.append(probe)
        const expectedPadding = getComputedStyle(probe).paddingLeft
        probe.remove()
        return (
          pageBox.left >= mainBox.left &&
          pageBox.right <= mainBox.right + 1 &&
          Math.abs(pageBox.left - mainBox.left - (mainBox.right - pageBox.right)) < 1 &&
          getComputedStyle(page).paddingLeft === expectedPadding
        )
      }),
    ).toBe(true)
    const hero = page.locator('.agent-page > .entity-hero')
    await expect(hero.getByRole('heading', { name: 'Ask the Agent', exact: true })).toBeVisible()
    await expect(hero.locator('.app-breadcrumb--overlay')).toBeVisible()
    expect(
      await hero.evaluate((element) => {
        const heroBox = element.getBoundingClientRect()
        const breadcrumb = element.querySelector('.app-breadcrumb').getBoundingClientRect()
        const body = document.querySelector('.agent-layout').getBoundingClientRect()
        return (
          Math.abs(heroBox.left) < 1 &&
          Math.abs(heroBox.width - innerWidth) < 1 &&
          Math.abs(breadcrumb.left - body.left) < 1
        )
      }),
    ).toBe(true)
    const history = page.locator('.agent-history-panel')
    if (width > 760) {
      const historyBox = await history.boundingBox()
      const chatBox = await page.locator('.agent-conversation-panel').boundingBox()
      expect(chatBox.x).toBeGreaterThan(historyBox.x + historyBox.width)
      expect(
        await page
          .locator('.agent-layout')
          .evaluate((layout) => getComputedStyle(layout).gridTemplateColumns.split(' ').length),
      ).toBe(2)
    }
    await page.screenshot({
      path: `../test-results/agent-fresh-chat/agent-${name}.png`,
      fullPage: true,
    })
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
    ).toBe(true)
    await page.getByRole('button', { name: 'Select Policyholder business term' }).click()
    if (width <= 760) {
      await page.getByRole('button', { name: 'History', exact: true }).click()
    }
    const context = page.locator('.agent-history-panel .agent-context-panel')
    await context.scrollIntoViewIfNeeded()
    await expect(context).toBeVisible()
    await expect(context.locator('.agent-context-source')).toHaveCount(3)
    await expect(context.locator('[aria-pressed="true"]')).toContainText('Policyholder')
    await expect(context.locator('.agent-preview')).not.toHaveAttribute('open')
    await context.locator('summary').click()
    await expect(context.locator('h3')).toHaveText('Policyholder')
    await expect(context.locator('.agent-preview-description')).toBeVisible()
    await page.screenshot({
      path: `../test-results/agent-fresh-chat/agent-${name}-context.png`,
      fullPage: true,
    })
    if (width <= 760) {
      await page.getByRole('button', { name: 'Close conversation history', exact: true }).click()
    }
    expect(errors).toEqual([])
  })
}

test('recovers from unavailable provider and handles empty and partial discovery', async ({
  page,
}) => {
  await prepare(page)
  await ask(page, 'Retry the response')
  await expect(page.getByRole('alert')).toContainText('Marketplace AI is unavailable')
  await page.screenshot({
    path: '../test-results/agent-fresh-chat/agent-error.png',
    fullPage: true,
  })
  await page.getByRole('button', { name: 'Try again' }).click()
  await expect(page.locator('.agent-result-card')).toHaveCount(3)
  await expect(page.getByRole('button', { name: 'Stop response' })).toHaveCount(0)
  await ask(page, 'no matches')
  await expect(page.locator('.agent-summary').last()).toContainText('could not find suitable')
  await expect(page.getByRole('button', { name: 'Stop response' })).toHaveCount(0)
  await page.screenshot({
    path: '../test-results/agent-fresh-chat/agent-no-results.png',
    fullPage: true,
  })
  await ask(page, 'partial discovery')
  await expect(page.locator('.agent-partial-notice')).toBeVisible()
  await page.screenshot({
    path: '../test-results/agent-fresh-chat/agent-partial.png',
    fullPage: true,
  })
})

test('stop response and new chat abort the active stream', async ({ page }) => {
  await prepare(page)
  await ask(page, 'Find customer data')
  await page.getByRole('button', { name: 'Stop response' }).click()
  await expect(page.getByRole('alert')).toContainText('Response stopped')
  await page.getByRole('button', { name: 'New chat', exact: true }).click()
  await expect(page.locator('.agent-user-message')).toHaveCount(0)
})

for (const [name, width, height, theme] of [
  ['desktop-light', 1536, 1024, 'light'],
  ['desktop-dark', 1536, 1024, 'dark'],
  ['tablet-light', 900, 1100, 'light'],
  ['mobile-dark', 390, 844, 'dark'],
]) {
  test(`deletes a chat only after HTML confirmation: ${name}`, async ({ page }) => {
    // Verify the real modal, keyboard cancellation and persisted removal across responsive modes.
    await page.setViewportSize({ width, height })
    const errors = await prepare(page)
    await page.evaluate((mode) => {
      document.documentElement.dataset.theme = mode
    }, theme)
    await ask(page, 'Chat to remove')
    await expect(page.getByRole('button', { name: 'Stop response' })).toHaveCount(0)
    const history = page.getByRole('button', { name: 'History', exact: true })
    if (await history.isVisible()) await history.click()
    await page.getByRole('button', { name: 'Delete chat: Chat to remove', exact: true }).click()
    const dialog = page.getByRole('dialog', { name: 'Delete chat?' })
    await expect(dialog).toBeVisible()
    await expect(dialog.getByRole('button', { name: 'Cancel', exact: true })).toBeFocused()
    await page.keyboard.press('Escape')
    await expect(dialog).not.toBeVisible()
    await expect(page.locator('.agent-history-row')).toHaveCount(1)
    await page.getByRole('button', { name: 'Delete chat: Chat to remove', exact: true }).click()
    await expect(dialog).toContainText('This cannot be undone')
    await page.screenshot({
      path: `../test-results/agent-fresh-chat/chat-delete-${name}.png`,
      fullPage: true,
    })
    await dialog.getByRole('button', { name: 'Delete chat', exact: true }).click()
    await expect(dialog).not.toBeVisible()
    await expect(page.locator('.agent-history-row')).toHaveCount(0)
    await expect(page.locator('.agent-user-message')).toHaveCount(0)
    await expect(page.getByRole('textbox', { name: 'Ask about marketplace data' })).toBeFocused()
    await page.reload()
    await expect(page.locator('.agent-history-row')).toHaveCount(0)
    expect(errors).toEqual([])
  })
}

test('a failed delete keeps the chat and supports retry', async ({ page }) => {
  // Failure must leave both the dialog and database-backed history available.
  await prepare(page)
  await ask(page, 'Keep until deleted')
  await expect(page.getByRole('button', { name: 'Stop response' })).toHaveCount(0)
  await page.route('**/api/agent/conversations/*', (route) => route.fulfill({ status: 503 }), {
    times: 1,
  })
  await page.getByRole('button', { name: 'Delete chat: Keep until deleted', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Delete chat?' })
  await dialog.getByRole('button', { name: 'Delete chat', exact: true }).click()
  await expect(dialog.getByRole('alert')).toContainText('could not be deleted')
  await expect(page.locator('.agent-history-row')).toHaveCount(1)
  await dialog.getByRole('button', { name: 'Delete chat', exact: true }).click()
  await expect(dialog).not.toBeVisible()
  await expect(page.locator('.agent-history-row')).toHaveCount(0)
})

for (const [name, width, height, theme] of [
  ['desktop-light', 1536, 1024, 'light'],
  ['desktop-dark', 1536, 1024, 'dark'],
  ['tablet-light', 900, 1100, 'light'],
  ['mobile-dark', 390, 844, 'dark'],
]) {
  test(`clean all history with HTML confirmation: ${name}`, async ({ page }) => {
    // Verify alignment, cancellation, persistence and focus across responsive layouts.
    await page.setViewportSize({ width, height })
    const errors = await prepare(page)
    await page.evaluate((mode) => {
      document.documentElement.dataset.theme = mode
    }, theme)
    await ask(page, 'Find customer data')
    await expect(page.getByRole('button', { name: 'Stop response' })).toHaveCount(0)
    await page.getByRole('button', { name: 'New chat', exact: true }).click()
    await ask(page, 'Compare customer products')
    await expect(page.getByRole('button', { name: 'Stop response' })).toHaveCount(0)
    const history = page.getByRole('button', { name: 'History', exact: true })
    if (await history.isVisible()) await history.click()
    const clean = page.getByRole('button', { name: 'Clean all', exact: true })
    const cleanBox = await clean.boundingBox()
    const labelBox = await page.locator('.agent-history-list-heading h3').boundingBox()
    expect(
      Math.abs(cleanBox.y + cleanBox.height / 2 - (labelBox.y + labelBox.height / 2)),
    ).toBeLessThan(2)
    await page.screenshot({
      path: `../test-results/agent-fresh-chat/chat-clean-all-${name}.png`,
      fullPage: true,
    })
    await clean.click()
    const dialog = page.getByRole('dialog', { name: 'Delete all chats?' })
    await expect(dialog.getByRole('button', { name: 'Cancel', exact: true })).toBeFocused()
    await page.keyboard.press('Escape')
    await expect(page.locator('.agent-history-row')).toHaveCount(2)
    await clean.click()
    await page.screenshot({
      path: `../test-results/agent-fresh-chat/chat-clean-all-confirm-${name}.png`,
      fullPage: true,
    })
    await dialog.getByRole('button', { name: 'Delete all chats', exact: true }).click()
    await expect(dialog).not.toBeVisible()
    await expect(page.locator('.agent-history-row')).toHaveCount(0)
    await expect(page.getByRole('textbox', { name: 'Ask about marketplace data' })).toBeFocused()
    await page.reload()
    await expect(page.locator('.agent-history-row')).toHaveCount(0)
    expect(errors).toEqual([])
  })
}

for (const [name, width, height, theme] of [
  ['desktop-light', 1536, 1024, 'light'],
  ['desktop-dark', 1536, 1024, 'dark'],
  ['desktop-medium-light', 1440, 900, 'light'],
  ['laptop-light', 1366, 900, 'light'],
  ['desktop-menu-boundary', 1251, 900, 'light'],
  ['compact-desktop-light', 1280, 900, 'light'],
  ['tablet-light', 900, 1100, 'light'],
  ['tablet-dark', 1100, 900, 'dark'],
  ['mobile-light', 390, 844, 'light'],
  ['mobile-dark', 390, 844, 'dark'],
]) {
  test(`compact agent launcher and scroll-free navigation: ${name}`, async ({ page }) => {
    // The current utility launcher retains keyboard access without duplicating primary navigation.
    await page.setViewportSize({ width, height })
    const errors = await prepare(page)
    await page.evaluate((mode) => {
      document.documentElement.dataset.theme = mode
    }, theme)
    const launcher = page
      .getByRole('navigation', { name: 'Personal navigation', exact: true })
      .getByRole('link', { name: 'Ask the Agent', exact: true })
    await expect(launcher).toBeVisible()
    await expect(launcher).toHaveAttribute('aria-current', 'page')
    await expect(page.locator('.primary-navigation a[href="#ask-the-agent"]')).toHaveCount(0)
    await expect(launcher).toHaveAttribute('href', '#ask-the-agent')
    await launcher.focus()
    await expect(launcher).toBeFocused()
    await launcher.hover()
    await page.screenshot({
      path: `../test-results/agent-fresh-chat/agent-launcher-${name}.png`,
      fullPage: true,
    })
    const toggle = page.getByRole('button', { name: 'Toggle navigation', exact: true })
    if (await toggle.isVisible()) await toggle.click()
    const nav = page.getByRole('navigation', { name: 'Primary navigation', exact: true })
    // The shared logo is the Home control at compact widths; it remains available outside overflow.
    const home = page.getByRole('link', {
      name: `${brandingDefaults.logo_alt} — ${brandingDefaults.application_name} ${brandingDefaults.organization_name} home`,
      exact: true,
    })
    await expect(home).toBeVisible()
    await expect(home).toHaveAttribute('href', '#discover')
    expect(await nav.evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(true)
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
    ).toBe(true)
    await home.click()
    await expect(page).toHaveURL(/#discover$/)
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
    ).toBe(true)
    await page.screenshot({
      path: `../test-results/agent-fresh-chat/agent-launcher-home-${name}.png`,
      fullPage: true,
    })
    await expect(launcher).not.toHaveAttribute('aria-current', 'page')
    await launcher.focus()
    await page.keyboard.press('Enter')
    await expect(page.getByRole('heading', { name: 'Ask your data marketplace' })).toBeVisible()
    expect(errors).toEqual([])
  })
}

for (const [name, width, height, theme] of [
  ['desktop-light', 1536, 1024, 'light'],
  ['desktop-dark', 1536, 1024, 'dark'],
  ['tablet-light', 900, 1100, 'light'],
  ['mobile-light', 390, 844, 'light'],
  ['mobile-dark', 390, 844, 'dark'],
]) {
  test(`lineage asset citations and source cards: ${name}`, async ({ page }) => {
    // The transport fixture isolates rendering; backend tests invoke the actual lineage tool.
    await page.setViewportSize({ width, height })
    const errors = await prepare(page, [
      {
        entity_type: 'data_asset',
        entity_id: 501,
        name: 'Source accounts',
        description: 'Recorded upstream table.',
        status: 'active',
        url: '#assets/501',
      },
      {
        entity_type: 'data_asset',
        entity_id: 502,
        name: 'Customer accounts',
        description: 'Recorded downstream table.',
        status: 'active',
        url: '#assets/502',
      },
    ])
    await page.evaluate((theme) => {
      document.documentElement.dataset.theme = theme
    }, theme)
    await ask(page, 'Show recorded lineage for asset 502')
    await expect(page.locator('.agent-result-card')).toHaveCount(2)
    await expect(page.getByRole('button', { name: 'Stop response' })).toHaveCount(0)
    await expect(page.locator('.agent-result-card').first()).toContainText('Data asset')
    await expect(page.locator('.agent-summary')).toContainText('coverage is incomplete')
    const citation = page.locator('.agent-summary a[href="#assets/501"]')
    await expect(citation).toHaveText('[1]')
    await citation.focus()
    await expect(citation).toBeFocused()
    await citation.hover()
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
    ).toBe(true)
    await page.screenshot({
      path: `../test-results/agent-fresh-chat/agent-lineage-${name}.png`,
      fullPage: true,
    })
    await page.reload()
    await openSavedConversation(page, 'Show recorded lineage for asset 502')
    await expect(page.locator('.agent-result-card')).toHaveCount(2)
    await page.locator('.agent-summary a[href="#assets/501"]').click()
    await expect(page).toHaveURL(/#assets\/501/)
    expect(errors).toEqual([])
  })
}

for (const [name, width, height, theme] of [
  ['desktop-light', 1536, 1024, 'light'],
  ['desktop-dark', 1536, 1024, 'dark'],
  ['tablet-light', 900, 1100, 'light'],
  ['mobile-light', 390, 844, 'light'],
  ['mobile-dark', 390, 844, 'dark'],
]) {
  test(`source-system search cards and citations: ${name}`, async ({ page }) => {
    // Transport fixtures verify current and restored Source-system evidence on the real chat page.
    await page.setViewportSize({ width, height })
    const errors = await prepare(
      page,
      [
        {
          entity_type: 'source_system',
          entity_id: 601,
          name: 'Customer CRM',
          description: 'Application used to manage customer relationships.',
          status: 'active',
          url: '#source-systems/601',
        },
      ],
      'Customer CRM is the recorded source system [source_system:601]. Its application owner is Ada Lovelace [source_system:601].',
    )
    await page.evaluate((theme) => {
      document.documentElement.dataset.theme = theme
    }, theme)
    await ask(page, 'Find source systems owned by Ada Lovelace')
    await expect(page.locator('.agent-result-card')).toHaveCount(1)
    await expect(page.getByRole('button', { name: 'Stop response' })).toHaveCount(0)
    await expect(page.locator('.agent-result-card')).toContainText('Source system')
    await expect(page.locator('.agent-result-card')).toContainText('Customer CRM')
    const citation = page.locator('.agent-summary a[href="#source-systems/601"]').first()
    await expect(citation).toHaveText('[1]')
    await citation.focus()
    await expect(citation).toBeFocused()
    await citation.hover()
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
    ).toBe(true)
    await page.screenshot({
      path: `../test-results/agent-fresh-chat/source-system-search-${name}.png`,
      fullPage: true,
    })
    await page.reload()
    await openSavedConversation(page, 'Find source systems owned by Ada Lovelace')
    await expect(page.locator('.agent-result-card')).toContainText('Customer CRM')
    await page.locator('.agent-summary a[href="#source-systems/601"]').first().click()
    await expect(page).toHaveURL(/#source-systems\/601/)
    expect(errors).toEqual([])
  })
}

for (const width of [390, 1440]) {
  for (const theme of ['light', 'dark']) {
    test(`fresh chat on every page arrival: ${width}-${theme}`, async ({ page }, testInfo) => {
      // Reload and route re-entry both clear the active answer without deleting saved history.
      await page.setViewportSize({ width, height: 1000 })
      await page.addInitScript(
        (mode) => localStorage.setItem('marketplace-appearance', mode),
        theme,
      )
      await page.route('**/api/**', (route) => route.fulfill({ json: [] }))
      const errors = await prepare(page)
      await page.evaluate((mode) => {
        document.documentElement.dataset.theme = mode
      }, theme)
      await ask(page, 'Saved customer discovery')
      await expect(page.getByRole('button', { name: 'Stop response' })).toHaveCount(0)
      await expect(page.locator('.agent-summary')).toContainText('Customer 360')
      await page.reload()
      await expect(page.locator('.agent-empty-state')).toBeVisible()
      await expect(page.locator('.agent-summary')).toHaveCount(0)
      await expect(page.getByRole('textbox', { name: 'Ask about marketplace data' })).toHaveValue(
        '',
      )
      await page.evaluate(() => {
        location.hash = '#sections'
      })
      await expect(page.getByRole('heading', { name: 'All Marketplace sections' })).toBeVisible()
      await page.evaluate(() => {
        location.hash = '#ask-the-agent'
      })
      await expect(page.locator('.agent-empty-state')).toBeVisible()
      await expect(page.locator('.agent-summary')).toHaveCount(0)
      await expect(page.locator('html')).toHaveAttribute('data-theme', theme)
      await page.screenshot({ path: testInfo.outputPath('fresh-chat.png') })
      await openSavedConversation(page, 'Saved customer discovery')
      await expect(page.locator('.agent-summary')).toContainText('Customer 360')
      expect(errors).toEqual([])
    })
  }
}
