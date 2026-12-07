import { execFileSync } from 'node:child_process'
import { createHash } from 'node:crypto'
import { writeFile } from 'node:fs/promises'
import { fileURLToPath } from 'node:url'
import { test, expect } from '../fixtures/browser.mjs'

const server = fileURLToPath(new URL('../../../server/', import.meta.url))
test.use({ trace: 'retain-on-failure', screenshot: 'only-on-failure', actionTimeout: 15000 })

function fixture(mode, data) {
  // Only the guarded test helper creates catalogue context; lifecycle writes always use the real API.
  return JSON.parse(
    execFileSync(
      `${server}.venv/bin/python`,
      ['tests/data_issue_lifecycle_browser_fixture.py', mode],
      {
        cwd: server,
        env: {
          ...process.env,
          DB_NAME: process.env.ISSUE_LIFECYCLE_TEST_DB ?? 'marketplace_test',
          PYTHONPATH: '.',
        },
        input: data ? JSON.stringify(data) : undefined,
        encoding: 'utf8',
      },
    ) || 'null',
  )
}

function dateAfter(days) {
  return new Date(Date.now() + days * 86400000).toISOString().slice(0, 10)
}

async function select(page, id, label) {
  await page.locator(`#${id}`).click()
  await page.getByRole('option', { name: label, exact: true }).click()
}

async function chooseDate(page, id, date) {
  await page.locator(`#${id}`).click()
  const calendar = page.locator('.marketplace-date-field__panel')
  await expect(calendar).toBeVisible()
  for (
    let month = 0;
    month < 24 && !(await calendar.locator(`[data-date="${date}"]`).count());
    month++
  ) {
    const first = await calendar.locator('[data-date]').first().getAttribute('data-date')
    const previousLabel = await calendar.locator('strong').innerText()
    await calendar
      .getByRole('button', { name: first > date ? /^Previous month from/ : /^Next month from/ })
      .click()
    await expect(calendar.locator('strong')).not.toHaveText(previousLabel)
  }
  await calendar.locator(`[data-date="${date}"]`).click()
}

async function savedResponse(page, path, action, multipart = false) {
  // Assert what the browser actually sent, rather than substituting an API fixture response.
  const session = multipart ? await page.context().newCDPSession(page) : null
  let requestId
  if (session) {
    session.on('Network.requestWillBeSent', (event) => {
      if (event.request.url.endsWith(path) && event.request.method === 'POST')
        requestId = event.requestId
    })
    await session.send('Network.enable')
  }
  const waiting = page.waitForResponse(
    (response) =>
      response.url().endsWith(path) && ['POST', 'PATCH'].includes(response.request().method()),
  )
  try {
    const [response] = await Promise.all([waiting, action()])
    expect(response.status(), await response.text()).toBe(200)
    const request = response.request()
    // Chromium omits file-containing multipart bodies from Playwright's postDataBuffer.
    const raw = multipart
      ? (await session.send('Network.getRequestPostData', { requestId })).postData
      : null
    const payload = multipart
      ? JSON.parse(raw.match(/name="data"\r\n\r\n([^\r]+)/)[1])
      : request.postDataJSON()
    const saved = { payload, issue: await response.json() }
    const artifact = test
      .info()
      .outputPath(`${path.replaceAll('/', '-')}-${saved.issue.version}.json`)
    await writeFile(
      artifact,
      JSON.stringify(
        {
          method: request.method(),
          path,
          contentType: request.headers()['content-type'],
          ...saved,
        },
        null,
        2,
      ),
    )
    await test
      .info()
      .attach('lifecycle-request-response', { path: artifact, contentType: 'application/json' })
    return saved
  } finally {
    await session?.detach()
  }
}

test('real NEW → CLOSED lifecycle, failed review, retry and immutable MySQL history', async ({
  page,
  playwright,
}, testInfo) => {
  test.setTimeout(360000)
  test.skip(
    process.env.ISSUE_LIFECYCLE_MYSQL !== '1',
    'Requires isolated MySQL, FastAPI and Vite development servers',
  )
  expect(['localhost', '127.0.0.1', '[::1]']).toContain(
    new URL(testInfo.project.use.baseURL).hostname,
  )
  const data = fixture('seed')
  const headers = { 'X-Marketplace-CSRF': '1' }
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  const records = []
  let issueId
  let previous
  let agreedPlan
  const inspect = () => fixture('inspect', { issue_id: issueId, marker: data.marker })
  const get = async (suffix = '') => {
    const response = await page.request.get(`/api/data-issues/${issueId}${suffix}`)
    expect(response.ok(), await response.text()).toBe(true)
    return response.json()
  }
  const screenshot = async (name) => {
    const path = testInfo.outputPath(`${name}.png`)
    const dialog = page.locator('dialog[open]')
    if (await dialog.count()) await dialog.screenshot({ path })
    else await page.screenshot({ path, fullPage: true })
    await testInfo.attach(name, { path, contentType: 'image/png' })
  }
  const dialogScreenshots = async (name) => {
    const viewport = page.viewportSize()
    const dialog = page.locator('dialog[open]')
    for (const width of [1366, 1024, 390, 320]) {
      await page.setViewportSize({ width, height: width < 500 ? 844 : 900 })
      for (const theme of ['light', 'dark']) {
        await page.evaluate((value) => {
          document.documentElement.dataset.theme = value
        }, theme)
        const bounds = await dialog.boundingBox()
        expect(bounds.x).toBeGreaterThanOrEqual(0)
        expect(bounds.y).toBeGreaterThanOrEqual(0)
        expect(bounds.x + bounds.width).toBeLessThanOrEqual(width)
        expect(bounds.y + bounds.height).toBeLessThanOrEqual(width < 500 ? 844 : 900)
        expect(await dialog.evaluate((element) => element.scrollWidth <= element.clientWidth)).toBe(
          true,
        )
        await dialog.locator('.tag-dialog__body').evaluate((element) => {
          element.scrollTop = 0
        })
        await screenshot(`${name}-${width}-${theme}`)
        if (width === 1366)
          await page.screenshot({
            path: testInfo.outputPath(`${name}-${width}-${theme}-overlay.png`),
          })
      }
    }
    await page.setViewportSize(viewport)
    await page.evaluate(() => {
      document.documentElement.dataset.theme = 'light'
    })
  }
  const checkpoint = async (status, action, expected = {}, changeType) => {
    // Every stage is independently read from MySQL, the API and a browser reload.
    const api = await get()
    const db = inspect()
    expect(api.status).toBe(status)
    expect(db.issue.status).toBe(status)
    expect(db.issue.row_version).toBe(api.version)
    expect(db.issue.title).toBe(api.title)
    expect(db.issue.reporter_id).toBe(data.reporter_id)
    for (const field of [
      'reference',
      'description',
      'category',
      'quality_dimension',
      'non_quality_issue_type',
      'related_issue_id',
      'observed_outcome',
      'expected_state',
      'business_impact',
      'severity',
      'priority',
      'suggested_assignee_id',
      'origin',
      'root_cause',
      'acceptance_criteria',
      'resolution_summary',
      'remediation_approach',
      'responsible_team_name',
      'has_dependencies',
      'dependency_description',
      'planning_notes',
      'verification_result',
      'verification_method',
      'verification_notes',
      'verification_comments',
      'closure_outcome',
    ])
      expect(api[field], `Saved ${field} at ${status}`).toEqual(db.issue[field])
    for (const field of ['created_at', 'updated_at', 'target_at', 'verified_at', 'closed_at'])
      expect(api[field] === null ? null : Date.parse(api[field]), `${field} at ${status}`).toBe(
        db.issue[field] === null ? null : Date.parse(db.issue[field]),
      )
    expect(api.reporter.id).toBe(db.issue.reporter_id)
    expect(api.owner?.id ?? null).toBe(db.issue.owner_id)
    const actions = await get('/actions')
    expect(actions).toHaveLength(db.actions.length)
    for (const action of actions) {
      const persisted = db.actions.find((row) => row.id === action.id)
      for (const field of [
        'issue_id',
        'title',
        'description',
        'assigned_to_id',
        'assigned_team_name',
        'application_domain_id',
        'status',
        'completion_summary',
        'cancellation_reason',
      ])
        expect(action[field], `Action ${action.id} ${field} at ${status}`).toEqual(persisted[field])
      for (const field of ['target_at', 'completed_at'])
        expect(action[field] === null ? null : Date.parse(action[field])).toBe(
          persisted[field] === null ? null : Date.parse(persisted[field]),
        )
    }
    if (['PLANNED', 'IN_PROGRESS', 'VERIFICATION', 'CLOSED'].includes(status)) {
      // Execution and review must retain the agreed ownership, schedule and action identities.
      expect(api.owner.id).toBe(data.owner_id)
      const identity = {
        owner: db.issue.owner_id,
        domain: db.issue.data_domain_id,
        target: db.issue.target_at,
        actions: db.actions.map((row) => ({
          id: row.id,
          title: row.title,
          owner: row.assigned_to_id,
          team: row.assigned_team_name,
          target: row.target_at,
        })),
      }
      if (agreedPlan) expect(identity).toEqual(agreedPlan)
      else agreedPlan = identity
    }
    expect(api.data_domain.id).toBe(data.domain_id)
    expect(db.issue.data_domain_id).toBe(data.domain_id)
    expect(db.subjects).toEqual(
      expect.arrayContaining([
        expect.objectContaining({ data_product_id: data.product_id, role: 'PRIMARY' }),
      ]),
    )
    if (status !== 'NEW') {
      expect(api.subjects).toEqual(
        expect.arrayContaining([
          expect.objectContaining({
            subject_type: 'data_domain',
            subject_id: data.domain_id,
            role: 'AFFECTED',
          }),
          expect.objectContaining({
            subject_type: 'data_product',
            subject_id: data.product_id,
            role: 'AFFECTED',
          }),
        ]),
      )
      expect(db.subjects).toEqual(
        expect.arrayContaining([
          expect.objectContaining({ data_domain_id: data.domain_id, role: 'AFFECTED' }),
          expect.objectContaining({ data_product_id: data.product_id, role: 'AFFECTED' }),
        ]),
      )
    }
    for (const [field, value] of Object.entries(expected)) {
      expect(api[field], `API ${field} at ${status}`).toEqual(value)
      expect(db.issue[field], `MySQL ${field} at ${status}`).toEqual(value)
    }
    if (previous) {
      expect(db.revisions.slice(0, previous.revisions.length)).toEqual(previous.revisions)
      expect(db.events.slice(0, previous.events.length)).toEqual(previous.events)
      expect(db.issue.created_at).toBe(previous.issue.created_at)
    }
    expect(db.revisions.at(-1).snapshot.status).toBe(status)
    expect(db.issue.current_revision_id).toBe(db.revisions.at(-1).id)
    if (changeType) {
      expect(db.revisions).toHaveLength(previous.revisions.length + 1)
      expect(db.events).toHaveLength(previous.events.length + 1)
      expect(db.revisions.at(-1).change_type).toBe(changeType)
    }
    const revisions = await get('/revisions')
    expect(revisions).toHaveLength(db.revisions.length)
    await page.reload()
    await expect(page.locator('.issue-next-step .issue-status')).toHaveText(
      status === 'IN_PROGRESS' ? 'In progress' : status[0] + status.slice(1).toLowerCase(),
    )
    await expect(page.getByRole('button', { name: action, exact: true })).toBeVisible()
    expect(await get()).toEqual(api)
    expect(inspect()).toEqual(db)
    await screenshot(`${records.length}-${status.toLowerCase()}`)
    records.push({
      status,
      version: api.version,
      revision: db.revisions.at(-1).revision_number,
      api,
      database: db,
    })
    previous = db
    return api
  }
  const reject = async (command, payload, multipart = false, status = 409) => {
    const before = inspect()
    const response = await page.request.post(`/api/data-issues/${issueId}/${command}`, {
      headers,
      ...(multipart ? { multipart: { data: JSON.stringify(payload) } } : { data: payload }),
    })
    expect(response.status(), await response.text()).toBe(status)
    expect(inspect()).toEqual(before)
  }
  const review = {
    verification_result: 'PASSED',
    verification_method: 'DATA_QUALITY_CHECK',
    verification_notes:
      'Contract identifiers reconcile to source and daily portfolio totals now match.',
    verification_comments: 'Data stewardship reviewed the corrected reporting extract.',
  }
  const triage = {
    description:
      'Daily reporting records reuse contract identifiers and overstate portfolio totals.',
    observed_outcome: 'Repeated contract identifiers inflate the daily reporting totals.',
    expected_state: 'Every daily reporting record has a unique, valid contract identifier.',
    business_impact: 'Portfolio reporting requires manual reconciliation before business sign-off.',
    category: 'QUALITY',
    quality_dimension: 'UNIQUENESS',
    severity: 'high',
    suggested_assignee_id: data.owner_id,
  }
  const plan = {
    remediation_approach:
      'Correct source identifier mapping, rebuild the daily extract and reconcile portfolio totals.',
    responsible_team_name: 'Data Engineering',
    priority: 'high',
    has_dependencies: true,
    dependency_description:
      'Source mapping approval is required before rebuilding the daily reporting extract.',
    planning_notes:
      'Reporting data stewardship will validate identifiers and portfolio totals after the rebuild.',
  }
  const actionTitles = [
    'Correct contract identifier mapping',
    'Reconcile daily portfolio reporting totals',
  ]
  const files = [
    {
      name: 'duplicate-identifiers.csv',
      mimeType: 'text/csv',
      buffer: Buffer.from('contract,observed_count,expected_count\nC-42,2,1\n'),
    },
    {
      name: 'failed-review.csv',
      mimeType: 'text/csv',
      buffer: Buffer.from('contract,observed_count,expected_count\nC-99,2,1\n'),
    },
    {
      name: 'passed-review.csv',
      mimeType: 'text/csv',
      buffer: Buffer.from('contract,observed_count,expected_count\nC-42,1,1\nC-99,1,1\n'),
    },
  ]
  try {
    const login = async (username) => {
      const response = await page.request.post('/api/auth/login', {
        data: { username, password: data.password },
        headers,
      })
      expect(response.status(), await response.text()).toBe(200)
    }
    await login(data.username)
    await page.goto(`/#products/${data.product_id}`)
    await page.getByRole('button', { name: 'Actions', exact: true }).click()
    await page.getByTestId('report-product-issue').click()
    const title = `${data.marker} Duplicate contract identifiers in daily portfolio reporting`
    await page.getByRole('textbox', { name: 'What is wrong?' }).fill(title)
    await page.getByRole('textbox', { name: 'Describe the issue' }).fill(triage.description)
    const createdResponse = page.waitForResponse(
      (response) =>
        response.url().endsWith('/api/data-issues') && response.request().method() === 'POST',
    )
    await page.getByTestId('submit-product-issue').click()
    const created = await createdResponse
    expect(created.status()).toBe(201)
    const baseline = await created.json()
    issueId = baseline.id
    expect(baseline.reporter.id).toBe(data.reporter_id)
    expect(baseline.primary_subject).toMatchObject({
      subject_id: data.product_id,
      subject_type: 'data_product',
    })
    await login(data.owner_username)
    await page.goto(`/#data-issues/${issueId}`)
    let current = await checkpoint('NEW', 'Start triage')
    expect(current.title).toBe(title)
    expect(current.description).toBe(triage.description)
    await reject('start', {
      expected_version: current.version,
      reason: 'Must not skip triage and planning.',
    })
    await reject('complete-verification', { ...review, expected_version: current.version }, true)

    await page.getByRole('button', { name: 'Start triage', exact: true }).click()
    let dialog = page.getByRole('dialog', { name: 'Start triage', exact: true })
    await select(page, 'triage-type', 'Data uniqueness')
    for (const [id, value] of [
      ['description', triage.description],
      ['observed', triage.observed_outcome],
      ['expected', triage.expected_state],
      ['impact', triage.business_impact],
    ])
      await dialog.locator(`#triage-${id}`).fill(value)
    await select(page, 'triage-severity', 'High')
    await page.locator('#triage-person').click()
    await page.getByRole('searchbox').fill('Reporting')
    await page.getByRole('option', { name: 'Reporting Product Owner', exact: true }).click()
    await dialog.locator('input[type="file"]').setInputFiles(files[0])
    await dialogScreenshots('triage-dialog')
    const triaged = await savedResponse(
      page,
      `/data-issues/${issueId}/complete-triage`,
      () => dialog.getByRole('button', { name: 'Complete', exact: true }).click(),
      true,
    )
    expect(triaged.payload).toMatchObject({
      expected_version: current.version,
      ...triage,
      affected_data_domain_id: data.domain_id,
      affected_subject: { subject_type: 'data_product', subject_id: data.product_id },
    })
    expect(triaged.issue).toMatchObject({ status: 'TRIAGE', ...triage })
    current = await checkpoint('TRIAGE', 'Start planning', triage, 'TRIAGE_COMPLETED')
    expect(triaged.issue).toEqual(current)
    await reject('complete-triage', triaged.payload, true)

    await page.getByRole('button', { name: 'Start planning', exact: true }).click()
    dialog = page.getByRole('dialog', { name: 'Plan remediation', exact: true })
    await dialog.locator('#planning-approach').fill(plan.remediation_approach)
    await select(page, 'planning-owner', 'Reporting Product Owner')
    await select(page, 'planning-team', plan.responsible_team_name)
    await select(page, 'planning-priority', 'High')
    const target = dateAfter(21)
    await chooseDate(page, 'planning-target', target)
    for (let index = 0; index < 2; index++) {
      await dialog.locator(`#planning-action-${index + 1}`).fill(actionTitles[index])
      await select(
        page,
        `planning-action-owner-${index + 1}`,
        index ? 'Reporting Product Owner' : 'Data Engineering',
      )
      await chooseDate(page, `planning-action-target-${index + 1}`, dateAfter(index ? 14 : 7))
    }
    await dialog.getByRole('radio', { name: 'Yes', exact: true }).check()
    await dialog.locator('#planning-blockers').fill(plan.dependency_description)
    await dialog.locator('#planning-notes').fill(plan.planning_notes)
    await dialogScreenshots('planning-dialog')
    const planned = await savedResponse(page, `/data-issues/${issueId}/complete-planning`, () =>
      dialog.getByRole('button', { name: 'Save for Planned', exact: true }).click(),
    )
    expect(planned.payload).toMatchObject({
      ...plan,
      expected_version: current.version,
      owner_id: data.owner_id,
      data_domain_id: data.domain_id,
    })
    expect(planned.payload.target_at.slice(0, 10)).toBe(target)
    expect(planned.payload.actions).toEqual([
      expect.objectContaining({
        title: actionTitles[0],
        assigned_to_id: null,
        assigned_team_name: 'Data Engineering',
        target_at: expect.any(String),
      }),
      expect.objectContaining({
        title: actionTitles[1],
        assigned_to_id: data.owner_id,
        assigned_team_name: null,
        target_at: expect.any(String),
      }),
    ])
    expect(planned.payload.actions.map((row) => row.target_at.slice(0, 10))).toEqual([
      dateAfter(7),
      dateAfter(14),
    ])
    expect(planned.issue).toMatchObject({
      status: 'PLANNED',
      ...triage,
      ...plan,
      owner: { id: data.owner_id },
    })
    current = await checkpoint(
      'PLANNED',
      'Start in progress',
      { ...triage, ...plan },
      'PLANNING_COMPLETED',
    )
    expect(planned.issue).toEqual(current)
    expect(current.owner.id).toBe(data.owner_id)
    const plannedActions = await get('/actions')
    expect(plannedActions).toHaveLength(2)
    expect(plannedActions[0]).toMatchObject({
      title: actionTitles[0],
      assigned_team_name: 'Data Engineering',
      status: 'TODO',
    })
    expect(plannedActions[1]).toMatchObject({
      title: actionTitles[1],
      assigned_to_id: data.owner_id,
      status: 'TODO',
    })
    expect(previous.actions.map((action) => action.target_at.slice(0, 10))).toEqual([
      dateAfter(7),
      dateAfter(14),
    ])
    for (const value of [
      plan.remediation_approach,
      plan.dependency_description,
      plan.planning_notes,
    ])
      await expect(page.getByText(value, { exact: true })).toBeVisible()
    // Same-stage refinements retain both immutable versions and the Planned lifecycle position.
    const originalApproach = plan.remediation_approach
    await page
      .locator('[aria-labelledby="issue-planning-title"]')
      .getByRole('button', { name: 'Edit', exact: true })
      .click()
    dialog = page.getByRole('dialog', { name: 'Plan remediation', exact: true })
    plan.remediation_approach = `${originalApproach} Validate the revised source mapping before rollout.`
    await dialog.locator('#planning-approach').fill(plan.remediation_approach)
    await dialogScreenshots('planned-refinement-dialog')
    await savedResponse(page, `/data-issues/${issueId}/complete-planning`, () =>
      dialog.getByRole('button', { name: 'Save plan', exact: true }).click(),
    )
    current = await checkpoint(
      'PLANNED',
      'Start in progress',
      { ...triage, ...plan },
      'PLANNING_EDITED',
    )
    expect(previous.revisions.slice(-2).map((row) => row.status)).toEqual(['PLANNED', 'PLANNED'])
    expect(previous.revisions.at(-2).snapshot.remediation_approach).toBe(originalApproach)
    const finalPlanRevision = previous.revisions.at(-1)
    const comparison = await get(`/revisions/${finalPlanRevision.id}`)
    expect(comparison.previous_version.id).toBe(previous.revisions.at(-2).id)
    expect(comparison.changes.find((row) => row.field === 'remediation_approach')).toMatchObject({
      before: originalApproach,
      after: plan.remediation_approach,
    })
    await page
      .locator('[aria-labelledby="issue-planning-title"]')
      .getByRole('button', { name: 'Edit', exact: true })
      .click()
    dialog = page.getByRole('dialog', { name: 'Plan remediation', exact: true })
    await savedResponse(page, `/data-issues/${issueId}/complete-planning`, () =>
      dialog.getByRole('button', { name: 'Save plan', exact: true }).click(),
    )
    expect(inspect()).toEqual(previous)
    await expect(page.getByText('Planning is unchanged.', { exact: true })).toBeVisible()

    // Coordinate a second editor through the API while the browser keeps its reviewed token.
    await page
      .locator('[aria-labelledby="issue-planning-title"]')
      .getByRole('button', { name: 'Edit', exact: true })
      .click()
    dialog = page.getByRole('dialog', { name: 'Plan remediation', exact: true })
    const winner = await page.request.patch(`/api/data-issues/${issueId}`, {
      headers,
      data: {
        expected_version: current.version,
        business_impact: 'Updated by a concurrent reviewer.',
      },
    })
    expect(winner.status(), await winner.text()).toBe(200)
    await dialog
      .locator('#planning-approach')
      .fill('Stale plan must not replace the reviewed approach.')
    const conflictResponse = page.waitForResponse(
      (response) =>
        response.url().endsWith(`/data-issues/${issueId}/complete-planning`) &&
        response.request().method() === 'POST',
    )
    await dialog.getByRole('button', { name: 'Save plan', exact: true }).click()
    expect((await conflictResponse).status()).toBe(409)
    await expect(dialog.getByRole('alert')).toContainText('Discard changes and reload')
    await expect(dialog.getByRole('button', { name: 'Save plan', exact: true })).toBeDisabled()
    await dialog.getByRole('button', { name: 'Discard changes', exact: true }).click()
    triage.business_impact = 'Updated by a concurrent reviewer.'
    current = await checkpoint('PLANNED', 'Start in progress', { ...triage, ...plan }, 'EDITED')
    expect(current.remediation_approach).toBe(plan.remediation_approach)
    await reject('complete-verification', { ...review, expected_version: current.version }, true)

    await page.getByRole('button', { name: 'Start in progress', exact: true }).click()
    dialog = page.getByRole('dialog', { name: 'Start remediation', exact: true })
    await expect(dialog.getByRole('textbox')).toHaveCount(0)
    await expect(dialog.locator('input, textarea, select')).toHaveCount(0)
    await expect(dialog.locator('dt')).toHaveText([
      'Responsible owner',
      'Target resolution date',
      'Priority',
      'Remediation actions',
    ])
    await expect(dialog.locator('dd').first()).toHaveText('Reporting Product Owner')
    await expect(dialog.locator('dd').nth(2)).toHaveText('High')
    await expect(dialog).toContainText('2 actions')
    await dialogScreenshots('start-remediation-dialog')
    const started = await savedResponse(page, `/data-issues/${issueId}/start`, () =>
      dialog.getByRole('button', { name: 'Start remediation', exact: true }).click(),
    )
    expect(started.payload.expected_version).toBe(current.version)
    expect(started.issue).toMatchObject({ status: 'IN_PROGRESS', ...triage, ...plan })
    current = await checkpoint('IN_PROGRESS', 'Verification', { ...triage, ...plan }, 'IN_PROGRESS')
    expect(started.issue).toEqual(current)
    await page
      .locator('.issue-lifecycle')
      .getByRole('button', { name: 'Planned', exact: true })
      .click()
    const historicalPlan = page.getByRole('dialog', { name: 'Planning details', exact: true })
    await expect(historicalPlan.getByText(plan.remediation_approach, { exact: true })).toBeVisible()
    const finalStage = await get('/lifecycle/PLANNED')
    expect(finalStage.history.current_version.revision_number).toBe(
      finalPlanRevision.revision_number + 1,
    )
    await historicalPlan.getByRole('button', { name: 'Close', exact: true }).click()
    expect(await get('/actions')).toEqual(plannedActions)
    await reject(
      'submit-for-verification',
      {
        expected_version: current.version,
        reason: 'Unfinished remediation must block submission.',
      },
      false,
      422,
    )
    await expect(page.getByText('Open actions remain', { exact: true })).toBeVisible()
    const analysis = page
      .locator('.issue-panel')
      .filter({ has: page.getByRole('heading', { name: 'Analysis and acceptance', exact: true }) })
    await analysis.getByRole('button', { name: 'Edit', exact: true }).click()
    dialog = page.getByRole('dialog', { name: 'Edit analysis', exact: true })
    await dialog
      .getByRole('textbox', { name: 'Root cause', exact: true })
      .fill('The daily extract reused the source mapping for migrated contracts.')
    await dialog
      .getByRole('textbox', { name: 'Acceptance criteria', exact: true })
      .fill(triage.expected_state)
    const resolution =
      'Corrected mapping and rebuilt the daily extract; identifiers are unique and portfolio totals reconcile.'
    await dialog.getByRole('textbox', { name: 'Resolution summary', exact: true }).fill(resolution)
    await savedResponse(page, `/data-issues/${issueId}`, () =>
      dialog.getByRole('button', { name: 'Save', exact: true }).click(),
    )
    current = await checkpoint('IN_PROGRESS', 'Verification', {
      ...triage,
      ...plan,
      resolution_summary: resolution,
    })
    await reject(
      'submit-for-verification',
      {
        expected_version: current.version,
        reason: 'A resolution narrative cannot bypass unfinished actions.',
      },
      false,
      422,
    )
    await expect(page.getByRole('button', { name: 'Verification', exact: true })).toBeDisabled()
    for (const action of plannedActions) {
      const beforeAction = await get()
      await page.getByRole('button', { name: `Edit ${action.title}`, exact: true }).click()
      dialog = page.getByRole('dialog', { name: 'Edit action', exact: true })
      await expect(dialog).toHaveAccessibleName('Edit action')
      expect(await dialog.locator('form').innerText()).not.toContain('>')
      await dialog.getByRole('combobox', { name: 'Status', exact: true }).selectOption('DONE')
      const summary = `${action.title} completed; identifiers and daily portfolio totals reconcile to source.`
      await dialog.getByRole('textbox', { name: 'Completion summary' }).fill(summary)
      const completed = await savedResponse(
        page,
        `/data-issues/${issueId}/actions/${action.id}`,
        () => dialog.getByRole('button', { name: 'Save', exact: true }).click(),
      )
      expect(completed.payload).toMatchObject({
        expected_version: beforeAction.version,
        action_expected_version: action.version,
        status: 'DONE',
        completion_summary: summary,
      })
      expect(Date.parse(completed.payload.target_at)).toBe(Date.parse(action.target_at))
      expect(completed.issue.status).toBe('DONE')
      const db = inspect()
      expect(db.actions.find((row) => row.id === action.id)).toMatchObject({
        status: 'DONE',
        completion_summary: summary,
        completed_at: expect.any(String),
      })
      expect(Date.parse(db.actions.find((row) => row.id === action.id).target_at)).toBe(
        Date.parse(action.target_at),
      )
      await expect(page.getByText(`Completed: ${summary}`, { exact: true })).toBeVisible()
    }
    current = await checkpoint('IN_PROGRESS', 'Verification', {
      ...triage,
      ...plan,
      resolution_summary: resolution,
    })
    const doneActions = await get('/actions')
    const submit = async () => {
      const submitted = await savedResponse(
        page,
        `/data-issues/${issueId}/submit-for-verification`,
        () => page.getByRole('button', { name: 'Verification', exact: true }).click(),
      )
      expect(submitted.payload.expected_version).toBe(current.version)
      await expect(
        page.getByRole('dialog', { name: 'Verify resolution', exact: true }),
      ).toBeVisible()
      await dialogScreenshots('verification-entered-dialog')
      current = await checkpoint(
        'VERIFICATION',
        'Verification',
        { ...triage, ...plan, resolution_summary: resolution },
        'SUBMITTED_FOR_VERIFICATION',
      )
      expect(submitted.issue).toEqual(current)
      expect(await get('/actions')).toEqual(doneActions)
    }
    await submit()
    await page.getByRole('button', { name: 'Verification', exact: true }).click()
    dialog = page.getByRole('dialog', { name: 'Verify resolution', exact: true })
    await dialog.getByRole('button', { name: 'Cancel', exact: true }).click()
    expect(inspect()).toEqual(previous)
    await page.getByRole('button', { name: 'Verification', exact: true }).click()
    await page.locator('#verification-method').click()
    await expect(page.getByRole('option')).toHaveText([
      'Data quality check',
      'Data comparison',
      'Manual validation',
      'Business validation',
      'Technical validation',
      'Other',
    ])
    await page.getByRole('option', { name: 'Data quality check', exact: true }).click()
    await select(page, 'verification-result', 'Failed')
    await select(page, 'verification-method', 'Data comparison')
    const failed = {
      verification_result: 'FAILED',
      verification_method: 'DATA_COMPARISON',
      verification_notes:
        'A migrated contract still reuses identifier C-99; reconcile the backfilled source mapping.',
      verification_comments:
        'Do not approve daily portfolio reporting until the migrated records reconcile.',
    }
    await dialog.locator('#verification-notes').fill(failed.verification_notes)
    await dialog.locator('#verification-comments').fill(failed.verification_comments)
    await dialog.locator('input[type="file"]').setInputFiles(files[1])
    const rejected = await savedResponse(
      page,
      `/data-issues/${issueId}/complete-verification`,
      () => dialog.getByRole('button', { name: 'Return to remediation', exact: true }).click(),
      true,
    )
    expect(rejected.payload).toMatchObject({ ...failed, expected_version: current.version })
    expect(rejected.issue).toMatchObject({ status: 'IN_PROGRESS', ...failed })
    current = await checkpoint(
      'IN_PROGRESS',
      'Verification',
      { ...triage, ...plan, ...failed },
      'VERIFICATION_REJECTED',
    )
    expect(rejected.issue).toEqual(current)
    expect(previous.issue.verified_at).toBeNull()
    expect(previous.issue.closed_at).toBeNull()
    expect(previous.issue.closed_by).toBeNull()
    expect(previous.issue.resolution_summary).toBeNull()
    expect(rejected.payload).not.toHaveProperty('resolution_summary')
    expect(await get('/actions')).toEqual(doneActions)
    const failedRevision = previous.revisions.at(-1)
    const verificationSummary = page.locator('[aria-labelledby="issue-verification-title"]')
    await expect(
      verificationSummary.getByText(failed.verification_notes, { exact: true }),
    ).toBeVisible()
    // Record the additional remediation explicitly rather than silently accepting the failed extract.
    await analysis.getByRole('button', { name: 'Edit', exact: true }).click()
    dialog = page.getByRole('dialog', { name: 'Edit analysis', exact: true })
    const finalResolution = `${resolution} Migrated source contracts were backfilled and C-99 was independently rechecked.`
    await dialog
      .getByRole('textbox', { name: 'Resolution summary', exact: true })
      .fill(finalResolution)
    await savedResponse(page, `/data-issues/${issueId}`, () =>
      dialog.getByRole('button', { name: 'Save', exact: true }).click(),
    )
    current = await checkpoint('IN_PROGRESS', 'Verification', {
      ...triage,
      ...plan,
      ...failed,
      resolution_summary: finalResolution,
    })
    // The second submission retains the latest resolution narrative.
    const resubmitted = await savedResponse(
      page,
      `/data-issues/${issueId}/submit-for-verification`,
      () => page.getByRole('button', { name: 'Verification', exact: true }).click(),
    )
    expect(resubmitted.payload.expected_version).toBe(current.version)
    await expect(page.getByRole('dialog', { name: 'Verify resolution', exact: true })).toBeVisible()
    current = await checkpoint(
      'VERIFICATION',
      'Verification',
      { ...triage, ...plan, ...failed, resolution_summary: finalResolution },
      'SUBMITTED_FOR_VERIFICATION',
    )
    expect(resubmitted.issue).toEqual(current)
    await page.getByRole('button', { name: 'Verification', exact: true }).click()
    dialog = page.getByRole('dialog', { name: 'Verify resolution', exact: true })
    await expect(dialog.locator('#verification-notes')).toHaveValue('')
    await expect(dialog.locator('#resolution-summary')).toHaveValue('')
    await dialog.getByRole('button', { name: 'Verify and resolve', exact: true }).click()
    await expect(dialog.locator('#resolution-summary')).toBeFocused()
    await dialog.locator('#resolution-summary').fill(`  ${finalResolution}  `)
    await dialog.locator('#verification-notes').fill(review.verification_notes)
    await dialog.locator('#verification-comments').fill(review.verification_comments)
    await dialog.locator('input[type="file"]').setInputFiles(files[2])
    await dialogScreenshots('passed-verification-dialog')
    const closed = await savedResponse(
      page,
      `/data-issues/${issueId}/complete-verification`,
      () => dialog.getByRole('button', { name: 'Verify and resolve', exact: true }).click(),
      true,
    )
    expect(closed.payload).toMatchObject({ ...review, expected_version: current.version })
    expect(closed.payload.resolution_summary).toBe(finalResolution)
    for (const field of ['resolved_at', 'resolved_by', 'resolved_by_id', 'closed_at', 'closed_by'])
      expect(closed.payload).not.toHaveProperty(field)
    expect(closed.issue.resolved_at).toBe(closed.issue.closed_at)
    expect(closed.issue.resolved_by.id).toBe(data.owner_id)
    expect(closed.issue).toMatchObject({
      status: 'CLOSED',
      closure_outcome: 'REMEDIATED',
      ...review,
    })
    current = await checkpoint(
      'CLOSED',
      'Closed',
      { ...triage, ...plan, ...review, resolution_summary: finalResolution },
      'VERIFIED_AND_CLOSED',
    )
    expect(closed.issue).toEqual(current)
    await reject('complete-verification', closed.payload, true)
    await expect(page.getByRole('button', { name: 'Closed', exact: true })).toBeDisabled()
    expect(previous.issue).toMatchObject({
      closure_outcome: 'REMEDIATED',
      verified_by: data.owner_id,
      closed_by: data.owner_id,
      verified_at: expect.any(String),
      closed_at: expect.any(String),
      resolution_summary: finalResolution,
    })
    const resolutionCard = page.locator('[aria-labelledby="issue-resolution-title"]')
    await expect(resolutionCard.getByText(finalResolution, { exact: true })).toBeVisible()
    await expect(
      resolutionCard.getByText(closed.issue.resolved_by.name, { exact: true }),
    ).toBeVisible()
    await expect(resolutionCard.getByText('Resolved at', { exact: true })).toBeVisible()
    // Historical Verification reads the completed closure revision, never the earlier handoff.
    await page
      .locator('.issue-lifecycle')
      .getByRole('button', { name: 'Verification', exact: true })
      .click()
    const historicalVerification = page.getByRole('dialog', {
      name: 'Verification details',
      exact: true,
    })
    await expect(historicalVerification.getByText(finalResolution, { exact: true })).toBeVisible()
    await expect(historicalVerification.getByText('Resolved by', { exact: true })).toBeVisible()
    await expect(historicalVerification.getByText('Resolved at', { exact: true })).toBeVisible()
    await expect(
      historicalVerification
        .locator('.lifecycle-field')
        .filter({ hasText: 'Resolved by' })
        .locator('dd'),
    ).toHaveText(closed.issue.resolved_by.name)
    await expect(
      historicalVerification
        .locator('.lifecycle-field')
        .filter({ hasText: 'Verification notes' })
        .locator('dd'),
    ).toHaveText(review.verification_notes)
    await dialogScreenshots('historical-verification-resolution')
    await historicalVerification.getByRole('button', { name: 'Close', exact: true }).click()
    expect(previous.revisions.find((row) => row.id === failedRevision.id)).toEqual(failedRevision)
    expect(await get('/actions')).toEqual(doneActions)
    for (const value of [
      plan.remediation_approach,
      plan.dependency_description,
      plan.planning_notes,
    ])
      await expect(
        page.locator('[aria-labelledby="issue-planning-title"]').getByText(value, { exact: true }),
      ).toBeVisible()
    for (const value of [review.verification_notes, review.verification_comments])
      await expect(verificationSummary.getByText(value, { exact: true })).toBeVisible()
    const evidence = await get('/evidence')
    expect(evidence).toHaveLength(3)
    for (const file of files) {
      const row = evidence.find((item) => item.attachment_filename === file.name)
      expect(row).toMatchObject({
        attachment_media_type: file.mimeType,
        attachment_size_bytes: file.buffer.length,
        submitted_by: data.owner_id,
      })
      expect(row).not.toHaveProperty('attachment_ref')
      const download = await page.request.get(`/api/data-issues/${issueId}/evidence/${row.id}/file`)
      expect(download.ok()).toBe(true)
      expect(await download.body()).toEqual(file.buffer)
      const dbRow = previous.evidence.find((item) => item.id === row.id)
      expect(previous.files.find((item) => item.key === dbRow.attachment_ref)).toMatchObject({
        mode: 0o600,
        size: file.buffer.length,
        sha256: createHash('sha256').update(file.buffer).digest('hex'),
      })
      await expect(
        page.getByRole('button', { name: `Download ${file.name}`, exact: true }),
      ).toBeVisible()
    }
    const anonymous = await playwright.request.newContext({ baseURL: testInfo.project.use.baseURL })
    try {
      const protectedFile = await anonymous.get(
        `/api/data-issues/${issueId}/evidence/${evidence[0].id}/file`,
      )
      expect(protectedFile.status()).toBe(401)
    } finally {
      await anonymous.dispose()
    }
    // Completed phase summaries must remain usable without horizontal overflow in both themes.
    for (const width of [1366, 390, 320]) {
      await page.setViewportSize({ width, height: width < 500 ? 844 : 900 })
      for (const theme of ['light', 'dark']) {
        await page.evaluate((value) => {
          document.documentElement.dataset.theme = value
        }, theme)
        await screenshot(`closed-${width}-${theme}`)
        const layout = await page.evaluate(() => ({
          viewport: innerWidth,
          width: document.documentElement.scrollWidth,
          outliers: [...document.querySelectorAll('main *')]
            .map((element) => ({
              tag: element.tagName,
              class: element.className,
              right: element.getBoundingClientRect().right,
            }))
            .filter((item) => item.right > innerWidth + 1)
            .sort((a, b) => b.right - a.right)
            .slice(0, 12),
        }))
        expect(layout.width, JSON.stringify(layout)).toBeLessThanOrEqual(width)
      }
    }
    await page.setViewportSize({ width: 1366, height: 900 })
    await page.evaluate(() => {
      document.documentElement.dataset.theme = 'light'
    })
    await page.getByRole('tab', { name: 'History', exact: true }).click()
    await expect(page.getByRole('heading', { name: 'History', exact: true })).toBeVisible()
    await screenshot('closed-history')
    // History is read-only and compares each selected event with its actual immediate predecessor.
    const stored = inspect()
    const historyEvents = (await get('/events')).items
    await expect(page.locator('.history-line-item')).toHaveCount(historyEvents.length)
    const historyWrites = []
    const captureWrite = (request) => {
      if (
        request.url().includes(`/data-issues/${issueId}`) &&
        !['GET', 'OPTIONS'].includes(request.method())
      )
        historyWrites.push(request.method())
    }
    page.on('request', captureWrite)
    let textComparison = false
    let collectionComparison = false
    for (const [index, event] of historyEvents.entries()) {
      const row = page.locator('.history-line-item').nth(index)
      const waiting = page.waitForResponse((response) =>
        response.url().endsWith(`/events/${event.id}`),
      )
      if (index < 2) {
        await row.focus()
        await row.press(index ? 'Space' : 'Enter')
      } else await row.click()
      const response = await waiting
      expect(response.status(), await response.text()).toBe(200)
      const comparison = await response.json()
      const revision = stored.revisions.find((item) => item.event_id === event.id)
      expect(comparison.current_version.id).toBe(revision.id)
      const predecessor = stored.revisions
        .filter((item) => item.revision_number < revision.revision_number)
        .sort((a, b) => b.revision_number - a.revision_number)[0]
      expect(comparison.previous_version?.id ?? null).toBe(predecessor?.id ?? null)
      const dialog = page.getByRole('dialog', { name: 'History details' })
      await expect(dialog.locator('.history-summary')).toBeVisible()
      await expect(dialog).toHaveAttribute('aria-modal', 'true')
      await expect(
        dialog.getByRole('heading', {
          name: `Field changes (${comparison.changes.length})`,
          exact: true,
        }),
      ).toBeVisible()
      await expect(dialog.locator('.history-change')).toHaveCount(comparison.changes.length)
      for (const [position, change] of comparison.changes.entries()) {
        if (change.kind === 'date') continue
        const card = dialog.locator('.history-change').nth(position)
        await expect(card.locator('.history-value--old')).toHaveText(change.before ?? 'Not set')
        await expect(card.locator('.history-value--new')).toHaveText(change.after ?? 'Not set')
      }
      await expect(dialog.locator('input, textarea, select')).toHaveCount(0)
      for (let tab = 0; tab < 3; tab++) {
        await page.keyboard.press('Tab')
        expect(await dialog.evaluate((element) => element.contains(document.activeElement))).toBe(
          true,
        )
      }
      if (event.event_type === 'PLANNING_COMPLETED') {
        await expect(dialog).toContainText('Remediation approach')
        await expect(dialog).toContainText('Version 3 · Planned')
        await expect(dialog).toContainText('Version 2 · Triage')
        await dialogScreenshots('history-planning')
      }
      if (
        !textComparison &&
        comparison.changes.some((change) => change.kind === 'text' && change.before && change.after)
      ) {
        await expect(dialog.locator('.history-value--inline del').first()).toBeAttached()
        await expect(dialog.locator('.history-value--inline ins').first()).toBeAttached()
        await expect(dialog.locator('.history-value--inline span').first()).toBeAttached()
        await dialogScreenshots('history-text-correction')
        textComparison = true
      }
      if (comparison.changes.some((change) => change.field.startsWith('actions.')))
        collectionComparison = true
      if (index % 3 === 0) await page.keyboard.press('Escape')
      else if (index % 3 === 1)
        await dialog.getByRole('button', { name: 'Close', exact: true }).click()
      else await dialog.getByRole('button', { name: 'Close History details' }).click()
      await expect(dialog).toHaveCount(0)
      await expect(row).toBeFocused()
    }
    expect(textComparison).toBe(true)
    expect(collectionComparison).toBe(true)
    const baselineRevision = stored.revisions.find((item) => item.revision_number === 1)
    const baselineResponse = page.waitForResponse((response) =>
      response.url().endsWith(`/revisions/${baselineRevision.id}`),
    )
    await page.getByRole('button', { name: /^Version 1 ·/ }).click()
    const baselineDetails = await (await baselineResponse).json()
    expect(baselineDetails.previous_version).toBeNull()
    expect(baselineDetails.changes.every((change) => change.before === null)).toBe(true)
    await expect(page.getByRole('dialog')).toContainText('This is the first recorded version')
    await dialogScreenshots('history-baseline')
    await page.getByRole('dialog').getByRole('button', { name: 'Close', exact: true }).click()
    page.off('request', captureWrite)
    expect(historyWrites).toEqual([])
    expect(errors).toEqual([])
  } finally {
    // Keep diagnostics, not login credentials; cleanup is always scoped to this unique test catalogue.
    const path = testInfo.outputPath('lifecycle-api-database.json')
    await writeFile(path, JSON.stringify({ issueId, marker: data.marker, records }, null, 2))
    await testInfo.attach('lifecycle-api-database', { path, contentType: 'application/json' })
    fixture('cleanup', data)
  }
})
