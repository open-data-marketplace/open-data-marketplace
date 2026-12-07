import { test, expect } from '../fixtures/browser.mjs'
import { uxCatalogue } from '../fixtures/ux-regression.mjs'

async function expectThinFocus(page, control) {
  // Keyboard focus stays distinct without adding thickness or changing field dimensions.
  await page.keyboard.press('Tab')
  await control.focus()
  await expect(control).toBeFocused()
  await expect(control).toHaveCSS('outline-style', 'solid')
  await expect(control).toHaveCSS('outline-width', '1px')
  await expect(control).toHaveCSS('border-top-width', '1px')
  await expect(control).toHaveCSS('box-shadow', 'none')
}

for (const width of [1366, 390]) {
  for (const theme of ['light', 'dark']) {
    test(`issue controls have subtle focus at ${width}px in ${theme}`, async ({
      page,
    }, testInfo) => {
      // Read-only recordings cover all new forms without advancing a development issue.
      await uxCatalogue(page)
      await page.setViewportSize({ width, height: 900 })
      const errors = []
      const writes = []
      page.on('pageerror', (error) => errors.push(error.message))
      const issue = {
        id: 7,
        reference: 'DI-FOCUS',
        title: 'Review policy identifiers',
        status: 'NEW',
        category: 'QUALITY',
        severity: 'high',
        priority: 'high',
        owner: { id: 2, name: 'Amelie Laurent' },
        reporter: null,
        data_domain: { id: 11, name: 'Insurance reporting' },
        primary_subject: null,
        target_at: '2026-11-24T12:00:00Z',
        created_at: '2026-10-29T08:00:00Z',
        updated_at: '2026-10-29T09:00:00Z',
        blocked: false,
        overdue: false,
        version: 8,
        allowed_actions: ['start_triage', 'edit', 'manage_actions'],
        description: 'Policy identifier correction.',
        expected_state: null,
        business_impact: null,
        suggested_assignee_id: null,
        origin: 'MANUAL',
        subjects: [],
        root_cause: null,
        acceptance_criteria: null,
        resolution_summary: null,
        blocked_reason: null,
        verified_at: null,
        closed_at: null,
        duplicate_of_id: null,
        closure_outcome: null,
        risk_acceptance_rationale: null,
        risk_review_at: null,
      }
      await page.route('**/api/users/identities?**', (route) => route.fulfill({ json: [] }))
      await page.route('**/api/data-issues**', (route) => {
        const request = route.request()
        const path = new URL(request.url()).pathname
        if (request.method() !== 'GET') {
          writes.push(path)
          return route.fulfill({ status: 500, json: { detail: 'Unexpected form submission' } })
        }
        if (path.endsWith('/events') || path === '/api/data-issues')
          return route.fulfill({ json: { items: [], next_cursor: null } })
        if (/\/(actions|evidence|external-links|revisions|assignment-candidates)$/.test(path))
          return route.fulfill({ json: [] })
        return route.fulfill({ json: issue })
      })

      for (const [index, stage] of [
        ['NEW', 'start_triage', 'Start triage', 'Start triage'],
        ['TRIAGE', 'plan', 'Start planning', 'Plan remediation'],
        ['VERIFICATION', 'verify_and_close', 'Verification', 'Verify resolution'],
      ].entries()) {
        issue.id = index + 7
        issue.status = stage[0]
        issue.allowed_actions = [stage[1], 'edit', 'manage_actions']
        await page.goto(`/#data-issues/${issue.id}`)
        await page.evaluate((value) => {
          document.documentElement.dataset.theme = value
        }, theme)
        const trigger = page.getByRole('button', { name: stage[2], exact: true })
        await trigger.click()
        const dialog = page.getByRole('dialog', { name: stage[3], exact: true })
        await expect(dialog).toBeVisible()
        await expectThinFocus(page, dialog.locator('textarea').first())
        await dialog.screenshot({ path: testInfo.outputPath(`${stage[0]}-text.png`) })

        const select = dialog.locator('.app-select__trigger').first()
        const before = await select.boundingBox()
        await expectThinFocus(page, select)
        await select.press('ArrowDown')
        await expect(select).toHaveAttribute('aria-expanded', 'true')
        await expect(select).toHaveCSS('outline-width', '1px')
        await expect(select).toHaveCSS('box-shadow', 'none')
        await dialog.screenshot({ path: testInfo.outputPath(`${stage[0]}-dropdown.png`) })
        await page.keyboard.press('Enter')
        await expect(select).toHaveAttribute('aria-expanded', 'false')
        await expect(select).toBeFocused()
        const after = await select.boundingBox()
        expect(after.width).toBe(before.width)
        expect(after.height).toBe(before.height)

        if (stage[0] === 'NEW') {
          // Invalid selectors retain their semantic red edge but never restore the broad halo.
          await dialog.getByRole('button', { name: 'Complete', exact: true }).click()
          const invalid = dialog.locator('#triage-type')
          await invalid.click()
          await expect(invalid).toHaveAttribute('aria-invalid', 'true')
          await expect(invalid).toHaveCSS('outline-width', '1px')
          await expect(invalid).toHaveCSS('box-shadow', 'none')
          expect(
            await invalid.evaluate((element) => {
              const style = getComputedStyle(element)
              return style.outlineColor === style.borderTopColor
            }),
          ).toBe(true)
          await dialog.screenshot({ path: testInfo.outputPath('triage-error-dropdown.png') })
          await page.keyboard.press('Escape')
        }
        await dialog.getByRole('button', { name: `Close ${stage[3]}`, exact: true }).click()
        await expect(dialog).toHaveCount(0)
        await expect(trigger).toBeFocused()
      }

      // The generic action editor includes native text inputs and a portalled searchable picker.
      await page.getByRole('button', { name: 'Add action', exact: true }).click()
      const editor = page.getByRole('dialog', { name: 'Add action', exact: true })
      await expectThinFocus(
        page,
        editor.getByRole('textbox', { name: 'Action title', exact: true }),
      )
      const assignee = editor.locator('#issue-action-assignee')
      await expectThinFocus(page, assignee)
      await assignee.click()
      const search = editor.getByRole('searchbox', { name: 'Search names or roles' })
      await expect(search).toBeFocused()
      await expect(search).toHaveCSS('--focus-width', '1px')
      await expect(assignee).toHaveCSS('outline-width', '1px')
      await expect(assignee).toHaveCSS('box-shadow', 'none')
      await editor.screenshot({ path: testInfo.outputPath('action-search-dropdown.png') })
      await page.keyboard.press('Escape')
      await editor.getByRole('button', { name: 'Cancel', exact: true }).click()

      // Intake uses the same treatment without changing its established validation or draft flow.
      await page.goto('/#products/1')
      await page.getByRole('button', { name: 'Actions', exact: true }).click()
      await page.getByTestId('report-product-issue').click()
      const report = page.getByRole('dialog', { name: 'Report an issue', exact: true })
      await expectThinFocus(page, report.getByRole('textbox', { name: 'What is wrong?' }))
      await expectThinFocus(page, report.locator('.app-select__trigger').first())
      await report.screenshot({ path: testInfo.outputPath('report-issue-focus.png') })
      await report.getByRole('button', { name: 'Cancel', exact: true }).click()
      expect(writes).toEqual([])
      expect(errors).toEqual([])
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
    })
  }
}
