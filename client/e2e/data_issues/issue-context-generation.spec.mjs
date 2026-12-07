import { test, expect, privateAccessMode } from '../fixtures/browser.mjs'
import { uxCatalogue } from '../fixtures/ux-regression.mjs'

test('reporter validates context and reviews the filled issue before submitting', async ({
  page,
}) => {
  // Exercise the rendered product intake with an isolated generation response.
  await uxCatalogue(page)
  await privateAccessMode(page)
  await page.route('**/api/agent/readiness', (route) => route.fulfill({ json: { ready: true } }))
  await page.route('**/api/data-issues**', (route) => route.fulfill({ json: [] }))
  const requests = []
  await page.route('**/api/data-issues/validate-context', (route) => {
    requests.push(route.request().postDataJSON())
    if (requests.length === 1)
      return route.fulfill({ status: 503, json: { detail: 'Context validation is busy.' } })
    return route.fulfill({
      json: {
        title: 'Missing renewal data',
        description: 'Renewal records are absent.',
        expected_state: 'Renewal records should be present.',
        business_impact: 'Retention analysis is delayed.',
        category: 'COVERAGE',
        suggested_assignee_id: 12,
        suggested_assignee_name: 'Alex Example',
        evidence_url: 'https://example.test/generated-evidence',
      },
    })
  })
  await page.goto('/#products/1')
  await page.getByRole('button', { name: 'Actions' }).click()
  await page.getByTestId('report-product-issue').click()
  const issue = page.getByRole('dialog', { name: 'Report an issue' })
  await expect(issue.getByRole('button', { name: 'Generate from context' })).toBeVisible()
  await issue.getByRole('button', { name: 'Generate from context' }).click()
  const context = page.getByRole('dialog', { name: 'Generate issue from context' })
  await expect(context).toContainText('suggest an issue type')
  await context.getByRole('textbox', { name: 'Issue context' }).fill('Renewal meeting notes')
  await context.getByRole('button', { name: 'Validate context' }).click()
  await expect(context.getByRole('alert')).toContainText('busy')
  await context.getByRole('button', { name: 'Validate context' }).click()
  await expect(context).toContainText('Context validated')
  await expect(issue.getByRole('textbox', { name: 'What is wrong?' })).toHaveValue('')
  await context.getByRole('button', { name: 'Close and fill fields' }).click()
  await expect(issue.getByRole('textbox', { name: 'What is wrong?' })).toHaveValue(
    'Missing renewal data',
  )
  await expect(issue.getByRole('textbox', { name: 'Expected outcome' })).toHaveValue(
    'Renewal records should be present.',
  )
  await expect(issue).toContainText('Missing data or coverage')
  await expect(issue).toContainText('Alex Example')
  await expect(issue.locator('input[name="evidence_url"]')).toHaveValue(
    'https://example.test/generated-evidence',
  )
  expect(requests).toEqual([
    {
      context: 'Renewal meeting notes',
      subject: { subject_type: 'data_product', subject_id: 1, role: 'PRIMARY' },
      data_domain_id: 11,
      category: null,
    },
    {
      context: 'Renewal meeting notes',
      subject: { subject_type: 'data_product', subject_id: 1, role: 'PRIMARY' },
      data_domain_id: 11,
      category: null,
    },
  ])
  await page.screenshot({ path: '/tmp/issue-context-generation.png' })
  // The nested dialog and the filled form must remain usable on a narrow dark viewport.
  await page.setViewportSize({ width: 390, height: 844 })
  await page.evaluate(() => {
    document.documentElement.dataset.theme = 'dark'
  })
  await page.screenshot({ path: '/tmp/issue-context-filled-narrow-dark.png' })
  await issue.getByRole('button', { name: 'Generate from context' }).click()
  await expect(context).toBeVisible()
  await page.screenshot({ path: '/tmp/issue-context-narrow-dark.png' })
  await context.getByRole('button', { name: 'Validate context' }).scrollIntoViewIfNeeded()
  await page.screenshot({ path: '/tmp/issue-context-narrow-dark-footer.png' })
})

test('Asset quality reports send the selected subject, Domain and Quality type', async ({
  page,
}) => {
  // Quality intake begins from the Asset's quality tab and grounds validation in that Asset.
  await uxCatalogue(page)
  await privateAccessMode(page)
  await page.route('**/api/agent/readiness', (route) => route.fulfill({ json: { ready: true } }))
  let request
  await page.route('**/api/data-issues/validate-context', (route) => {
    request = route.request().postDataJSON()
    return route.fulfill({
      json: {
        title: 'Renewal completeness failed',
        description: 'Renewal IDs are missing.',
        category: 'QUALITY',
      },
    })
  })
  await page.goto('/#assets/425')
  await page.getByRole('tab', { name: 'Data quality' }).click()
  await page.getByRole('button', { name: 'Actions' }).click()
  await page.getByTestId('report-asset-issue').click()
  const issue = page.getByRole('dialog', { name: 'Report an issue' })
  await expect(issue).toContainText('Data quality')
  await expect(issue.getByRole('button', { name: 'Generate from context' })).toBeDisabled()
  await issue.getByRole('combobox', { name: 'Responsible Data Domain' }).click()
  await page.getByRole('option', { name: 'Customer', exact: true }).click()
  await issue.getByRole('button', { name: 'Generate from context' }).click()
  const context = page.getByRole('dialog', { name: 'Generate issue from context' })
  await expect(context).toContainText('quality concern and expected outcome')
  await context
    .getByRole('textbox', { name: 'Issue context' })
    .fill('Renewal IDs were missing yesterday')
  await context.getByRole('button', { name: 'Validate context' }).click()
  await expect(context).toContainText('Context validated')
  expect(request).toMatchObject({
    subject: { subject_type: 'asset', subject_id: 425, role: 'PRIMARY' },
    data_domain_id: expect.any(Number),
    category: 'QUALITY',
  })
  await context.getByRole('button', { name: 'Close and fill fields' }).click()
  await expect(issue.getByRole('textbox', { name: 'What is wrong?' })).toHaveValue(
    'Renewal completeness failed',
  )
  await page.screenshot({ path: '/tmp/asset-quality-issue-context.png' })
})
