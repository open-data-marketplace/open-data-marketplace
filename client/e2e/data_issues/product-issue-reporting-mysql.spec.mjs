import { execFileSync } from 'node:child_process'
import { test, expect } from '../fixtures/browser.mjs'

function fixture(mode, data) {
  // The helper refuses databases without the _test suffix and scopes cleanup to this fixture.
  return execFileSync(
    '../server/.venv/bin/python',
    ['tests/issue_reporting_browser_fixture.py', mode],
    {
      cwd: '../server',
      env: {
        ...process.env,
        DB_NAME: process.env.ISSUE_REPORT_TEST_DB ?? 'marketplace_test',
        PYTHONPATH: '.',
      },
      input: data ? JSON.stringify(data) : undefined,
      encoding: 'utf8',
    },
  )
}

test('real session, product intake, person suggestions and MySQL persistence', async ({ page }) => {
  // Opt in only with a Vite development server proxying a FastAPI process on the isolated test database.
  test.skip(
    process.env.ISSUE_REPORT_MYSQL !== '1',
    'Requires test-database FastAPI and Vite development servers',
  )
  const data = JSON.parse(fixture('seed'))
  try {
    const login = await page.request.post('/api/auth/login', {
      data: { username: data.username, password: data.password },
      headers: { 'X-Marketplace-CSRF': '1' },
    })
    expect(login.ok()).toBe(true)
    await page.goto(`/#products/${data.product_id}`)
    await page.getByRole('button', { name: 'Actions' }).click()
    await expect(page.getByTestId('report-product-issue')).toBeVisible()
    for (const suggested of [false, true]) {
      if (suggested) await page.getByRole('button', { name: 'Actions' }).click()
      await page.getByTestId('report-product-issue').click()
      await expect(page.locator('.issue-context')).toContainText(data.product_name)
      await expect(page.locator('.issue-context')).toContainText(data.domain_name)
      await page
        .getByRole('textbox', { name: 'What is wrong?' })
        .fill('Browser integration concern')
      await page
        .getByRole('textbox', { name: 'Describe the issue' })
        .fill('Verified through the real API')
      if (suggested) {
        await page.getByRole('combobox', { name: 'Suggested assignee' }).click()
        await page.getByRole('searchbox', { name: 'Search names or roles' }).fill('steward')
        await page.getByRole('option', { name: /Reporting Product Owner/ }).click()
      }
      const confirmed = page.waitForResponse(
        (response) =>
          response.url().endsWith('/api/data-issues') && response.request().method() === 'POST',
      )
      await page.getByTestId('submit-product-issue').click()
      const response = await confirmed
      expect(response.status()).toBe(201)
      const issue = await response.json()
      expect(issue.owner).toBeNull()
      expect(issue.suggested_assignee_id).toBe(suggested ? data.owner_id : null)
      const read = await page.request.get(`/api/data-issues/${issue.id}`)
      expect((await read.json()).reporter.id).toBe(data.reporter_id)
      await expect(page.getByRole('status').filter({ hasText: issue.reference })).toBeVisible()
    }
    fixture('verify', data)
  } finally {
    fixture('cleanup', data)
  }
})
