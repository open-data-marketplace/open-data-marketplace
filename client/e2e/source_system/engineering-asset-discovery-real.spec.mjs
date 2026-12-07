import { expect, test } from '@playwright/test'
import { readFileSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'

// This follow-up reads the live lifecycle fixture with a cookie-free, untraced application context.
const manifest = process.env.ENGINEERING_LIFECYCLE_MANIFEST
const secretFile = process.env.ENGINEERING_TOKEN_FIXTURE
const f = manifest ? JSON.parse(readFileSync(manifest, 'utf8')) : null
test.skip(!f || !secretFile, 'Requires completed live lifecycle and private token fixture.')
test('application Asset discovery filters, allocation, privacy and direct membership', async ({
  playwright,
}) => {
  const credentials = JSON.parse(readFileSync(secretFile, 'utf8'))
  const context = await playwright.request.newContext({
    baseURL: f.base_url,
    extraHTTPHeaders: { Authorization: `Bearer ${credentials.primary.token}` },
  })
  const evidence = [],
    outcome = { status: 'NOT RUN', checks: [] }
  async function get(path, expected = 200) {
    // Retain safe endpoint/body evidence, never the credential header or complete token.
    const r = await context.get(`/api${path}`)
    const body = await r.json()
    evidence.push({
      timestamp: new Date().toISOString(),
      method: 'GET',
      endpoint: path,
      expected,
      status: r.status(),
      response: body,
    })
    expect(r.status(), path).toBe(expected)
    return body
  }
  try {
    const product = await get(`/application/data-products/${f.product_id}`)
    const scopes = await get('/application/scan-scope')
    const catalog = scopes.items.find((item) => item.catalog_name === f.catalog)
    const qualified = `unity_catalog://unity_catalog/${f.catalog}/${f.schema}/${f.minor_table}`
    const filtered = await get(
      `/application/assets?source_system_id=${f.source_id}&catalog_id=${catalog.catalog_id}&asset_type=table&qualified_name=${encodeURIComponent(qualified)}`,
    )
    expect(filtered.domain_id).toBe(7)
    expect(filtered.total).toBe(1)
    const table = filtered.items[0]
    expect(table.effective_domain_id).toBe(7)
    expect(table.asset_type).toBe('table')
    expect(table.family_claimed).toBe(true)
    expect(table.claimed_family_public_id).toBe(product.family_public_id)
    expect(table.products_total).toBeGreaterThanOrEqual(2)
    expect(table.products.map((p) => p.id)).toEqual(
      expect.arrayContaining([f.product_id, f.next_major_id]),
    )
    expect(table.available_for_new_product).toBe(false)
    expect(table.parents_total).toBeGreaterThan(0)
    expect(table.parents.every((p) => p.asset_type === 'schema')).toBe(true)
    outcome.checks.push(
      'Exact Qualified Name, source, catalog, Table type, domain, family claim, direct Product membership, successor reuse and parents: PASS',
    )
    const detail = await get(`/application/assets/${table.id}`)
    expect(detail).toEqual(table)
    const assigned = await get(
      `/application/assets?qualified_name=${encodeURIComponent(qualified)}&product_usage=assigned`,
    )
    const unassigned = await get(
      `/application/assets?qualified_name=${encodeURIComponent(qualified)}&product_usage=unassigned`,
    )
    expect(assigned.total).toBe(1)
    expect(unassigned.total).toBe(0)
    const children = await get(
      `/application/assets?parent_asset_id=${table.id}&asset_type=column&limit=100`,
    )
    expect(children.total).toBe(f.columns.length)
    expect(children.items.every((c) => c.products_total === 0)).toBe(true)
    expect(children.items.every((c) => !c.programmatic_publication_eligible)).toBe(true)
    outcome.checks.push(
      'Allocation filters and Column containment do not imply Product membership: PASS',
    )
    const searchable = await get(
      `/application/assets?search=${f.minor_table}&asset_type=table&limit=100`,
    )
    expect(searchable.items.some((c) => c.id === table.id)).toBe(true)
    const all = []
    for (let offset = 0; ; offset += 100) {
      const page = await get(
        `/application/assets?source_system_id=${f.source_id}&catalog_id=${catalog.catalog_id}&limit=100&offset=${offset}`,
      )
      all.push(...page.items)
      if (all.length >= page.total) break
    }
    expect(new Set(all.map((a) => a.id)).size).toBe(all.length)
    expect(all.every((a) => a.effective_domain_id === 7)).toBe(true)
    const protectedKeys = [
      'metadata_json',
      'connection',
      'password',
      'token',
      'internal_error',
      'authorization_inputs',
    ]
    for (const asset of all) for (const key of protectedKeys) expect(asset).not.toHaveProperty(key)
    const finance = f.own_assets.find((a) => a.domain_id === 2 && a.asset_type_code === 'table')
    await get(`/application/assets/${finance.id}`, 404)
    await get('/application/assets/2147483647', 404)
    await get('/application/assets?limit=101', 422)
    await get('/application/assets?domain_id=2', 422)
    const foreign = await get(
      `/application/assets?qualified_name=${encodeURIComponent(finance.qualified_name)}`,
    )
    expect(foreign.total).toBe(0)
    outcome.checks.push(
      `Complete Banking catalog pagination (${all.length} unique Assets), safe response fields, foreign-domain non-disclosure and invalid filter errors: PASS`,
    )
    outcome.status = 'PASS'
  } catch (error) {
    outcome.status = 'FAIL'
    outcome.error = error.message
    throw error
  } finally {
    // Only sanitized bodies enter the evidence directory; APIRequestContext is never traced.
    writeFileSync(
      join(f.artifact_dir, 'api/asset-discovery-supplement.json'),
      JSON.stringify(evidence, null, 2),
    )
    writeFileSync(
      join(f.artifact_dir, 'comparisons/asset-discovery-supplement.json'),
      JSON.stringify(outcome, null, 2),
    )
    await context.dispose()
  }
})
