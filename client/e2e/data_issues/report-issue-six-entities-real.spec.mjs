import { execFileSync } from 'node:child_process'
import { test, expect } from '../fixtures/browser.mjs'

function database(mode, data) {
  // Read the same configured development MySQL database independently of the browser API.
  return JSON.parse(
    execFileSync(
      '../server/.venv/bin/python',
      ['tests/issue_reporting_entity_e2e_verify.py', mode],
      {
        cwd: '../server',
        env: { ...process.env, PYTHONPATH: '.' },
        input: data ? JSON.stringify(data) : undefined,
        encoding: 'utf8',
      },
    ),
  )
}

const scenarios = [
  {
    kind: 'data_product',
    route: 'products',
    subject: 'data_product',
    category: 'COVERAGE',
    categoryLabel: 'Missing data or coverage',
    concern: 'required profile fields for reuse need clarification',
    description: (name) =>
      `${name} promises governed, reusable customer and party information. The required profile fields for downstream reuse should be stated more clearly.`,
    expected: 'Document the mandatory profile fields and their expected availability.',
    impact: 'Servicing teams need reliable profile fields when reusing customer context.',
  },
  {
    kind: 'business_term',
    route: 'business-terms',
    subject: 'business_term',
    category: 'SEMANTICS',
    categoryLabel: 'Definition or meaning',
    concern: 'customer definition scope needs clarification',
    description: (name) =>
      `${name} is defined as a party receiving or holding a product or service. Please clarify how this meaning differs from a prospective party in the same glossary.`,
    expected: 'Clarify the boundary between Customer and Prospect in the term definition.',
    impact:
      'A shared interpretation helps teams classify customer and prospect records consistently.',
  },
  {
    kind: 'asset',
    route: 'assets',
    subject: 'asset',
    category: 'GOVERNANCE',
    categoryLabel: 'Ownership or governance',
    concern: 'profile identifier metadata needs a usage rule',
    description: (name) =>
      `${name} is described as the customer profile identifier. Its page should state whether downstream consumers may rely on it as a stable identifier.`,
    expected: 'Document the identifier stability and intended usage for this Asset.',
    impact: 'Consumers need a dependable key when joining customer profile data.',
  },
  {
    kind: 'data_quality',
    route: 'assets',
    query: '?tab=data-quality',
    subject: 'asset',
    category: 'QUALITY',
    concern: 'identifier uniqueness check scope needs clarification',
    description: (name, checkName) =>
      `The Data quality tab for ${name} lists ${checkName}. Please clarify the population and time window to which this uniqueness check applies.`,
    expected: 'Document the evaluated population and timing for this configured check.',
    impact: 'Consumers can interpret the check result consistently during profile reconciliation.',
  },
  {
    kind: 'use_case',
    route: 'use-cases',
    subject: 'use_case',
    category: 'PRODUCT_CONTRACT',
    categoryLabel: 'Product delivery or commitment',
    concern: 'customer context inputs need clarification',
    description: (name) =>
      `${name} aims to give servicing teams a consistent customer context. The required source inputs and refresh expectations should be explicit.`,
    expected: 'Identify the source inputs and refresh expectations for the use case.',
    impact: 'Servicing teams need consistent customer context for their decisions.',
  },
  {
    kind: 'glossary',
    route: 'glossary',
    subject: 'glossary',
    category: 'GOVERNANCE',
    categoryLabel: 'Ownership or governance',
    concern: 'customer relationship term coverage needs review',
    description: (name) =>
      `${name} covers parties, customer identities and customer relationships. Please make the intended coverage of relationship terminology explicit.`,
    expected: 'State the glossary scope for customer relationship terms.',
    impact: 'Teams can find and apply consistent relationship terminology.',
  },
]

test('six real report flows persist exact catalogue identities in MySQL', async ({ page }) => {
  // Explicit opt-in keeps normal Playwright runs free of development database writes.
  test.skip(process.env.ISSUE_REPORT_SIX_REAL !== '1', 'Requires local development API and MySQL')
  test.skip(
    !process.env.ISSUE_REPORT_E2E_USERNAME || !process.env.ISSUE_REPORT_E2E_PASSWORD,
    'Requires local development login credentials',
  )
  const browserTarget = new URL(process.env.E2E_BASE_URL ?? 'http://127.0.0.1:8080')
  expect(['127.0.0.1', 'localhost']).toContain(browserTarget.hostname)
  const sources = database('sources')
  const run = `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`
  const failures = []
  const matrix = []
  const selected = process.env.ISSUE_REPORT_SCENARIO
    ? scenarios.filter((scenario) => scenario.kind === process.env.ISSUE_REPORT_SCENARIO)
    : scenarios
  expect(selected.length).toBeGreaterThan(0)
  page.on('pageerror', (error) => failures.push(error.message))
  const login = await page.request.post('/api/auth/login', {
    data: {
      username: process.env.ISSUE_REPORT_E2E_USERNAME,
      password: process.env.ISSUE_REPORT_E2E_PASSWORD,
    },
    headers: { 'X-Marketplace-CSRF': '1' },
  })
  expect(login.status()).toBe(200)
  const reporter = await login.json()
  await page.goto('/')
  for (const scenario of selected) {
    const source = sources[scenario.kind]
    const width = scenario.kind === 'data_quality' ? 390 : 1440
    await page.setViewportSize({ width, height: width === 390 ? 844 : 900 })
    await page.evaluate(
      (theme) => localStorage.setItem('marketplace-appearance', theme),
      scenario.kind === 'data_quality' ? 'dark' : 'light',
    )
    await page.goto(`/#${scenario.route}/${source.id}${scenario.query ?? ''}`)
    await page.reload()
    await expect(page.locator('body')).toContainText(source.name)
    if (scenario.kind !== 'data_quality')
      await expect
        .poll(async () => (await page.locator('body').innerText()).includes(source.context))
        .toBe(true)
    if (scenario.kind === 'data_quality') {
      await expect(page.getByRole('tab', { name: 'Data quality' })).toHaveAttribute(
        'aria-selected',
        'true',
      )
      await expect(page.getByText(source.check_name, { exact: true }).first()).toBeVisible()
    }
    await page.getByRole('button', { name: 'Actions' }).first().click()
    await expect(page.getByRole('menuitem', { name: 'Report an issue' })).toBeVisible()
    await page.getByRole('menuitem', { name: 'Report an issue' }).click()
    const dialog = page.getByRole('dialog', { name: 'Report an issue' })
    await expect(dialog).toBeVisible()
    await expect(dialog.locator('.issue-context')).toContainText(source.name)
    await expect(dialog.getByRole('textbox', { name: 'What is wrong?' })).toBeVisible()
    await expect(dialog.getByRole('textbox', { name: 'Describe the issue' })).toBeVisible()
    await expect(dialog.getByRole('button', { name: 'Submit issue' })).toBeEnabled()
    if (scenario.kind === 'data_product' || scenario.kind === 'data_quality') {
      await page.screenshot({ path: test.info().outputPath(`${scenario.kind}-dialog.png`) })
      const box = await dialog.boundingBox()
      expect(box.x).toBeGreaterThanOrEqual(0)
      expect(box.x + box.width).toBeLessThanOrEqual(width)
    }
    const title = `[E2E Report Issue] ${source.name}: ${scenario.concern} (${run})`
    const description = scenario.description(source.name, source.check_name)
    await dialog.getByRole('textbox', { name: 'What is wrong?' }).fill(title)
    await dialog.getByRole('textbox', { name: 'Describe the issue' }).fill(description)
    await dialog.getByRole('textbox', { name: 'Expected outcome' }).fill(scenario.expected)
    await dialog.getByRole('textbox', { name: 'Business impact' }).fill(scenario.impact)
    if (scenario.categoryLabel) {
      await dialog.getByRole('combobox', { name: 'Issue type' }).click()
      await dialog.getByRole('option', { name: scenario.categoryLabel }).click()
    } else {
      await expect(dialog.getByRole('combobox', { name: 'Issue type' })).toContainText(
        'Data quality',
      )
    }
    if (scenario.kind === 'data_product') {
      await dialog.getByRole('combobox', { name: 'Suggested assignee' }).click()
      await dialog.getByRole('searchbox', { name: 'Search names or roles' }).fill('Emma')
      await dialog
        .getByRole('option', { name: /Emma van Dijk/ })
        .first()
        .click()
    }
    const created = page.waitForResponse(
      (response) =>
        response.url().endsWith('/api/data-issues') && response.request().method() === 'POST',
    )
    await dialog.getByRole('button', { name: 'Submit issue' }).click()
    const response = await created
    expect(response.status(), `${scenario.kind} creation failed: ${await response.text()}`).toBe(
      201,
    )
    const payload = response.request().postDataJSON()
    const issue = await response.json()
    expect(payload).toMatchObject({
      title,
      description,
      expected_state: scenario.expected,
      business_impact: scenario.impact,
      category: scenario.category,
      subjects: [{ subject_type: scenario.subject, subject_id: source.id, role: 'PRIMARY' }],
    })
    expect(payload.data_domain_id).toBe(source.domain_id)
    expect(payload.suggested_assignee_id).toBe(
      scenario.kind === 'data_product' ? source.owner_id : null,
    )
    expect(issue.reference).toMatch(/^DI-/)
    expect(issue.subjects).toEqual(
      expect.arrayContaining([
        expect.objectContaining({
          subject_type: scenario.subject,
          subject_id: source.id,
          role: 'PRIMARY',
        }),
      ]),
    )
    await expect(dialog).toHaveCount(0)
    await expect(page.getByRole('status').filter({ hasText: issue.reference })).toBeVisible()
    const stored = database('verify', {
      issue_id: issue.id,
      title,
      description,
      expected_state: scenario.expected,
      business_impact: scenario.impact,
      category: scenario.category,
      data_domain_id: source.domain_id,
      reporter_id: reporter.id,
      suggested_assignee_id: scenario.kind === 'data_product' ? source.owner_id : null,
      subject_type: scenario.subject,
      subject_id: source.id,
    })
    expect(stored.stored_entity_key).toBe(source.id)
    await page.goto(`/#data-issues/${issue.id}`)
    await expect(page.locator('body')).toContainText(title)
    matrix.push({
      entity_type: scenario.kind,
      source: source.name,
      source_key: source.id,
      issue_id: issue.id,
      ...stored,
      result: 'PASS',
    })
    process.stdout.write(`${JSON.stringify(matrix.at(-1))}\n`)
  }
  if (!process.env.ISSUE_REPORT_SCENARIO) {
    // A closed Product dialog cannot carry its subject into a later Business Term report.
    await page.goto(`/#products/${sources.data_product.id}`)
    await page.getByRole('button', { name: 'Actions' }).click()
    await page.getByRole('menuitem', { name: 'Report an issue' }).click()
    await expect(page.getByRole('dialog', { name: 'Report an issue' })).toContainText(
      sources.data_product.name,
    )
    await page
      .getByRole('dialog', { name: 'Report an issue' })
      .getByRole('button', { name: 'Cancel' })
      .click()
    await page.goto(`/#business-terms/${sources.business_term.id}`)
    await page.getByRole('button', { name: 'Actions' }).click()
    await page.getByRole('menuitem', { name: 'Report an issue' }).click()
    await expect(page.getByRole('dialog', { name: 'Report an issue' })).toContainText(
      sources.business_term.name,
    )
    await expect(page.getByRole('dialog', { name: 'Report an issue' })).not.toContainText(
      sources.data_product.name,
    )
    await page
      .getByRole('dialog', { name: 'Report an issue' })
      .getByRole('button', { name: 'Cancel' })
      .click()
    for (const variant of [
      { kind: 'glossary', route: 'glossary', width: 390, height: 844, theme: 'light' },
      { kind: 'data_product', route: 'products', width: 1440, height: 900, theme: 'dark' },
    ]) {
      // Empty dialogs also retain usable controls and close behavior in the opposite theme/viewport pair.
      await page.setViewportSize({ width: variant.width, height: variant.height })
      await page.evaluate(
        (theme) => localStorage.setItem('marketplace-appearance', theme),
        variant.theme,
      )
      await page.goto(`/#${variant.route}/${sources[variant.kind].id}`)
      await page.reload()
      await page.getByRole('button', { name: 'Actions' }).first().click()
      await page.getByRole('menuitem', { name: 'Report an issue' }).click()
      const dialog = page.getByRole('dialog', { name: 'Report an issue' })
      await expect(dialog).toContainText(sources[variant.kind].name)
      await page.screenshot({
        path: test.info().outputPath(`${variant.kind}-${variant.width}-${variant.theme}.png`),
      })
      const box = await dialog.boundingBox()
      expect(box.x).toBeGreaterThanOrEqual(0)
      expect(box.x + box.width).toBeLessThanOrEqual(variant.width)
      await dialog.getByRole('button', { name: 'Close Report an issue' }).click()
      await expect(dialog).toHaveCount(0)
    }
  }
  expect(matrix).toHaveLength(selected.length)
  expect(failures).toEqual([])
})
