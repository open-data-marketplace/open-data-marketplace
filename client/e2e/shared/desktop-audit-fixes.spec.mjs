import { test, expect } from '../fixtures/browser.mjs'

test.skip(!process.env.AUDIT_USERNAME, 'Requires the seeded development catalogue')

async function signIn(page) {
  // Use the existing demo reader and never write catalogue records during verification.
  const response = await page.request.post('/api/auth/login', {
    headers: { 'x-marketplace-csrf': '1' },
    data: { username: process.env.AUDIT_USERNAME, password: process.env.AUDIT_PASSWORD },
  })
  expect(response.status()).toBe(200)
}

for (const signedIn of [false, true]) {
  test(`previously failing catalogue reads succeed for ${signedIn ? 'signed-in' : 'public'} readers`, async ({
    page,
  }, testInfo) => {
    // Classification and quality projections remain readable through their original access contracts.
    if (signedIn) await signIn(page)
    const prefix = signedIn ? '/api' : '/api/public'
    const paths = [
      '/classifications/statistics',
      '/data-quality/domains/overview',
      '/assets/2353/data-quality/aggregate',
      '/assets/1932/lineage?level=column',
      ...['public', 'internal', 'confidential', 'highly-confidential'].map(
        (code) => `/classifications/${code}/entities`,
      ),
    ]
    for (const path of paths) {
      const response = await page.request.get(prefix + path)
      expect(response.status(), path).toBe(200)
    }
    const batch = await page.request.post(prefix + '/classifications/effective/batch', {
      headers: { 'x-marketplace-csrf': '1' },
      data: {
        targets: [
          { target_type: 'DATA_ASSET', target_id: 2353 },
          { target_type: 'DATA_PRODUCT', target_id: 1 },
        ],
      },
    })
    expect(batch.status()).toBe(200)
    expect(await batch.json()).toHaveLength(2)
    if (signedIn) {
      for (const path of [
        '/source-systems/2/assets',
        '/data-products/1/explorer',
        '/use-cases/2/explorer',
        '/data-management-maturity/overview',
      ]) {
        expect((await page.request.get('/api' + path)).status(), path).toBe(200)
      }
    }
    // Successful reads restore the populated catalogue rather than leaving its earlier error shell.
    await page.goto('/#classifications')
    await expect(page.locator('.classification-definition-grid .classification-card')).toHaveCount(
      4,
    )
    await expect(
      page.getByRole('button', { name: 'Retry classifications', exact: true }),
    ).toHaveCount(0)
    await page.screenshot({
      path: testInfo.outputPath('classification-discovery.png'),
      fullPage: true,
    })
    await page.goto('/#domains')
    await expect(page.locator('.domain-discovery-card').first()).toBeVisible()
    await expect(page.locator('.domain-quality-message')).toHaveCount(0)
    await expect(page.getByText('Loading quality status…', { exact: true })).toHaveCount(0)
    await page.screenshot({ path: testInfo.outputPath('domain-discovery.png'), fullPage: true })
  })
}

for (const collection of [true, false]) {
  test(`${collection ? 'Collection' : 'Glossary'} editor retains contextual labels and draft protection`, async ({
    page,
  }, testInfo) => {
    await signIn(page)
    const route = collection ? 'business-layer/collections/36/edit' : 'glossary/9/edit'
    const context = collection ? 'Collection' : 'Glossary'
    await page.goto('/#' + route)
    await expect(page.locator('#glossary-name')).toBeVisible()
    const sidebar = page.getByRole('complementary', { name: `${context} information and links` })
    const countLabel = collection ? 'Objects & attributes' : 'Business terms'
    await expect(
      sidebar.getByRole('heading', { name: `${context} information`, exact: true }),
    ).toBeVisible()
    await expect(sidebar.getByText(countLabel, { exact: true })).toBeVisible()
    const back = sidebar.getByRole('link', {
      name: collection ? 'Back to Collection' : 'Back to glossary',
      exact: true,
    })
    await expect(back).toHaveAttribute(
      'href',
      collection ? '#business-layer/collections/36' : '#glossary',
    )
    for (const [width, height] of [
      [1440, 900],
      [1920, 1080],
      [2560, 1440],
      [390, 844],
    ]) {
      for (const theme of ['light', 'dark']) {
        await page.setViewportSize({ width, height })
        await page.evaluate((value) => {
          document.documentElement.dataset.theme = value
          scrollTo(0, 0)
        }, theme)
        await expect(page.getByRole('main')).toHaveCount(1)
        expect(
          await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1),
        ).toBe(true)
        await page.screenshot({
          path: testInfo.outputPath(`${context}-${width}-${theme}.png`),
          fullPage: true,
          animations: 'disabled',
        })
      }
    }
    // Leaving the editor still protects a draft; cancellation retains the user's local input.
    await page.locator('#glossary-name').fill('Unsaved verification draft')
    await back.click()
    const dialog = page.getByRole('dialog', { name: 'Discard unsaved changes?' })
    await expect(dialog).toBeVisible()
    await dialog.getByRole('button', { name: 'Continue editing', exact: true }).click()
    await expect(page.locator('#glossary-name')).toHaveValue('Unsaved verification draft')
    await back.click()
    await dialog.getByRole('button', { name: 'Discard changes', exact: true }).click()
    await expect(page).toHaveURL(collection ? /#business-layer\/collections\/36$/ : /#glossary$/)
  })
}
