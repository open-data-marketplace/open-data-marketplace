import { readFile } from 'node:fs/promises'
import { createServer } from 'node:http'
import { resolve, extname, sep } from 'node:path'
import { gzipSync } from 'node:zlib'
import { chromium } from '@playwright/test'

// Compare build artifacts under repeatable cold-cache network and CPU conditions.
const directory = resolve(process.argv[2] ?? 'dist')
const profiles = [
  {
    name: 'desktop',
    viewport: { width: 1440, height: 900 },
    dpr: 1,
    mbps: 10,
    latency: 40,
    cpu: 1,
  },
  {
    name: 'mobile',
    viewport: { width: 390, height: 844 },
    dpr: 2,
    mbps: 1.6,
    latency: 150,
    cpu: 4,
  },
]
const types = {
  '.html': 'text/html',
  '.js': 'text/javascript',
  '.css': 'text/css',
  '.png': 'image/png',
  '.webp': 'image/webp',
  '.svg': 'image/svg+xml',
}
const cache = new Map()
const server = createServer(async (request, response) => {
  // Serve compressed production artifacts without relying on development-server transforms.
  const pathname = decodeURIComponent(new URL(request.url, 'http://localhost').pathname)
  const filename = resolve(directory, pathname === '/' ? 'index.html' : pathname.slice(1))
  if (!filename.startsWith(directory + sep)) {
    response.writeHead(403).end()
    return
  }
  try {
    if (!cache.has(filename)) {
      const content = await readFile(filename)
      const compressed = ['.html', '.js', '.css', '.svg'].includes(extname(filename))
      cache.set(filename, { body: compressed ? gzipSync(content) : content, compressed })
    }
    const { body, compressed } = cache.get(filename)
    response
      .writeHead(200, {
        'Content-Type': types[extname(filename)] ?? 'application/octet-stream',
        'Cache-Control': 'no-store',
        ...(compressed ? { 'Content-Encoding': 'gzip' } : {}),
        'Content-Length': body.length,
      })
      .end(body)
  } catch {
    response.writeHead(404).end()
  }
})
await new Promise((done) => server.listen(0, '127.0.0.1', done))
const origin = `http://127.0.0.1:${server.address().port}`
let browser
const results = []
try {
  browser = await chromium.launch({
    executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE || undefined,
  })
  for (const profile of profiles) {
    for (let run = 1; run <= 3; run++) {
      // An isolated context and disabled cache ensure every sample downloads the complete page.
      const context = await browser.newContext({
        viewport: profile.viewport,
        deviceScaleFactor: profile.dpr,
      })
      const page = await context.newPage()
      const errors = []
      page.on('pageerror', (error) => errors.push(error.message))
      await page.route('**/api/**', (route) => {
        // Hold backend data constant: these figures measure frontend delivery, not live API latency.
        const path = new URL(route.request().url()).pathname
        if (path === '/api/auth/me')
          return route.fulfill({
            json: {
              id: 7,
              username: 'alex',
              firstname: 'Alex',
              lastname: 'Example',
              email: 'alex@example.test',
              role: 'admin',
              is_disabled: false,
              roles_and_responsibilities: [],
            },
          })
        if (path.includes('/authorization/capabilities'))
          return route.fulfill({ json: { resource_type: 'domain', create: true, items: [] } })
        return route.fulfill({ json: [] })
      })
      const session = await context.newCDPSession(page)
      await session.send('Network.enable')
      await session.send('Network.setCacheDisabled', { cacheDisabled: true })
      await session.send('Network.emulateNetworkConditions', {
        offline: false,
        latency: profile.latency,
        downloadThroughput: (profile.mbps * 1e6) / 8,
        uploadThroughput: (profile.mbps * 1e6) / 8,
      })
      await session.send('Emulation.setCPUThrottlingRate', { rate: profile.cpu })
      await page.addInitScript(() => {
        // Observe the largest visible content rather than timing only the JavaScript startup.
        window.coldLoadLcp = 0
        new PerformanceObserver((list) => {
          for (const entry of list.getEntries()) window.coldLoadLcp = entry.startTime
        }).observe({ type: 'largest-contentful-paint', buffered: true })
      })
      await page.goto(`${origin}/#discover`, { waitUntil: 'networkidle', timeout: 90000 })
      await page.getByRole('heading', { name: 'Discover trusted data across NN' }).waitFor()
      await page.evaluate(async () => {
        // Allow the authenticated page to paint before waiting for its photographic content.
        await new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)))
        await Promise.all([...document.images].map((image) => image.decode().catch(() => {})))
      })
      await page.waitForLoadState('networkidle')
      if (process.env.COLD_LOAD_SCREENSHOTS)
        await page.screenshot({
          path: `${process.env.COLD_LOAD_SCREENSHOTS}-${profile.name}-${run}.png`,
        })
      const metrics = await page.evaluate(() => {
        const resources = performance
          .getEntriesByType('resource')
          .filter((entry) => entry.name.includes('/static/'))
        return {
          heroBackground: getComputedStyle(document.querySelector('.hero')).backgroundImage,
          fcpMs: performance.getEntriesByName('first-contentful-paint')[0]?.startTime,
          lcpMs: window.coldLoadLcp,
          settledMs: performance.now(),
          staticBytes: resources.reduce((total, entry) => total + entry.encodedBodySize, 0),
          jsBytes: resources
            .filter((entry) => entry.name.endsWith('.js'))
            .reduce((total, entry) => total + entry.encodedBodySize, 0),
          cssBytes: resources
            .filter((entry) => entry.name.endsWith('.css'))
            .reduce((total, entry) => total + entry.encodedBodySize, 0),
          resources: resources.map((entry) => ({
            file: entry.name.split('/').pop(),
            bytes: entry.encodedBodySize,
          })),
        }
      })
      if (errors.length) throw new Error(errors.join('\n'))
      results.push({ profile: profile.name, run, ...metrics })
      await context.close()
    }
  }
  console.log(JSON.stringify({ browser: browser.version(), profiles, results }, null, 2))
} finally {
  await browser?.close()
  await new Promise((done) => server.close(done))
}
