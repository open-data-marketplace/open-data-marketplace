import { mkdir, readFile, writeFile } from 'node:fs/promises'
import { test, expect } from '../fixtures/browser.mjs'
import { orangeCatalogue } from '../fixtures/orange-theme.mjs'

// Use the same recorded catalogue as the layout assessment; unknown API calls fail closed.
const phase = process.env.ENTITY_COLOR_PHASE ?? 'after'
const evidence = process.env.ENTITY_COLOR_EVIDENCE === '1'
const root = new URL('../../../docs/design/entity-color-system/', import.meta.url)
// Historical pixel and geometry audits need their original captures; current semantic checks do not.
const baselineRoot = process.env.ENTITY_COLOR_BASELINE_ROOT
  ? new URL(process.env.ENTITY_COLOR_BASELINE_ROOT.replace(/\/?$/, '/'), 'file://')
  : null
const cases = [
  ['domains', 'domains', 'data_domain', 'overview'],
  ['domain-detail', 'domains/11', 'data_domain', 'detail'],
  ['applications', 'application-domains', 'application_domain', 'overview'],
  ['application-detail', 'application-domains/1', 'application_domain', 'detail'],
  ['products', 'products', 'data_product', 'overview'],
  ['product-detail', 'products/1', 'data_product', 'detail'],
  ['use-cases', 'use-cases', 'use_case', 'overview'],
  ['use-case-detail', 'use-cases/2', 'use_case', 'detail'],
  ['glossaries', 'glossary', 'glossary', 'overview'],
  ['glossary-detail', 'glossary/32', 'glossary', 'detail'],
  ['terms', 'search?q=customer&type=business-terms', 'business_term', 'overview'],
  ['term-detail', 'business-terms/242', 'glossary', 'detail'],
  ['assets', 'assets', 'data_asset', 'overview'],
  ['asset-detail', 'assets/425', 'data_asset', 'detail'],
  ['cdes', 'critical-data-elements', 'critical_data_element', 'overview'],
  ['cde-detail', 'critical-data-elements/13', 'critical_data_element', 'detail'],
  ['sources', 'admin/technical-metadata/source-systems', 'source_system', 'overview'],
  ['source-detail', 'admin/technical-metadata/source-systems/2', 'source_system', 'detail'],
  ['users', 'users', 'user', 'overview'],
  ['user-detail', 'users/61', 'user', 'detail'],
  ['tags', 'tags/5', 'tag', 'detail'],
  ['tag-management', 'tags', 'tag', 'overview'],
  ['classifications', 'classifications', 'classification', 'overview'],
  ['classification-detail', 'classifications/PUBLIC', 'classification', 'detail'],
  ['contracts', 'data-use-contracts', 'data_use_contract', 'overview'],
  ['contract-detail', 'data-use-contracts/42', 'data_use_contract', 'detail'],
]
const mandatory = [
  'domains',
  'applications',
  'products',
  'use-cases',
  'glossaries',
  'assets',
  'cdes',
  'tags',
  'classifications',
]
const responsive = ['products', 'glossaries', 'cdes', 'asset-detail', 'tag-management']
const viewports = (name) => [
  [1440, 900, 'light'],
  ...(mandatory.includes(name)
    ? [
        [1920, 1080, 'light'],
        [2560, 1440, 'light'],
      ]
    : []),
  [1440, 900, 'dark'],
  ...(responsive.includes(name)
    ? [
        [390, 844, 'light'],
        [768, 1024, 'light'],
      ]
    : []),
]

async function measure(page, dialog) {
  // Record layout and actual paint roles so the accent cannot silently spread into content or actions.
  return page.evaluate(async (dialog) => {
    const scope = dialog
      ? document.querySelector('dialog[open]')
      : document.querySelector('#main-content')
    const header = scope.querySelector(dialog ? '.tag-dialog__heading' : '.marketplace-page-header')
    const surface = header.classList.contains('entity-hero--embedded')
      ? header.closest('.entity-hero--bleed')
      : header
    const box = (e) => {
      const r = e.getBoundingClientRect()
      return { x: r.x, y: r.y, width: r.width, height: r.height }
    }
    const paint = (e) => ({
      ...box(e),
      text: e.textContent.trim().slice(0, 100),
      color: getComputedStyle(e).color,
      background: getComputedStyle(e).backgroundColor,
      image: getComputedStyle(e).backgroundImage,
      nativeToggle: e instanceof HTMLInputElement && ['checkbox', 'radio'].includes(e.type),
    })
    const urls = [
      ...getComputedStyle(surface).backgroundImage.matchAll(/url\("?([^")]+)"?\)/g),
    ].map((m) => m[1])
    const images = await Promise.all(
      urls.map(async (url) => {
        const img = new Image()
        img.src = url
        await img.decode()
        return { url: new URL(url, location.href).pathname, width: img.naturalWidth }
      }),
    )
    const token = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim()
    const visible = (e) => e.getClientRects().length && getComputedStyle(e).visibility !== 'hidden'
    return {
      header: paint(header),
      surface: paint(surface),
      images,
      title: paint(header.querySelector('h1,h2')),
      entity: surface.getAttribute('data-entity-theme'),
      emphasis: surface.getAttribute('data-entity-emphasis'),
      accent: getComputedStyle(surface).getPropertyValue('--entity-accent-color').trim(),
      actionToken: token('--action-bg'),
      surfaceToken: token('--bg-surface'),
      overflow: document.documentElement.scrollWidth - innerWidth,
      tables: [...scope.querySelectorAll('table')].filter(visible).map(paint),
      fields: [...scope.querySelectorAll('input,select,[role=combobox]')]
        .filter(visible)
        .slice(0, 8)
        .map(paint),
      actions: [
        ...scope.querySelectorAll('.marketplace-primary-action,.button-primary,.primary-action'),
      ]
        .filter(visible)
        .map(paint),
      icons: [...header.querySelectorAll('[data-entity-icon]')].map((e) => ({
        ...paint(e),
        icon: e.dataset.entityIcon,
        entity: e.dataset.entityType,
      })),
    }
  }, dialog)
}

async function renderedTextContrast(page, locator) {
  // Sample actual artwork beneath the text, rather than pretending every hero has a flat background.
  const original = await locator.getAttribute('style')
  const sample = await locator.evaluate((element) => {
    const range = document.createRange()
    range.selectNodeContents(element)
    const rect = range.getBoundingClientRect()
    const color = getComputedStyle(element).color
    element.style.setProperty('color', 'transparent', 'important')
    return { color, clip: { x: rect.x, y: rect.y, width: rect.width, height: rect.height } }
  })
  const buffer = await page.screenshot({ clip: sample.clip, animations: 'disabled' })
  await locator.evaluate((element, original) => {
    if (original === null) element.removeAttribute('style')
    else element.setAttribute('style', original)
  }, original)
  return page.evaluate(
    async ({ png, color }) => {
      const image = new Image()
      image.src = `data:image/png;base64,${png}`
      await image.decode()
      const canvas = document.createElement('canvas')
      canvas.width = image.width
      canvas.height = image.height
      const ctx = canvas.getContext('2d')
      const luminance = ([r, g, b]) => {
        const values = [r, g, b]
          .map((c) => c / 255)
          .map((c) => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4))
        return values[0] * 0.2126 + values[1] * 0.7152 + values[2] * 0.0722
      }
      ctx.fillStyle = color
      ctx.fillRect(0, 0, 1, 1)
      const foreground = luminance(ctx.getImageData(0, 0, 1, 1).data)
      ctx.drawImage(image, 0, 0)
      const pixels = ctx.getImageData(0, 0, image.width, image.height).data
      let minimum = Infinity
      // Sampling the text's full bounding region is conservative, including gaps between wrapped lines.
      for (let y = 1; y < image.height; y += 4)
        for (let x = Math.min(60, image.width / 4); x < image.width; x += 4) {
          const index = (y * image.width + Math.floor(x)) * 4
          const background = luminance(pixels.slice(index, index + 3))
          minimum = Math.min(
            minimum,
            (Math.max(foreground, background) + 0.05) / (Math.min(foreground, background) + 0.05),
          )
        }
      return minimum
    },
    { png: buffer.toString('base64'), color: sample.color },
  )
}

async function compareContent(page, before, after, surface) {
  // Intentional hero tint changes are allowed; content outside that surface retains its visual contract.
  return page.evaluate(
    async ({ before, after, surface }) => {
      const load = async (png) => {
        const image = new Image()
        image.src = `data:image/png;base64,${png}`
        await image.decode()
        return image
      }
      const images = await Promise.all([load(before), load(after)])
      const canvas = document.createElement('canvas')
      canvas.width = images[0].width
      canvas.height = images[0].height
      const ctx = canvas.getContext('2d')
      const pixels = images.map((image) => {
        ctx.drawImage(image, 0, 0)
        return ctx.getImageData(0, 0, canvas.width, canvas.height).data
      })
      let changed = 0
      let compared = 0
      for (let y = 0; y < canvas.height; y++)
        for (let x = 0; x < canvas.width; x++) {
          if (
            x >= surface.x - 2 &&
            x <= surface.x + surface.width + 2 &&
            y >= surface.y - 2 &&
            y <= surface.y + surface.height + 2
          )
            continue
          const index = (y * canvas.width + x) * 4
          if (
            [0, 1, 2].some(
              (offset) => Math.abs(pixels[0][index + offset] - pixels[1][index + offset]) > 20,
            )
          )
            changed++
          compared++
        }
      return { changed, compared, ratio: changed / compared }
    },
    { before: before.toString('base64'), after: after.toString('base64'), surface },
  )
}

for (const [name, route, entity, kind, expectsAccent = true] of cases) {
  test(`entity color: ${name}`, async ({ page }, testInfo) => {
    // Keep baseline evidence separate from expected UI screenshots and never rewrite historical audits.
    test.setTimeout(120000)
    if (phase === 'after' && !baselineRoot)
      testInfo.annotations.push({
        type: 'historical-visual-baseline-unavailable',
        description:
          'Current entity/contrast checks run; historical geometry and pixels require ENTITY_COLOR_BASELINE_ROOT.',
      })
    const state = await orangeCatalogue(page)
    const errors = []
    page.on('pageerror', (error) => errors.push(error.message))
    const records = []
    const baseline =
      phase === 'after' && baselineRoot
        ? JSON.parse(
            await readFile(new URL(`measurements/before/${name}.json`, baselineRoot), 'utf8'),
          )
        : []
    for (const [width, height, theme] of viewports(name)) {
      await page.setViewportSize({ width, height })
      await page.emulateMedia({ colorScheme: theme })
      // A pointer left over a newly positioned dialog control would compare hover with default paint.
      await page.mouse.move(0, 0)
      await page.goto(`/?entity-color=${name}#${route}`)
      await page.waitForLoadState('networkidle')
      await page.evaluate((theme) => (document.documentElement.dataset.theme = theme), theme)
      if (name === 'tag-management') {
        await page.getByRole('button', { name: 'Manage tags', exact: true }).click()
        await expect(page.getByRole('dialog')).toBeVisible()
      }
      await page.evaluate(() => document.fonts.ready)
      // Responsive navigation measures after paint; record geometry only once that resize has settled.
      await page.evaluate(
        () => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))),
      )
      await page.waitForFunction(() => {
        const navigation = document.querySelector('[data-navbar-ready]')
        return (
          navigation?.dataset.navbarReady === 'true' &&
          Number(navigation.dataset.navbarWidth) === navigation.getBoundingClientRect().width
        )
      })
      const data = await measure(page, name === 'tag-management')
      expect(data.overflow).toBeLessThanOrEqual(0)
      expect(data.title.width).toBeGreaterThan(0)
      // Scalable artwork uses the approved viewBox; raster photographs still need desktop resolution.
      for (const image of data.images) {
        if (image.url.endsWith('.svg')) expect(image.width).toBe(960)
        else expect(image.width).toBeGreaterThanOrEqual(1500)
      }
      if (phase === 'after') {
        expect(data.entity).toBe(entity)
        expect(data.emphasis).toBe(kind)
        if (expectsAccent) {
          expect(data.accent).not.toBe('')
          // Accented heroes, including compact contracts, use the shared linear gradient.
          expect(data.surface.image).toContain('linear-gradient(')
        } else {
          expect(data.accent).toBe('')
          expect(data.surface.image).not.toContain('linear-gradient(')
        }
        // The existing icon registry supplies every accent; no feature component invents a palette.
        if (data.icons.length) expect(data.icons.some((icon) => icon.entity === entity)).toBe(true)
        if (baselineRoot) {
          const before = baseline.find((row) => row.width === width && row.theme === theme)
          for (const region of ['header', 'surface', 'title'])
            for (const dimension of ['x', 'y', 'width', 'height'])
              expect(data[region][dimension]).toBeCloseTo(before[region][dimension], 1)
          expect(data.images).toEqual(before.images)
          // Entity decoration must not recolor browsing controls, data tables, or primary actions.
          for (const collection of ['fields', 'tables', 'actions']) {
            // Native checkboxes have no text: their UA color is unrelated to the painted checkmark or label.
            const roles = (items) =>
              items.map(({ color, background, image }, index) => ({
                color: data[collection][index].nativeToggle ? undefined : color,
                background,
                image,
              }))
            expect(roles(data[collection])).toEqual(roles(before[collection]))
          }
        }
        const header = page
          .locator(name === 'tag-management' ? '.tag-dialog__heading' : '.marketplace-page-header')
          .first()
        data.titleContrast = await renderedTextContrast(page, header.locator('h1,h2').first())
        expect(data.titleContrast).toBeGreaterThanOrEqual(4.5)
      }
      const filename = `${name}-${width}-${theme}.png`
      const screenshot = evidence
        ? new URL(`screenshots/${phase}/${filename}`, root).pathname
        : testInfo.outputPath(filename)
      if (evidence) await mkdir(new URL(`screenshots/${phase}/`, root), { recursive: true })
      const captured = await page.screenshot({ path: screenshot, animations: 'disabled' })
      if (phase === 'after' && baselineRoot) {
        const before = await readFile(new URL(`screenshots/before/${filename}`, baselineRoot))
        data.contentComparison = await compareContent(page, before, captured, data.surface)
        expect(data.contentComparison.ratio).toBeLessThanOrEqual(0.002)
      }
      records.push({
        name,
        route,
        entity,
        kind,
        width,
        height,
        theme,
        screenshot: `screenshots/${phase}/${filename}`,
        ...data,
      })
      // Interactions follow the matching-state captures so they cannot change baseline focus or hover.
      if (phase === 'after') {
        const header = page
          .locator(name === 'tag-management' ? '.tag-dialog__heading' : '.marketplace-page-header')
          .first()
        const action = header.locator('button:not([disabled]),a[href]').first()
        if (await action.count()) {
          await action.hover()
          await action.focus()
          await expect(action).toBeFocused()
          await action.blur()
        }
      }
      if (name === 'tag-management') await page.keyboard.press('Escape')
    }
    expect(errors).toEqual([])
    expect(state.unexpected).toEqual([])
    if (evidence) {
      await mkdir(new URL(`measurements/${phase}/`, root), { recursive: true })
      await writeFile(
        new URL(`measurements/${phase}/${name}.json`, root),
        JSON.stringify(records, null, 2) + '\n',
      )
    }
    await testInfo.attach('measurements', {
      body: JSON.stringify(records),
      contentType: 'application/json',
    })
  })
}
