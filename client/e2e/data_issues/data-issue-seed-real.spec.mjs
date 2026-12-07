import { execFileSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import { test, expect } from '../fixtures/browser.mjs'

test('seeded stages, immutable refinements, retry and optimistic concurrency', async ({
  page,
}, testInfo) => {
  test.setTimeout(240000)
  test.skip(
    process.env.ISSUE_SEED_MYSQL !== '1',
    'Requires an empty isolated seed browser database',
  )
  expect(['localhost', '127.0.0.1']).toContain(new URL(testInfo.project.use.baseURL).hostname)
  const server = fileURLToPath(new URL('../../../server/', import.meta.url))
  const data = JSON.parse(
    execFileSync(`${server}.venv/bin/python`, ['-m', 'tests.data_issue_seed_browser_fixture'], {
      cwd: server,
      env: { ...process.env, PYTHONPATH: '.' },
      encoding: 'utf8',
    }),
  )
  const headers = { 'X-Marketplace-CSRF': '1' }
  const login = await page.request.post('/api/auth/login', {
    headers,
    data: { username: data.username, password: data.password },
  })
  expect(login.status(), await login.text()).toBe(200)
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  const get = async (id, suffix = '') => {
    const response = await page.request.get(`/api/data-issues/${id}${suffix}`)
    expect(response.status(), await response.text()).toBe(200)
    return response.json()
  }
  const screenshots = async (name) => {
    for (const width of [1366, 390]) {
      await page.setViewportSize({ width, height: 900 })
      for (const theme of ['light', 'dark']) {
        await page.evaluate((value) => {
          document.documentElement.dataset.theme = value
        }, theme)
        if (name === 'seed-closed')
          await page.locator('[aria-labelledby="issue-resolution-title"]').scrollIntoViewIfNeeded()
        const dialog = page.locator('dialog[open]')
        const target = (await dialog.count()) ? dialog : page
        if (await dialog.count()) {
          if (name === 'seed-planning-diff')
            await dialog
              .locator('.history-change')
              .filter({ hasText: 'Remediation approach' })
              .scrollIntoViewIfNeeded()
          const bounds = await dialog.boundingBox()
          expect(bounds.x).toBeGreaterThanOrEqual(0)
          expect(bounds.x + bounds.width).toBeLessThanOrEqual(width)
          expect(await dialog.evaluate((node) => node.scrollWidth <= node.clientWidth)).toBe(true)
        }
        const path = testInfo.outputPath(`${name}-${width}-${theme}.png`)
        await target.screenshot({ path })
        await testInfo.attach(name, { path, contentType: 'image/png' })
      }
    }
    await page.setViewportSize({ width: 1366, height: 900 })
    await page.evaluate(() => {
      document.documentElement.dataset.theme = 'light'
    })
  }
  const stages = [
    ['NEW', 'New'],
    ['TRIAGE', 'Triage'],
    ['PLANNED', 'Planned'],
    ['IN_PROGRESS', 'In progress'],
    ['VERIFICATION', 'Verification'],
    ['CLOSED', 'Closed'],
  ]
  for (const [status, label] of stages) {
    const issue = data.issues.find((item) => item.status === status)
    await page.goto(`/#data-issues/${issue.id}`)
    await expect(page.getByRole('heading', { name: issue.title, exact: true })).toBeVisible()
    const current = await get(issue.id)
    expect(current.status).toBe(status)
    const position = stages.findIndex(([code]) => code === status)
    await expect(page.locator('.issue-lifecycle').getByRole('button')).toHaveCount(position)
    await expect(page.getByText(`Current stage: ${label}`, { exact: true })).toBeVisible()
    if (status !== 'CLOSED') {
      expect(current.resolution_summary).toBeNull()
      expect(current.closed_at).toBeNull()
    }
    if (status === 'NEW') {
      const actions = await get(issue.id, '/actions')
      expect(actions.items ?? actions).toEqual([])
      expect(current.remediation_approach).toBeNull()
    }
    if (position >= 2)
      await expect(page.locator('[aria-labelledby="issue-planning-title"]')).toContainText(
        current.remediation_approach,
      )
    if (status === 'IN_PROGRESS') {
      const actions = await get(issue.id, '/actions')
      for (const action of actions)
        await expect(page.locator('[aria-labelledby="issue-actions-title"]')).toContainText(
          action.title,
        )
    }
    if (status !== 'CLOSED') await screenshots(`seed-current-${status.toLowerCase()}`)
    if (status === 'VERIFICATION') {
      await page.getByRole('button', { name: 'Verification', exact: true }).click()
      const dialog = page.getByRole('dialog', { name: 'Verify resolution', exact: true })
      await expect(dialog.locator('#resolution-summary')).toHaveValue('')
      await expect(dialog.getByText('Resolved at', { exact: true })).toHaveCount(0)
      await screenshots('seed-verification')
      await dialog.getByRole('button', { name: 'Cancel', exact: true }).click()
    }
    if (status === 'CLOSED') {
      expect(current.verification_result).toBe('PASSED')
      expect(current.resolution_summary).toBeTruthy()
      await expect(
        page
          .locator('[aria-labelledby="issue-resolution-title"]')
          .getByText(current.resolution_summary, { exact: true }),
      ).toBeVisible()
      await expect(page.getByText('Resolved at', { exact: true })).toBeVisible()
      await expect(page.getByText('Resolved by', { exact: true })).toBeVisible()
      await screenshots('seed-closed')
    }
    for (const [code, stage] of stages.slice(0, position)) {
      await page
        .locator('.issue-lifecycle')
        .getByRole('button', { name: stage, exact: true })
        .click()
      const dialog = page.getByRole('dialog')
      await expect(dialog.getByText(stage, { exact: true })).toBeVisible()
      const selected = await get(issue.id, `/lifecycle/${code}`)
      const revisions = await get(issue.id, '/revisions')
      const matching = revisions
        .filter((row) => row.status === (code === 'VERIFICATION' ? 'CLOSED' : code))
        .sort((left, right) => left.revision_number - right.revision_number)
      const expected = code === 'NEW' ? matching[0] : matching.at(-1)
      expect(selected.history.current_version.id).toBe(expected.id)
      if (stage === 'Verification') {
        await expect(dialog).toContainText(current.resolution_summary)
        await expect(dialog.getByText('Resolved by', { exact: true })).toBeVisible()
      }
      if (status === 'CLOSED') await screenshots(`seed-history-${code.toLowerCase()}`)
      await dialog.getByRole('button', { name: 'Close', exact: true }).click()
    }
    if (['TRIAGE', 'PLANNED', 'IN_PROGRESS'].includes(status)) {
      const versions = await get(issue.id, '/revisions')
      const selected = versions.find(
        (row) =>
          row.status === status &&
          row.change_type ===
            { TRIAGE: 'EDITED', PLANNED: 'PLANNING_EDITED', IN_PROGRESS: 'ACTION_CHANGED' }[status],
      )
      expect(selected).toBeTruthy()
      await page.getByRole('tab', { name: 'History', exact: true }).click()
      await expect(page.locator('.issue-revisions__list button')).toHaveCount(versions.length)
      await page
        .getByRole('button', {
          name: `Version ${selected.revision_number} · ${label}`,
          exact: true,
        })
        .click()
      const dialog = page.getByRole('dialog', { name: 'History details', exact: true })
      await expect(dialog.locator('.history-change').first()).toBeVisible()
      await dialog.getByRole('button', { name: 'Close', exact: true }).click()
      await page.getByRole('button', { name: 'Overview', exact: true }).click()
    }
  }
  const retry = await get(data.retry_id)
  expect(retry.status).toBe('CLOSED')
  const versions = await get(data.retry_id, '/revisions')
  expect(versions.some((row) => row.change_type === 'VERIFICATION_REJECTED')).toBe(true)
  const refinement = versions.find((row) => row.change_type === 'PLANNING_EDITED')
  await page.goto(`/#data-issues/${data.retry_id}`)
  await page.getByRole('tab', { name: 'History', exact: true }).click()
  await page
    .getByRole('button', { name: `Version ${refinement.revision_number} · Planned`, exact: true })
    .click()
  const history = page.getByRole('dialog', { name: 'History details', exact: true })
  await expect(history.locator('del').first()).toBeVisible()
  await expect(history.locator('ins').first()).toBeVisible()
  await screenshots('seed-planning-diff')
  await history.getByRole('button', { name: 'Close', exact: true }).click()
  const failed = versions.find((row) => row.change_type === 'VERIFICATION_REJECTED')
  await page
    .getByRole('button', { name: `Version ${failed.revision_number} · In progress`, exact: true })
    .click()
  await expect(history).toContainText('Failed')
  await screenshots('seed-failed-review')
  await history.getByRole('button', { name: 'Close', exact: true }).click()

  const editable = data.issues.find((item) => item.key === 'customer.02')
  const before = await get(editable.id)
  expect(before.status).toBe('PLANNED')
  const oldVersions = await get(editable.id, '/revisions')
  await page.goto(`/#data-issues/${editable.id}`)
  await page
    .locator('[aria-labelledby="issue-problem-title"]')
    .getByRole('button', { name: 'Edit', exact: true })
    .click()
  const edit = page.getByRole('dialog', { name: 'Edit problem', exact: true })
  const description = `${before.description}\nReviewed migrated-customer scope.`
  await edit.getByRole('textbox', { name: 'Description', exact: true }).fill(description)
  const [patch] = await Promise.all([
    page.waitForResponse(
      (response) =>
        response.url().endsWith(`/data-issues/${editable.id}`) &&
        response.request().method() === 'PATCH',
    ),
    edit.getByRole('button', { name: 'Save', exact: true }).click(),
  ])
  expect(patch.status(), await patch.text()).toBe(200)
  const stale = await page.request.patch(`/api/data-issues/${editable.id}`, {
    headers,
    data: { expected_version: before.version, title: 'Stale scope must not be saved' },
  })
  expect(stale.status()).toBe(409)
  expect(await get(editable.id, '/revisions')).toHaveLength(oldVersions.length + 1)
  expect((await get(editable.id)).description).toBe(description)
  await page.goto(`/#data-issues/${editable.id}`)
  await expect(page.getByText(description, { exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Start in progress', exact: true }).click()
  const start = page.getByRole('dialog', { name: 'Start remediation', exact: true })
  await expect(start).toContainText('Responsible owner')
  await screenshots('seed-start-remediation')
  const [started] = await Promise.all([
    page.waitForResponse(
      (response) =>
        response.url().endsWith(`/data-issues/${editable.id}/start`) &&
        response.request().method() === 'POST',
    ),
    start.getByRole('button', { name: 'Start remediation', exact: true }).click(),
  ])
  expect(started.status(), await started.text()).toBe(200)
  expect((await get(editable.id)).status).toBe('IN_PROGRESS')
  expect(await get(editable.id, '/revisions')).toHaveLength(oldVersions.length + 2)
  await expect(page.getByText('Current stage: In progress', { exact: true })).toBeVisible()
  expect(errors).toEqual([])
})
