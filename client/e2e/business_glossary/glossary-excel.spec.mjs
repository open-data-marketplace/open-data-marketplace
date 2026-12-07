import { readFile, mkdir } from 'node:fs/promises'
import path from 'node:path'
import { test, expect } from '../fixtures/browser.mjs'

const fixturePath = process.env.MARKETPLACE_EXCEL_UI_FIXTURE
const workbookPath = process.env.MARKETPLACE_EXCEL_UI_WORKBOOK
const output = path.resolve('../docs/design/implemented/glossary-excel')
test.skip(
  !fixturePath || !workbookPath,
  'requires an isolated glossary fixture and its edited real Excel export',
)

test('real glossary Excel staging, remediation, reviewed commit, downloads and reader permissions', async ({
  browser,
}) => {
  // This opt-in workflow uses a signed development session and actual FastAPI/MySQL responses without API interception.
  test.setTimeout(120000)
  const fixture = JSON.parse(await readFile(fixturePath, 'utf8'))
  const context = await browser.newContext({
    viewport: { width: 1440, height: 1000 },
    acceptDownloads: true,
  })
  await context.addCookies([
    {
      name: 'marketplace_session',
      value: fixture.token,
      domain: '127.0.0.1',
      path: '/',
      httpOnly: true,
      sameSite: 'Lax',
    },
  ])
  const page = await context.newPage()
  const downloadedFiles = []
  if (process.env.MARKETPLACE_BROWSER_DOWNLOAD_DIRECTORY) {
    // A remote Windows browser needs a native download directory rather than the Linux runner's artifact path.
    const target = await context.newCDPSession(page)
    const { targetInfo } = await target.send('Target.getTargetInfo')
    const connection = await browser.newBrowserCDPSession()
    connection.on('Browser.downloadWillBegin', (item) => downloadedFiles.push(item))
    await connection.send('Browser.setDownloadBehavior', {
      behavior: 'allowAndName',
      downloadPath: process.env.MARKETPLACE_BROWSER_DOWNLOAD_DIRECTORY,
      browserContextId: targetInfo.browserContextId,
      eventsEnabled: true,
    })
  }
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  page.on('response', (response) => {
    if (response.url().includes('/api/') && response.status() >= 400)
      errors.push(`${response.status()} ${new URL(response.url()).pathname}`)
  })
  await mkdir(output, { recursive: true })
  async function capture(name) {
    // Capture the actual Vue page and ensure that only the results table, rather than the page, can scroll horizontally.
    await page.mouse.move(0, 0)
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
    const modal = await page
      .getByRole('dialog', { name: 'Import business terms', exact: true })
      .isVisible()
    await page.screenshot({ path: path.join(output, name), fullPage: !modal })
  }
  try {
    await page.goto(`/#glossary/${fixture.glossary_id}`)
    await expect(page.getByRole('button', { name: 'Import / Export', exact: true })).toBeVisible()
    await capture('01-glossary-toolbar.png')
    await page.getByRole('button', { name: 'Import / Export', exact: true }).click()
    await capture('02-import-export-menu.png')
    await page.getByRole('menuitem', { name: 'Import taxonomy', exact: true }).click()
    await expect(page.getByRole('dialog', { name: 'Import taxonomy', exact: true })).toBeVisible()
    await page.getByRole('button', { name: 'Cancel', exact: true }).click()
    await page.getByRole('button', { name: 'Import / Export', exact: true }).click()
    const exportDownload = page.waitForEvent('download')
    await page.getByRole('menuitem', { name: 'Export glossary to Excel' }).click()
    const workbook = await exportDownload
    expect(workbook.suggestedFilename()).toMatch(/\.xlsx$/)
    expect(await workbook.failure()).toBeNull()
    // Verify the actual downloaded file, not Chromium's consumed/evicted fetch-response buffer.
    let exportedBytes
    if (process.env.MARKETPLACE_BROWSER_DOWNLOAD_MOUNT) {
      const recorded = downloadedFiles.find(
        (item) => item.suggestedFilename === workbook.suggestedFilename(),
      )
      expect(recorded).toBeTruthy()
      exportedBytes = await readFile(
        path.join(process.env.MARKETPLACE_BROWSER_DOWNLOAD_MOUNT, recorded.guid),
      )
    } else {
      exportedBytes = await readFile(await workbook.path())
    }
    expect(exportedBytes.subarray(0, 2).toString()).toBe('PK')
    expect(exportedBytes.byteLength).toBeGreaterThan(1000)
    await page.getByRole('button', { name: 'Import / Export', exact: true }).click()
    await page.getByRole('menuitem', { name: 'Import Excel glossary' }).click()
    const dialog = page.getByRole('dialog', { name: 'Import business terms', exact: true })
    await expect(dialog.getByText(/Maximum .*MiB/)).toBeVisible()
    await capture('03-upload-desktop.png')
    const templateDownload = page.waitForEvent('download')
    await dialog.getByRole('button', { name: 'Download Excel template' }).click()
    expect((await templateDownload).suggestedFilename()).toMatch(/template\.xlsx$/)
    await dialog.locator('input[type=file]').setInputFiles({
      name: 'customer-glossary.xlsx',
      mimeType: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
      buffer: await readFile(workbookPath),
    })
    await dialog.getByRole('button', { name: 'Continue', exact: true }).click()
    await expect(dialog.getByRole('heading', { name: 'Validate business terms' })).toBeVisible()
    await expect(dialog.getByRole('button', { name: 'Review changes', exact: true })).toBeDisabled()
    await dialog.getByRole('button', { name: 'Details for row 6', exact: true }).click()
    await expect(dialog.getByText('unknown@example.test', { exact: true }).first()).toBeVisible()
    await capture('04-validation-errors.png')
    const errorDownload = page.waitForEvent('download')
    await dialog.getByRole('button', { name: 'Download errors' }).click()
    expect((await errorDownload).suggestedFilename()).toMatch(/\.xlsx$/)
    await dialog.getByRole('button', { name: 'Correct staged row' }).click()
    await dialog.getByLabel('Owner email', { exact: false }).fill(fixture.admin_email)
    await dialog.getByRole('button', { name: 'Save correction' }).click()
    await expect(dialog.getByRole('button', { name: 'Review changes', exact: true })).toBeEnabled()
    await dialog.getByRole('button', { name: 'Review changes', exact: true }).click()
    await expect(dialog.getByRole('heading', { name: 'Review changes', exact: true })).toBeVisible()
    await expect(
      dialog.getByText('An individual or organization receiving services.', { exact: true }),
    ).toBeVisible()
    await expect(
      dialog.getByText('A party that holds or receives products and services.', { exact: true }),
    ).toBeVisible()
    await capture('05-review-desktop.png')
    await page.setViewportSize({ width: 768, height: 1024 })
    await capture('06-review-tablet.png')
    await page.setViewportSize({ width: 390, height: 844 })
    await capture('07-review-mobile.png')
    await page.setViewportSize({ width: 1440, height: 1000 })
    await page.evaluate(() => (document.documentElement.dataset.theme = 'dark'))
    await capture('08-review-dark.png')
    await page.evaluate(() => (document.documentElement.dataset.theme = 'light'))
    await dialog.getByRole('button', { name: 'Import changes', exact: true }).click()
    await expect(
      dialog.getByRole('heading', { name: 'Business terms imported successfully' }),
    ).toBeVisible()
    await expect(dialog.getByText('Created', { exact: true })).toBeVisible()
    await capture('09-import-complete.png')
    await dialog.getByRole('button', { name: 'Return to glossary' }).click()
    await expect(
      page
        .getByRole('button', { name: /Customer Consent/ })
        .or(page.getByRole('link', { name: 'Customer Consent', exact: true })),
    ).toBeVisible()
    // Verify read-only users retain export but receive no import actions in the same rendered page.
    await context.addCookies([
      {
        name: 'marketplace_session',
        value: fixture.reader_token,
        domain: '127.0.0.1',
        path: '/',
        httpOnly: true,
        sameSite: 'Lax',
      },
    ])
    await page.reload()
    await page.getByRole('button', { name: 'Import / Export', exact: true }).click()
    await expect(page.getByRole('menuitem')).toHaveCount(1)
    await expect(page.getByRole('menuitem', { name: 'Export glossary to Excel' })).toBeVisible()
    await capture('10-read-only-menu.png')
    expect(errors).toEqual([])
  } finally {
    await context.close()
  }
})
