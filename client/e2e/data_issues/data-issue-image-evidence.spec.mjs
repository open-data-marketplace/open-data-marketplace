import { test, expect } from '../fixtures/browser.mjs'
import { uxCatalogue } from '../fixtures/ux-regression.mjs'

// Controlled issue projections exercise private evidence without modifying retained records.
const issue = {
  id: 7,
  reference: 'DI-VERIFICATION',
  title: 'Review recovery allocation',
  status: 'VERIFICATION',
  category: 'QUALITY',
  closure_outcome: null,
  severity: 'high',
  priority: 'high',
  owner: { id: 2, name: 'Amelie Laurent' },
  data_domain: { id: 11, name: 'Reinsurance' },
  primary_subject: null,
  target_at: '2026-11-24T12:00:00Z',
  created_at: '2026-10-29T08:00:00Z',
  updated_at: '2026-10-29T09:00:00Z',
  blocked: false,
  overdue: false,
  version: 8,
  allowed_actions: ['verify_and_close', 'reject_verification'],
  description: 'Recovery allocation needs review.',
  expected_state: 'Recovery records agree.',
  business_impact: 'Reinsurance analysis is delayed.',
  reporter: { id: 2, name: 'Amelie Laurent' },
  suggested_assignee_id: null,
  origin: 'MANUAL',
  root_cause: null,
  acceptance_criteria: 'All identifiers reconcile.',
  resolution_summary: 'Mappings repaired.',
  blocked_reason: null,
  verified_at: null,
  closed_at: null,
  duplicate_of_id: null,
  risk_acceptance_rationale: null,
  risk_review_at: null,
  subjects: [],
}

test('image evidence: thumbnails, viewer, local selections and unavailable files', async ({
  page,
  context,
}, testInfo) => {
  await uxCatalogue(page)
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  const sample = await context.newPage()
  await sample.setViewportSize({ width: 800, height: 360 })
  await sample.setContent(
    `<body style="font:24px Arial;padding:24px;background:white;color:#142c45"><h2>Recovery allocation</h2><table style="border-collapse:collapse;width:100%;text-align:left" border="1" cellpadding="12"><tr><th>Record</th><th>Expected</th><th>Actual</th><th>Result</th></tr><tr><td>RK-1001</td><td>500</td><td>500</td><td>Match</td></tr><tr style="background:#ffe0e0"><td>RK-1002</td><td>1,200</td><td>1,020</td><td>Mismatch</td></tr></table></body>`,
  )
  const png = await sample.screenshot()
  await sample.close()
  let mode = 'ready'
  let release
  const file = {
    id: 1,
    issue_id: 7,
    evidence_type: 'INVESTIGATION',
    explanation: 'Recovery allocation discrepancy.',
    submitted_by: 2,
    created_at: '2026-11-07T10:00:00Z',
    attachment_filename: 'recovery-allocation-proof.png',
    attachment_size_bytes: png.length,
    attachment_media_type: 'image/png',
  }
  await page.route('**/api/data-issues/7**', async (route) => {
    const path = new URL(route.request().url()).pathname
    expect(route.request().method()).toBe('GET')
    if (path.endsWith('/file')) {
      if (mode === 'pending')
        await new Promise((resolve) => {
          release = resolve
        })
      return mode === 'error'
        ? route.fulfill({ status: 404, json: { detail: 'Unavailable' } })
        : route.fulfill({ contentType: 'image/png', body: png })
    }
    if (path.endsWith('/evidence')) return route.fulfill({ json: [file] })
    if (path.endsWith('/events')) return route.fulfill({ json: { items: [], next_cursor: null } })
    if (['/actions', '/external-links', '/revisions'].some((suffix) => path.endsWith(suffix)))
      return route.fulfill({ json: [] })
    return route.fulfill({ json: issue })
  })
  await page.route('**/api/users/identities?**', (route) => route.fulfill({ json: [] }))
  await page.goto('/#data-issues/7')
  const thumbnail = page.getByRole('button', {
    name: 'View image recovery-allocation-proof.png',
    exact: true,
  })
  await expect(thumbnail).toBeEnabled()
  for (const width of [1440, 1920, 768, 390]) {
    await page.setViewportSize({ width, height: width === 1920 ? 1080 : 900 })
    for (const theme of ['light', 'dark']) {
      await page.evaluate((theme) => (document.documentElement.dataset.theme = theme), theme)
      await thumbnail.hover()
      await thumbnail.focus()
      await page
        .getByRole('region', { name: 'Evidence', exact: true })
        .screenshot({ path: testInfo.outputPath(`evidence-${width}-${theme}.png`) })
      await thumbnail.press('Enter')
      const viewer = page.getByRole('dialog', { name: file.attachment_filename, exact: true })
      await expect(viewer).toBeVisible()
      await expect(viewer.locator('img')).toBeVisible()
      await viewer.getByRole('button', { name: 'Zoom in', exact: true }).click()
      await expect(viewer.locator('img')).toHaveClass('is-zoomed')
      await viewer.getByRole('button', { name: 'Fit to screen', exact: true }).click()
      await expect(viewer.locator('img')).not.toHaveClass('is-zoomed')
      const box = await viewer.boundingBox()
      expect(box.x).toBeGreaterThanOrEqual(0)
      expect(box.x + box.width).toBeLessThanOrEqual(width)
      await viewer.screenshot({ path: testInfo.outputPath(`viewer-${width}-${theme}.png`) })
      if (width === 1440 && theme === 'light') {
        const downloaded = page.waitForEvent('download')
        await viewer.getByRole('link', { name: 'Download', exact: true }).click()
        expect((await downloaded).suggestedFilename()).toBe(file.attachment_filename)
      }
      await page.keyboard.press('Escape')
      await expect(viewer).toHaveCount(0)
      await expect(thumbnail).toBeFocused()
    }
  }
  await page.setViewportSize({ width: 1440, height: 1100 })
  await page.getByRole('button', { name: 'Verification', exact: true }).click()
  const verification = page.getByRole('dialog', { name: 'Verify resolution', exact: true })
  await verification
    .locator('input[type=file]')
    .setInputFiles({ name: 'local-proof.png', mimeType: 'image/png', buffer: png })
  await verification
    .getByRole('button', { name: 'View image local-proof.png', exact: true })
    .click()
  await expect(page.getByRole('dialog', { name: 'local-proof.png', exact: true })).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(verification).toBeVisible()
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: 1100 })
    await verification.screenshot({
      path: testInfo.outputPath(`verification-selected-image-${width}.png`),
    })
  }
  await verification.getByRole('button', { name: 'Remove local-proof.png', exact: true }).click()
  await expect(
    verification.getByRole('button', { name: 'View image local-proof.png', exact: true }),
  ).toHaveCount(0)
  await verification.getByRole('button', { name: 'Cancel', exact: true }).click()
  mode = 'pending'
  await page.reload()
  await expect(page.getByText('Loading image…')).toBeVisible()
  await expect(thumbnail).toBeDisabled()
  await expect.poll(() => Boolean(release)).toBe(true)
  mode = 'error'
  release()
  await expect(page.getByText('Image preview unavailable')).toBeVisible()
  await expect(
    page.getByRole('button', { name: 'Download recovery-allocation-proof.png' }),
  ).toBeVisible()
  // Intake uses the same image treatment and preserves its draft when the viewer closes.
  mode = 'ready'
  issue.status = 'NEW'
  issue.allowed_actions = ['start_triage']
  await page.reload()
  await page.getByRole('button', { name: 'Start triage', exact: true }).click()
  const triage = page.getByRole('dialog', { name: 'Start triage', exact: true })
  await triage
    .locator('input[type=file]')
    .setInputFiles({ name: 'triage-proof.png', mimeType: 'image/png', buffer: png })
  await triage.getByRole('button', { name: 'View image triage-proof.png', exact: true }).click()
  await expect(page.getByRole('dialog', { name: 'triage-proof.png', exact: true })).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(triage).toBeVisible()
  for (const width of [390, 1440]) {
    await page.setViewportSize({ width, height: 1100 })
    await triage.screenshot({ path: testInfo.outputPath(`triage-selected-image-${width}.png`) })
  }
  await triage.getByRole('button', { name: 'Remove triage-proof.png', exact: true }).click()
  await expect(
    triage.getByRole('button', { name: 'View image triage-proof.png', exact: true }),
  ).toHaveCount(0)
  expect(errors).toEqual([])
})
