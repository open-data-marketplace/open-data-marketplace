import { readFile, mkdir } from 'node:fs/promises'
import path from 'node:path'
import { test, expect, privateAccessMode } from '../fixtures/browser.mjs'

const draft = {
  name: 'Customer retention analysis',
  description: 'Understand why individual policyholders cancel or do not renew their policies.',
  business_objective: 'Identify churn patterns and prioritise retention outreach.',
  strategic_importance: 'high',
  strategic_drivers: ['customer_experience'],
  strategic_justification:
    'Retention is a major customer experience objective in the supplied notes.',
}
const user = {
  id: 7,
  username: 'alex',
  firstname: 'Alex',
  lastname: 'Example',
  email: 'alex@example.test',
  role: 'admin',
  is_disabled: false,
  roles_and_responsibilities: [],
}
const contextHtml =
  '<p><strong>Customer retention proposal</strong></p><p>The Customer Retention team wants to understand why individual policyholders cancel or do not renew their policies.</p><ul><li>Compare policy history, customer characteristics and contact history.</li><li>Identify patterns to prioritise retention outreach and use its budget more effectively.</li><li>Expected value: fewer avoidable cancellations and improved retention. Numerical targets are still to be agreed.</li></ul>'

async function pasteContext(page, html = contextHtml) {
  // Exercise a real rich clipboard event through the implemented sanitizer and input state.
  await page.getByRole('textbox', { name: 'Business context' }).evaluate((element, value) => {
    const data = new DataTransfer()
    data.setData('text/html', value)
    element.dispatchEvent(
      new ClipboardEvent('paste', { clipboardData: data, bubbles: true, cancelable: true }),
    )
  }, html)
}
async function setup(page, options = {}) {
  // Browser fixtures isolate provider failures while the opt-in live test exercises the real API.
  const calls = []
  await page.route('**/api/**', async (route) => {
    const url = new URL(route.request().url())
    const p = url.pathname.replace('/api', '')
    calls.push({ path: p, method: route.request().method(), body: route.request().postDataJSON() })
    let body = []
    if (p === '/agent/readiness') body = { ready: true, reason: 'ready' }
    else if (p === '/auth/session') body = user
    else if (p === '/domains')
      body = [
        {
          id: 2,
          name: 'Customer',
          description: 'Customer relationships.',
          icon: 'users',
          functional_owner_id: 7,
        },
      ]
    else if (p === '/use-cases/strategic-drivers')
      body = [{ code: 'customer_experience', name: 'Customer Experience' }]
    else if (p === '/users/identities') body = [user]
    else if (p === '/use-cases/42')
      body = {
        ...draft,
        id: 42,
        use_case_owner_id: 7,
        domain_id: 2,
        type: 'offensive',
        status: 'active',
        created_at: '2026-10-01T10:00:00',
        updated_at: '2026-10-02T10:00:00',
      }
    else if (p === '/authorization/capabilities')
      body = { resource_type: 'use_case', create: true, edit: true, manage_ownership: true }
    else if (p === '/authorization/capabilities/domains')
      body = {
        resource_type: 'use_case',
        items: [{ resource_id: 2, capabilities: { create: true, manage_ownership: true } }],
      }
    else if (p === '/use-cases/validate-context') {
      if (options.delay) await new Promise((resolve) => setTimeout(resolve, options.delay))
      if (options.status)
        return route.fulfill({
          status: options.status,
          json: { detail: 'Context validation is unavailable. Please try again.' },
        })
      body = draft
    } else if (p === '/use-cases' && route.request().method() === 'POST')
      body = { ...draft, id: 19 }
    return route.fulfill({ json: body })
  })
  await privateAccessMode(page)
  await page.goto('/#use-cases/create')
  await page.getByRole('button', { name: 'Generate from context' }).click()
  return calls
}

test('validate, close and prefill narrative and strategic fields without saving', async ({
  page,
}) => {
  const calls = await setup(page, { delay: 400 })
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByRole('button', { name: 'Validate context', exact: true })).toBeDisabled()
  await pasteContext(page)
  await dialog.getByRole('button', { name: 'Validate context', exact: true }).click()
  await expect(dialog.getByRole('button', { name: 'Validating...', exact: true })).toBeDisabled()
  await expect(dialog.getByRole('status')).toContainText('Context validated.')
  await expect(page.locator('#use-case-name')).toHaveValue('')
  await dialog.getByRole('button', { name: 'Close and fill fields' }).click()
  await expect(dialog).not.toBeVisible()
  await expect(page.locator('#use-case-name')).toHaveValue(draft.name)
  await expect(page.locator('#use-case-business-objective')).toHaveValue(draft.business_objective)
  await expect(page.locator('#use-case-name')).toBeFocused()
  await expect(page.locator('#use-case-strategic-justification')).toHaveValue(
    draft.strategic_justification,
  )
  await expect(page.getByRole('checkbox', { name: 'Customer Experience' })).toBeChecked()
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    for (const width of [1536, 390]) {
      await page.setViewportSize({ width, height: 1100 })
      await page.locator('#use-case-strategic-importance').scrollIntoViewIfNeeded()
      await page.screenshot({
        path: `test-results/use-case-ai-prefilled-${theme}-${width}.png`,
        animations: 'disabled',
      })
    }
  }
  await page.locator('#use-case-description').fill('Reviewed by the author.')
  expect(calls.filter((call) => call.path === '/use-cases' && call.method === 'POST')).toHaveLength(
    0,
  )
  expect(calls.filter((call) => call.path === '/use-cases/validate-context')).toHaveLength(1)
  await page.getByRole('button', { name: 'Generate from context' }).click()
  await expect(page.getByRole('textbox', { name: 'Business context' })).toContainText(
    'Customer retention proposal',
  )
  await page.keyboard.press('Escape')
  await expect(page.locator('#use-case-description')).toHaveValue('Reviewed by the author.')
  await expect(page.getByRole('button', { name: 'Generate from context' })).toBeFocused()
})

test('selected Data Domain accompanies context generation', async ({ page }) => {
  // Enrich the draft with the selected business context without changing domain ownership.
  const calls = await setup(page)
  await page.getByRole('button', { name: 'Close context dialog', exact: true }).click()
  await page.locator('#use-case-domain').click()
  await page.getByRole('option', { name: 'Customer' }).click()
  await page.getByRole('button', { name: 'Generate from context' }).click()
  await pasteContext(page)
  await page.getByRole('button', { name: 'Validate context', exact: true }).click()
  await expect(page.getByRole('dialog').getByRole('status')).toContainText('Context validated.')
  const request = calls.find((call) => call.path === '/use-cases/validate-context')
  expect(request.body.domain_id).toBe(2)
  expect(request.body.context).toContain('Customer retention proposal')
  await page.getByRole('button', { name: 'Close and fill fields' }).click()
  await expect(page.locator('#use-case-domain')).toContainText('Customer')
  await expect(page.locator('#use-case-name')).toHaveValue(draft.name)
})

test('failure and closing before validation preserve the draft', async ({ page }) => {
  await setup(page, { status: 503 })
  await pasteContext(page)
  await page
    .getByRole('dialog')
    .getByRole('button', { name: 'Validate context', exact: true })
    .click()
  await expect(page.getByRole('alert')).toContainText('unavailable')
  await page.getByRole('button', { name: 'Close context dialog' }).click()
  await expect(page.locator('#use-case-name')).toHaveValue('')
})

test('rich paste strips executable content and stays usable across viewports and themes', async ({
  page,
}) => {
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  await setup(page)
  await pasteContext(
    page,
    `${contextHtml}<script>window.insecure=true</script><img src="bad" onerror="window.insecure=true">`,
  )
  const editor = page.getByRole('textbox', { name: 'Business context' })
  await expect(editor.locator('strong')).toHaveText('Customer retention proposal')
  await expect(editor.locator('script,img,[onerror]')).toHaveCount(0)
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    for (const width of [1536, 1024, 768, 390]) {
      await page.setViewportSize({ width, height: 1100 })
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
      const button = page
        .getByRole('dialog')
        .getByRole('button', { name: 'Validate context', exact: true })
      await button.hover()
      await button.focus()
      await expect(button).toBeFocused()
      await page.getByRole('dialog').getByRole('heading').click()
      await page.screenshot({
        path: `test-results/use-case-context-${theme}-${width}.png`,
        animations: 'disabled',
      })
    }
  }
  expect(errors).toEqual([])
})

test('live authenticated context validation with actual AI generation and screenshots', async ({
  page,
}) => {
  test.skip(
    !process.env.CONTEXT_LIVE_CREDENTIALS,
    'Requires isolated demonstration credentials and a configured AI provider',
  )
  test.setTimeout(180000)
  // Authenticate normally and use the deployed endpoint without API interception or fake generation.
  const credentials = JSON.parse(await readFile(process.env.CONTEXT_LIVE_CREDENTIALS, 'utf8'))
  const response = await page.request.post('/api/auth/login', {
    data: { username: credentials.username, password: credentials.password },
    headers: { 'X-Marketplace-CSRF': '1' },
  })
  expect(response.ok()).toBe(true)
  const output = process.env.E2E_ARTIFACT_DIR
  if (output) await mkdir(output, { recursive: true })
  await privateAccessMode(page)
  await page.goto('/#use-cases/create')
  await page.getByRole('button', { name: 'Generate from context' }).waitFor()
  if (output)
    await page.screenshot({
      path: path.join(output, 'use-case-context-create.png'),
      fullPage: true,
      animations: 'disabled',
    })
  await page.getByRole('button', { name: 'Generate from context' }).click()
  await pasteContext(page)
  if (output)
    await page.screenshot({
      path: path.join(output, 'use-case-context-dialog.png'),
      animations: 'disabled',
    })
  const resultPromise = page.waitForResponse((r) =>
    r.url().endsWith('/api/use-cases/validate-context'),
  )
  await page
    .getByRole('dialog')
    .getByRole('button', { name: 'Validate context', exact: true })
    .click()
  const result = await resultPromise
  expect(result.status(), await result.text()).toBe(200)
  await expect(page.getByRole('dialog').getByRole('status')).toContainText('Context validated.', {
    timeout: 150000,
  })
  if (output)
    await page.screenshot({
      path: path.join(output, 'use-case-context-validated.png'),
      animations: 'disabled',
    })
  await expect(page.locator('#use-case-name')).toHaveValue('')
  await page.getByRole('button', { name: 'Close and fill fields' }).click()
  const generated = await result.json()
  for (const [id, field] of [
    ['use-case-name', 'name'],
    ['use-case-description', 'description'],
    ['use-case-business-objective', 'business_objective'],
  ])
    await expect(page.locator(`#${id}`)).toHaveValue(generated[field])
  await page.getByRole('heading', { name: 'Create a use case', exact: true }).click()
  if (output)
    await page.screenshot({
      path: path.join(output, 'use-case-context-prefilled.png'),
      fullPage: true,
      animations: 'disabled',
    })
})

// Both form routes retain their original controls after removing the legacy benefit input.
test('create and edit omit the legacy expected value across layouts and themes', async ({
  page,
}) => {
  const calls = await setup(page)
  await page.getByRole('button', { name: 'Close context dialog', exact: true }).click()
  const output = process.env.E2E_ARTIFACT_DIR
  if (output) await mkdir(output, { recursive: true })
  for (const mode of ['create', '42/edit']) {
    await privateAccessMode(page)
    await page.goto(`/#use-cases/${mode}`)
    await expect(page.locator('#use-case-name')).toBeVisible()
    for (const theme of ['light', 'dark']) {
      await page.emulateMedia({ colorScheme: theme })
      for (const width of [1536, 768, 390]) {
        await page.setViewportSize({ width, height: 1000 })
        await expect(page.locator('#use-case-expected-value')).toHaveCount(0)
        await expect(page.locator('#use-case-business-objective')).toBeVisible()
        await expect(
          page.getByRole('button', {
            name: mode === 'create' ? 'Create use case' : 'Save changes',
            exact: true,
          }),
        ).toBeEnabled()
        if (output)
          await page.screenshot({
            path: `${output}/business-value-removed-${mode === 'create' ? 'create' : 'edit'}-${theme}-${width}.png`,
            fullPage: true,
            animations: 'disabled',
          })
      }
    }
  }
  await page.getByRole('button', { name: 'Save changes', exact: true }).click()
  await expect
    .poll(
      () => calls.filter((call) => call.path === '/use-cases/42' && call.method === 'PUT').length,
    )
    .toBe(1)
  const write = calls.find((call) => call.path === '/use-cases/42' && call.method === 'PUT')
  expect(write.body).not.toHaveProperty('expected_value')
})
