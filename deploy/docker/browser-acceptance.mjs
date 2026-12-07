import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { createRequire } from 'node:module'
import { connect, createServer } from 'node:net'
import { once } from 'node:events'

const require = createRequire('/browser/node_modules/package.json')
const { chromium } = require('playwright')
const origin = new URL(process.env.ODM_TEST_ORIGIN)
const credentials = JSON.parse(await readFile('/fixture/login.json', 'utf8'))
const glossary = Number(process.env.ODM_TEST_GLOSSARY)
const parent = Number(process.env.ODM_TEST_PARENT)

// Preserve the actual public authority through the proxy while keeping browser traffic isolated.
const relay = createServer((client) => {
  const upstream = connect(8443, 'proxy')
  client.on('error', () => upstream.destroy())
  upstream.on('error', () => client.destroy())
  client.pipe(upstream).pipe(client)
})
relay.listen(Number(origin.port), '127.0.0.1')
await once(relay, 'listening')
const browser = await chromium.launch({
  args: [`--host-resolver-rules=MAP ${origin.hostname} 127.0.0.1`],
})
try {
  const context = await browser.newContext()
  const page = await context.newPage()
  const staticResponses = []
  page.on('response', (response) => {
    if (new URL(response.url()).pathname.startsWith('/static/')) staticResponses.push(response.status())
  })
  await page.goto(`${origin.origin}/#business-terms/${parent}`)
  await page.locator('#username').fill(credentials.username)
  await page.locator('#password').fill(credentials.password)
  const login = page.waitForResponse((response) =>
    new URL(response.url()).pathname === '/api/auth/login' && response.request().method() === 'POST',
  )
  await page.getByRole('button', { name: 'Sign in', exact: true }).click()
  assert.equal((await login).status(), 200)
  await page.locator('.profile-menu summary').waitFor()
  const cookies = await context.cookies()
  assert(cookies.some((cookie) =>
    cookie.name === 'marketplace_session' && cookie.secure && cookie.httpOnly && cookie.sameSite === 'Lax',
  ))
  assert(staticResponses.some((status) => status === 200), 'Expected served application assets')

  const child = await page.evaluate(async ({ glossary, parent }) => {
    const me = await fetch('/api/auth/me')
    const user = await me.json()
    const result = await fetch('/api/business-terms', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        name: 'Browser acceptance term',
        definition: 'Created from a same-origin browser request',
        glossary_id: glossary,
        parent_id: parent,
        business_term_owner_id: user.id,
      }),
    })
    if (result.status !== 201) throw new Error(`Browser write returned ${result.status}`)
    return result.json()
  }, { glossary, parent })
  assert.equal(child.parent_id, parent)
  await page.goto(`${origin.origin}/#business-terms/${child.id}`)
  await page.getByText('Browser acceptance term', { exact: true }).first().waitFor()
  await page.reload()
  await page.getByText('Browser acceptance term', { exact: true }).first().waitFor()

  await page.locator('.profile-menu summary').click()
  const logout = page.waitForResponse((response) => new URL(response.url()).pathname === '/api/auth/logout')
  await page.getByRole('button', { name: 'Log out', exact: true }).click()
  assert.equal((await logout).status(), 204)
  assert.equal(await page.evaluate(async () => (await fetch('/api/auth/me')).status), 401)
  console.log(JSON.stringify({ term_id: child.id, parent_id: parent }))
} finally {
  await browser.close()
  relay.close()
}
