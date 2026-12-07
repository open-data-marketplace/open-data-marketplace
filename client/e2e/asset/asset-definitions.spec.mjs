import { execFileSync } from 'node:child_process'
import { mkdir, readFile } from 'node:fs/promises'
import path from 'node:path'
import { test, expect } from '../fixtures/browser.mjs'

const fixture = process.env.ASSET_DEFINITIONS_FIXTURE
  ? JSON.parse(await readFile(process.env.ASSET_DEFINITIONS_FIXTURE, 'utf8'))
  : null
const output = path.resolve(
  process.env.E2E_ARTIFACT_DIR ?? '../test-results/asset-definitions/browser',
)
test.skip(!fixture, 'Requires the isolated PostgreSQL Asset definition fixture.')

test('downloads, rejects invalid workbooks, reviews and atomically imports definitions', async ({
  page,
}) => {
  // Only fixture-owned Assets are edited; the developer's application catalogue is never changed.
  test.setTimeout(120000)
  await mkdir(output, { recursive: true })
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  await page.goto(`/#assets/${fixture.root_id}`)
  await page.getByRole('button', { name: 'Sign in / Register', exact: true }).click()
  await page.locator('#username').fill(fixture.username)
  await page.locator('#password').fill(fixture.password)
  await page.getByRole('button', { name: 'Sign in', exact: true }).click()
  await expect(page.locator('.profile-menu summary')).toBeVisible()
  await page.goto(`/#assets/${fixture.root_id}`)
  const actions = page.getByRole('button', { name: 'Actions', exact: true })
  await actions.click()
  const downloadEvent = page.waitForEvent('download')
  await page.getByRole('menuitem', { name: 'Export definitions', exact: true }).click()
  const download = await downloadEvent
  const workbook = path.join(output, 'export.xlsx')
  await download.saveAs(workbook)
  expect(download.suggestedFilename()).toBe(`asset-${fixture.root_id}-definitions.xlsx`)
  expect(await page.getByRole('dialog').count()).toBe(0)

  // Reuse the exported two-column contract for actual Excel edits and deliberate validation errors.
  execFileSync(process.env.E2E_PYTHON ?? '../server/.venv/bin/python', [
    '-c',
    `
from openpyxl import load_workbook
from pathlib import Path
from uuid import uuid4
import sys
source, directory = sys.argv[1], Path(sys.argv[2])
stamp = uuid4().hex[:8]
for variant in ('header', 'unknown', 'duplicate', 'valid'):
    book = load_workbook(source)
    sheet = book.active
    assert tuple(cell.value for cell in sheet[1]) == ('global_asset_name', 'description')
    assert sheet.max_row == 5
    if variant == 'header': sheet['B1'] = 'Description'
    elif variant == 'unknown': sheet['A3'] = 'unknown-global-asset'
    elif variant == 'duplicate': sheet['A3'] = sheet['A2'].value
    else:
        for row in sheet.iter_rows(min_row=2): row[1].value = 'Reviewed definition ' + stamp + ' ' + str(row[0].value)
        sheet['B3'] = None
    book.save(directory / (variant + '.xlsx'))
    book.close()
`,
    workbook,
    output,
  ])
  await actions.click()
  await page.getByRole('menuitem', { name: 'Import definitions…', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Import definitions', exact: true })
  const picker = dialog.getByLabel('Excel workbook', { exact: true })
  await expect(picker).toHaveCount(1)
  await expect(dialog.getByRole('button', { name: 'Validate file', exact: true })).toBeDisabled()
  await page.screenshot({ path: path.join(output, 'import-initial.png') })
  const original = await (await page.request.get(`/api/assets/${fixture.root_id}`)).json()
  for (const [variant, message] of [
    ['header', 'Column headers must be exactly'],
    ['unknown', 'Row 3: Unknown'],
    ['duplicate', 'Row 3: Duplicate'],
  ]) {
    await picker.setInputFiles(path.join(output, `${variant}.xlsx`))
    if (variant === 'header') {
      // A real in-flight request keeps attachment, confirmation and dismissal disabled.
      await page.route(
        '**/definitions/preview',
        async (route) => {
          await new Promise((resolve) => setTimeout(resolve, 600))
          await route.continue()
        },
        { times: 1 },
      )
    }
    await dialog.getByRole('button', { name: 'Validate file', exact: true }).click()
    if (variant === 'header') {
      await expect(picker).toBeDisabled()
      await expect(dialog.getByRole('button', { name: 'Cancel', exact: true })).toBeDisabled()
      await expect(
        dialog.getByRole('button', { name: 'Close Import definitions', exact: true }),
      ).toBeDisabled()
      await page.screenshot({ path: path.join(output, 'import-validating.png') })
    }
    await expect(dialog.getByRole('alert')).toContainText(message)
    await expect(dialog.getByRole('alert')).toContainText('no changes saved')
    expect(
      (await (await page.request.get(`/api/assets/${fixture.root_id}`)).json()).description,
    ).toBe(original.description)
    await page.screenshot({ path: path.join(output, `import-${variant}-error.png`) })
  }

  // Compare the approved modal layout across desktop, tablet, mobile and both semantic themes.
  for (const [width, height] of [
    [1440, 900],
    [1920, 1080],
    [768, 1024],
    [390, 844],
  ]) {
    await page.setViewportSize({ width, height })
    for (const theme of ['light', 'dark']) {
      await page.evaluate((value) => {
        document.documentElement.dataset.theme = value
      }, theme)
      await expect(dialog).toBeVisible()
      const bounds = await dialog.boundingBox()
      expect(bounds.x).toBeGreaterThanOrEqual(0)
      expect(bounds.x + bounds.width).toBeLessThanOrEqual(width)
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
      await page.screenshot({ path: path.join(output, `import-errors-${width}-${theme}.png`) })
    }
  }
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.evaluate(() => {
    document.documentElement.dataset.theme = 'light'
  })
  await picker.setInputFiles(path.join(output, 'valid.xlsx'))
  await dialog.getByRole('button', { name: 'Validate file', exact: true }).click()
  await expect(
    dialog.getByRole('heading', { name: 'Review definitions', exact: true }),
  ).toBeVisible()
  await expect(dialog.getByRole('status')).toContainText('3 changed · 0 unchanged · 1 blank')
  await page.screenshot({ path: path.join(output, 'import-preview.png') })
  await dialog.getByRole('button', { name: 'Import 3 definitions', exact: true }).click()
  await expect(dialog).toHaveCount(0)
  await expect(
    page.getByRole('status').filter({ hasText: '3 definitions imported successfully.' }),
  ).toBeVisible()
  expect(
    (await (await page.request.get(`/api/assets/${fixture.root_id}`)).json()).description,
  ).toMatch(/^Reviewed definition /)

  // Columns remain valid one-row scopes, and Escape returns focus to the Actions trigger.
  await page.goto(`/#assets/${fixture.column_id}`)
  await actions.click()
  await page.getByRole('menuitem', { name: 'Import definitions…', exact: true }).click()
  await expect(dialog).toBeVisible()
  await picker.focus()
  await page.keyboard.press('Tab')
  expect(await dialog.evaluate((element) => element.contains(document.activeElement))).toBe(true)
  await page.keyboard.press('Escape')
  await expect(dialog).toHaveCount(0)
  await expect(actions).toBeFocused()
  expect(errors).toEqual([])
})
