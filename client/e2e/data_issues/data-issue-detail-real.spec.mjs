import { mkdir } from 'node:fs/promises'
import { test, expect } from '../fixtures/browser.mjs'

const output = '../docs/screenshots/data-issue-detail'

async function createTriageIssue(page) {
  // Keep the retained reference issue unchanged when running repeatable browser regressions.
  const exampleResponse = await page.request.get('/api/data-issues/15')
  expect(exampleResponse.ok()).toBe(true)
  const example = await exampleResponse.json()
  const response = await page.request.post('/api/data-issues', {
    headers: { 'X-Marketplace-CSRF': '1' },
    data: {
      title: `Playwright triage verification ${Date.now()}`,
      description: example.description,
      expected_state: example.expected_state,
      business_impact: example.business_impact,
      category: 'QUALITY',
      data_domain_id: example.data_domain.id,
      subjects: example.subjects.map(({ subject_type, subject_id, role }) => ({
        subject_type,
        subject_id,
        role,
      })),
    },
  })
  expect(response.status()).toBe(201)
  return response.json()
}

test('real issue detail workspace and responsive layout', async ({ page }) => {
  // Development credentials opt this browser check into real FastAPI and MySQL responses.
  test.skip(!process.env.ISSUE_DETAIL_TEST_USERNAME, 'Development issue credentials required')
  const signedIn = await page.request.post('/api/auth/login', {
    data: {
      username: process.env.ISSUE_DETAIL_TEST_USERNAME,
      password: process.env.ISSUE_DETAIL_TEST_PASSWORD,
    },
  })
  expect(signedIn.ok()).toBe(true)
  await mkdir(output, { recursive: true })
  await page.setViewportSize({ width: 1536, height: 1024 })
  const current = await createTriageIssue(page)
  await page.goto(`/#data-issues/${current.id}`)
  await expect(page.getByRole('heading', { name: current.title })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Issue lifecycle' })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Problem' })).toBeVisible()
  await page.screenshot({ path: `${output}/overview-1536-light.png`, fullPage: true })
  await page.locator('.issue-lifecycle').screenshot({ path: `${output}/lifecycle.png` })
  await page.locator('.issue-next-step').screenshot({ path: `${output}/next-step.png` })
  await page.getByRole('button', { name: 'Start triage' }).click()
  await expect(page.getByRole('dialog', { name: 'Start triage' })).toBeVisible()
  // Helper and validation text must not stretch the neighbouring issue picker.
  const newIssuePicker = page.locator('#triage-new')
  const originalHeight = (await newIssuePicker.boundingBox()).height
  const expectAlignedIssuePickers = async () => {
    const newIssue = await newIssuePicker.boundingBox()
    const related = await page.locator('#triage-related').boundingBox()
    expect(newIssue.y).toBeCloseTo(related.y, 1)
    expect(newIssue.height).toBeCloseTo(originalHeight, 1)
    expect(related.height).toBeCloseTo(originalHeight, 1)
  }
  await newIssuePicker.click()
  await page.getByRole('option', { name: 'No, related to an existing issue', exact: true }).click()
  await expectAlignedIssuePickers()
  await page.getByRole('button', { name: 'Complete', exact: true }).click()
  await expectAlignedIssuePickers()
  await page.locator('#triage-related').click()
  await page.getByPlaceholder('Search for an issue', { exact: true }).fill('Reinsurance')
  await page.getByRole('option', { name: /Review the delivery commitment for Reinsurance/ }).click()
  await expectAlignedIssuePickers()
  await page.locator('#triage-quality').click()
  await page.getByRole('option', { name: 'No', exact: true }).click()
  await expectAlignedIssuePickers()
  await page.getByRole('button', { name: 'Cancel', exact: true }).click()
  await page.getByRole('button', { name: 'Start triage', exact: true }).click()
  await page.screenshot({ path: `${output}/start-triage-dialog.png`, fullPage: true })
  await page.getByRole('button', { name: 'Cancel' }).click()
  await page
    .locator('.issue-panel')
    .filter({ has: page.getByRole('heading', { name: 'Planning' }) })
    .getByRole('button', { name: 'Edit' })
    .click()
  await page
    .getByRole('dialog', { name: 'Edit planning' })
    .getByRole('button', { name: /Target date:/ })
    .click()
  await expect(page.getByRole('dialog', { name: 'Choose target date' })).toBeVisible()
  await page.screenshot({ path: `${output}/planning-calendar.png`, fullPage: true })
  await page.keyboard.press('Escape')
  await page.getByRole('button', { name: 'Cancel' }).click()
  await page
    .locator('.issue-panel')
    .filter({ has: page.getByRole('heading', { name: 'Problem' }) })
    .getByRole('button', { name: 'Edit' })
    .click()
  await expect(page.getByRole('dialog', { name: 'Edit problem' })).toBeVisible()
  await page.screenshot({ path: `${output}/edit-problem-dialog.png`, fullPage: true })
  await page.getByRole('button', { name: 'Cancel' }).click()
  await page.getByRole('tab', { name: 'History', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'History' })).toBeVisible()
  await page.screenshot({ path: `${output}/history-1536-light.png`, fullPage: true })
  await page.getByRole('button', { name: 'Overview', exact: true }).click()
  await page.evaluate(() => {
    document.documentElement.dataset.theme = 'dark'
  })
  await page.screenshot({ path: `${output}/overview-1536-dark.png`, fullPage: true })
  await page.setViewportSize({ width: 390, height: 844 })
  await page.screenshot({ path: `${output}/overview-390-dark.png`, fullPage: true })
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  await page.evaluate(() => {
    document.documentElement.dataset.theme = 'light'
  })
  await page.screenshot({ path: `${output}/overview-390-light.png`, fullPage: true })
})

test('a disposable issue keeps edits, comments and history after reload', async ({ page }) => {
  // A fresh issue exercises database persistence without changing the reference issue.
  test.skip(!process.env.ISSUE_DETAIL_TEST_USERNAME, 'Development issue credentials required')
  const signedIn = await page.request.post('/api/auth/login', {
    data: {
      username: process.env.ISSUE_DETAIL_TEST_USERNAME,
      password: process.env.ISSUE_DETAIL_TEST_PASSWORD,
    },
  })
  expect(signedIn.ok()).toBe(true)
  const exampleResponse = await page.request.get('/api/data-issues/15')
  expect(exampleResponse.ok()).toBe(true)
  const example = await exampleResponse.json()
  const createdResponse = await page.request.post('/api/data-issues', {
    headers: { 'X-Marketplace-CSRF': '1' },
    data: {
      title: `Playwright detail verification ${Date.now()}`,
      description: 'Confirm the detail workspace persists issue changes and discussion.',
      data_domain_id: example.data_domain.id,
      subjects: [],
    },
  })
  expect(createdResponse.status()).toBe(201)
  const created = await createdResponse.json()
  await page.goto(`/#data-issues/${created.id}`)
  await expect(page.getByRole('heading', { name: created.title })).toBeVisible()
  await page
    .locator('.issue-panel')
    .filter({ has: page.getByRole('heading', { name: 'Problem' }) })
    .getByRole('button', { name: 'Edit' })
    .click()
  await page
    .getByRole('dialog', { name: 'Edit problem' })
    .getByRole('textbox', { name: 'Expected outcome' })
    .fill('The delivery window is agreed and recorded.')
  await page
    .getByRole('dialog', { name: 'Edit problem' })
    .getByRole('button', { name: 'Save' })
    .click()
  await expect(page.getByText('The delivery window is agreed and recorded.')).toBeVisible()
  await page.getByRole('button', { name: 'Add comment' }).click()
  await page
    .getByRole('textbox', { name: 'Add a new comment' })
    .fill('Persisted discussion from the detail workspace.')
  await page.getByRole('button', { name: 'Post comment' }).click()
  await expect(page.getByText('Persisted discussion from the detail workspace.')).toBeVisible()
  await page.reload()
  await expect(page.getByText('The delivery window is agreed and recorded.')).toBeVisible()
  await expect(page.getByText('Persisted discussion from the detail workspace.')).toBeVisible()
  await mkdir(output, { recursive: true })
  await page.screenshot({ path: `${output}/persisted-discussion.png`, fullPage: true })
  await page.getByRole('tab', { name: 'History', exact: true }).click()
  await expect(page.getByText('Issue details updated')).toBeVisible()
  await page.getByRole('button', { name: 'Overview', exact: true }).click()
  await page.getByRole('button', { name: 'Start triage' }).click()
  const triageDialog = page.getByRole('dialog', { name: 'Start triage' })
  await expect(triageDialog).toBeVisible()
  await triageDialog.getByRole('button', { name: 'Discard changes' }).click()
  await expect(triageDialog).not.toBeVisible()
  await expect(page.getByText('Current stage: New')).toBeVisible()
  await page.reload()
  await expect(page.getByText('Current stage: New')).toBeVisible()
})

test('complete triage saves one revision and private evidence while discard saves nothing', async ({
  page,
}) => {
  test.skip(!process.env.ISSUE_DETAIL_TEST_USERNAME, 'Development issue credentials required')
  const signedIn = await page.request.post('/api/auth/login', {
    data: {
      username: process.env.ISSUE_DETAIL_TEST_USERNAME,
      password: process.env.ISSUE_DETAIL_TEST_PASSWORD,
    },
  })
  expect(signedIn.ok()).toBe(true)
  const current = await createTriageIssue(page)
  const revisionsBefore = await (
    await page.request.get(`/api/data-issues/${current.id}/revisions`)
  ).json()
  await page.goto(`/#data-issues/${current.id}`)
  await page.getByRole('button', { name: 'Start triage', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Start triage' })
  await dialog.locator('#triage-description').fill('This discarded draft must not be stored')
  await dialog.locator('input[type="file"]').setInputFiles({
    name: 'discarded.csv',
    mimeType: 'text/csv',
    buffer: Buffer.from('not,saved'),
  })
  await dialog.getByRole('button', { name: 'Discard changes', exact: true }).click()
  const discarded = await (await page.request.get(`/api/data-issues/${current.id}`)).json()
  expect(discarded.version).toBe(current.version)
  expect(discarded.description).toBe(current.description)
  expect(discarded.status).toBe('NEW')
  await page.getByRole('button', { name: 'Start triage', exact: true }).click()
  await dialog.locator('#triage-quality').click()
  await page.getByRole('option', { name: 'No', exact: true }).click()
  await dialog.locator('#triage-other-type').click()
  await page.getByRole('option', { name: 'Data product problem', exact: true }).click()
  await dialog.locator('#triage-type').click()
  await page.getByRole('option', { name: 'Data accuracy', exact: true }).click()
  await dialog.locator('#triage-description').fill('Reviewed reinsurance delivery concern')
  await dialog
    .locator('#triage-observed')
    .fill('Observed delivery leaves too little validation time')
  await dialog.locator('#triage-expected').fill('Delivery allows sufficient validation time')
  await dialog.locator('#triage-impact').fill('Recovery analysis needs manual reconciliation')
  await dialog.locator('#triage-new').click()
  await page.getByRole('option', { name: 'No, related to an existing issue', exact: true }).click()
  await dialog.locator('#triage-related').click()
  await page
    .getByPlaceholder('Search for an issue', { exact: true })
    .fill('Review the delivery commitment for Reinsurance')
  await page.getByRole('option', { name: /Review the delivery commitment for Reinsurance/ }).click()
  await dialog.locator('input[type="file"]').setInputFiles([
    {
      name: 'recovery.csv',
      mimeType: 'text/csv',
      buffer: Buffer.from('treaty,observed,expected\nA,1,2\n'),
    },
    {
      name: 'review.pdf',
      mimeType: 'application/pdf',
      buffer: Buffer.from('%PDF-1.4\nTriage review evidence\n%%EOF'),
    },
  ])
  const completedResponse = page.waitForResponse(
    (response) =>
      response.url().endsWith(`/data-issues/${current.id}/complete-triage`) &&
      response.request().method() === 'POST',
  )
  await dialog.getByRole('button', { name: 'Complete', exact: true }).click()
  expect((await completedResponse).status()).toBe(200)
  await expect(dialog).not.toBeVisible()
  await expect(page.getByRole('button', { name: 'Start planning', exact: true })).toBeVisible()
  await expect(page.getByText('Current stage: Triage')).toBeVisible()
  await page.reload()
  await expect(page.getByText('Observed delivery leaves too little validation time')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Start planning', exact: true })).toBeVisible()
  await expect(
    page.getByRole('button', { name: 'Download recovery.csv', exact: true }),
  ).toBeVisible()
  const saved = await (await page.request.get(`/api/data-issues/${current.id}`)).json()
  expect(saved.quality_dimension).toBe('ACCURACY')
  expect(saved.non_quality_issue_type).toBe('DATA_PRODUCT')
  expect(saved.related_issue_id).toBe(15)
  expect(saved.version).toBeGreaterThan(current.version)
  expect(saved.owner).toBeNull()
  const revisions = await (
    await page.request.get(`/api/data-issues/${current.id}/revisions`)
  ).json()
  expect(revisions).toHaveLength(revisionsBefore.length + 1)
  expect(revisions.some((revision) => revision.change_type === 'TRIAGE_COMPLETED')).toBe(true)
  const evidence = await (await page.request.get(`/api/data-issues/${current.id}/evidence`)).json()
  expect(evidence).toHaveLength(2)
  const csv = evidence.find((item) => item.attachment_filename === 'recovery.csv')
  const download = await page.request.get(`/api/data-issues/${current.id}/evidence/${csv.id}/file`)
  expect(await download.text()).toBe('treaty,observed,expected\nA,1,2\n')
  expect(download.headers()['x-content-type-options']).toBe('nosniff')
})

test('planning validation and discard leave the triaged issue unchanged', async ({ page }) => {
  test.skip(!process.env.ISSUE_DETAIL_TEST_USERNAME, 'Development issue credentials required')
  const signedIn = await page.request.post('/api/auth/login', {
    data: {
      username: process.env.ISSUE_DETAIL_TEST_USERNAME,
      password: process.env.ISSUE_DETAIL_TEST_PASSWORD,
    },
  })
  expect(signedIn.ok()).toBe(true)
  const before = await (await page.request.get('/api/data-issues/15')).json()
  test.skip(before.status !== 'TRIAGE', 'Reference issue must have completed triage')
  const actionsBefore = await (await page.request.get('/api/data-issues/15/actions')).json()
  const revisionsBefore = await (await page.request.get('/api/data-issues/15/revisions')).json()
  const writes = []
  page.on('request', (request) => {
    if (
      /\/api\/data-issues(?:\/|\?|$)/.test(request.url()) &&
      ['POST', 'PATCH', 'PUT', 'DELETE'].includes(request.method())
    )
      writes.push(`${request.method()} ${request.url()}`)
  })
  await page.setViewportSize({ width: 1366, height: 900 })
  await page.goto('/#data-issues/15')
  const start = page.getByRole('button', { name: 'Start planning', exact: true })
  const dialog = page.getByRole('dialog', { name: 'Plan remediation', exact: true })
  await start.click()
  await expect(dialog).toBeVisible()
  await expect(dialog.locator('#planning-approach')).toBeFocused()
  await expect(dialog.locator('.planning-action-row')).toHaveCount(2)
  await dialog.getByRole('button', { name: 'Add remediation action', exact: true }).click()
  await expect(dialog.locator('.planning-action-row')).toHaveCount(3)
  await dialog.getByRole('button', { name: 'Save for Planned', exact: true }).click()
  await expect(dialog.locator('#planning-action-3')).toHaveAttribute('aria-invalid', 'true')
  await dialog.getByRole('button', { name: 'Remove remediation action 3', exact: true }).click()
  await dialog.getByRole('radio', { name: 'Yes', exact: true }).check()
  await dialog.locator('#planning-blockers').fill('Await source mapping')
  await expect(dialog.locator('#planning-blockers-count')).toHaveText('20 / 1000')
  await dialog.getByRole('radio', { name: 'No', exact: true }).check()
  await expect(dialog.locator('#planning-blockers')).toHaveCount(0)
  await dialog.locator('#planning-notes').fill('Planning preview only')
  await expect(dialog.locator('#planning-notes-count')).toHaveText('21 / 1000')
  await dialog.getByRole('button', { name: 'Clear target resolution date', exact: true }).click()
  await dialog.getByRole('button', { name: 'Save for Planned', exact: true }).click()
  await expect(dialog.locator('#planning-target-error')).toBeVisible()
  await dialog.locator('#planning-target').click()
  const calendar = page.getByRole('dialog', { name: 'Choose target resolution date', exact: true })
  await expect(calendar).toBeVisible()
  await calendar.locator('[aria-current="date"]').click()
  for (const width of [1536, 1024, 390, 320]) {
    await page.setViewportSize({ width, height: width < 500 ? 844 : 1024 })
    for (const theme of ['light', 'dark']) {
      await page.evaluate((theme) => {
        document.documentElement.dataset.theme = theme
      }, theme)
      expect(await dialog.evaluate((element) => element.scrollWidth <= element.clientWidth)).toBe(
        true,
      )
      await page.screenshot({ path: test.info().outputPath(`planning-${width}-${theme}.png`) })
    }
  }
  await dialog.getByRole('button', { name: 'Cancel', exact: true }).click()
  await expect(start).toBeFocused()
  await start.click()
  await expect(dialog.locator('#planning-notes')).toHaveValue('')
  await dialog.getByRole('button', { name: 'Close Plan remediation', exact: true }).click()
  await start.click()
  await page.keyboard.press('Escape')
  await expect(dialog).not.toBeVisible()
  await start.click()
  await dialog.getByRole('button', { name: 'Discard changes', exact: true }).click()
  await expect(dialog).not.toBeVisible()
  expect(writes).toEqual([])
  const after = await (await page.request.get('/api/data-issues/15')).json()
  expect(after).toEqual(before)
  expect(await (await page.request.get('/api/data-issues/15/actions')).json()).toEqual(
    actionsBefore,
  )
  expect(await (await page.request.get('/api/data-issues/15/revisions')).json()).toEqual(
    revisionsBefore,
  )
})

test('Save for Planned stores the reviewed plan and one revision before offering in-progress status', async ({
  page,
}) => {
  test.skip(!process.env.ISSUE_DETAIL_TEST_USERNAME, 'Development issue credentials required')
  const signedIn = await page.request.post('/api/auth/login', {
    data: {
      username: process.env.ISSUE_DETAIL_TEST_USERNAME,
      password: process.env.ISSUE_DETAIL_TEST_PASSWORD,
    },
  })
  expect(signedIn.ok()).toBe(true)
  let issue = await createTriageIssue(page)
  const triaged = await page.request.post(`/api/data-issues/${issue.id}/start-triage`, {
    headers: { 'X-Marketplace-CSRF': '1' },
    data: { expected_version: issue.version },
  })
  expect(triaged.ok()).toBe(true)
  issue = await triaged.json()
  const before = await (await page.request.get(`/api/data-issues/${issue.id}/revisions`)).json()
  await page.goto(`/#data-issues/${issue.id}`)
  const start = page.getByRole('button', { name: 'Start planning', exact: true })
  await start.click()
  const dialog = page.getByRole('dialog', { name: 'Plan remediation', exact: true })
  await dialog.locator('#planning-notes').fill('Discard this draft')
  await dialog.getByRole('button', { name: 'Discard changes', exact: true }).click()
  expect((await (await page.request.get(`/api/data-issues/${issue.id}`)).json()).version).toBe(
    issue.version,
  )
  await start.click()
  await expect(dialog.locator('#planning-notes')).toHaveValue('')
  await dialog.locator('#planning-owner').click()
  await page.getByRole('option').nth(1).click()
  await dialog
    .locator('#planning-approach')
    .fill('Correct the source mapping and validate recovery totals.')
  await dialog.getByRole('radio', { name: 'Yes', exact: true }).check()
  await dialog.locator('#planning-blockers').fill('Await approved source mapping.')
  await dialog.locator('#planning-notes').fill('Agreed with the accountable owner.')
  const savedResponse = page.waitForResponse(
    (response) =>
      response.url().endsWith(`/data-issues/${issue.id}/complete-planning`) &&
      response.request().method() === 'POST',
  )
  await dialog.getByRole('button', { name: 'Save for Planned', exact: true }).click()
  const response = await savedResponse
  expect(response.status()).toBe(200)
  const saved = await response.json()
  expect(saved.status).toBe('PLANNED')
  expect(saved.version).toBeGreaterThan(issue.version)
  await expect(page.getByRole('button', { name: 'Start in progress', exact: true })).toBeVisible()
  await page.reload()
  await expect(page.getByRole('button', { name: 'Start in progress', exact: true })).toBeVisible()
  const retained = await (await page.request.get(`/api/data-issues/${issue.id}`)).json()
  expect(retained.remediation_approach).toBe(
    'Correct the source mapping and validate recovery totals.',
  )
  expect(retained.dependency_description).toBe('Await approved source mapping.')
  expect(retained.planning_notes).toBe('Agreed with the accountable owner.')
  const actions = await (await page.request.get(`/api/data-issues/${issue.id}/actions`)).json()
  expect(actions).toHaveLength(2)
  expect(actions[0].assigned_team_name).toBe('Data Engineering')
  const revisions = await (await page.request.get(`/api/data-issues/${issue.id}/revisions`)).json()
  expect(revisions).toHaveLength(before.length + 1)
  expect(revisions[0].change_type).toBe('PLANNING_COMPLETED')
})
