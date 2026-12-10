import { afterEach, expect, it, vi } from 'vitest'
import { assetCompatibilityIssues, getProductCompatibility } from './dataProductCompatibility'
import { compatibilityFixture } from '../components/data_product/compatibilityFixtures'

afterEach(() => {
  // Transport fixtures must never leak into another catalogue scenario.
  vi.unstubAllGlobals()
})

it('attributes an inferred missing column to its table and suppresses repeated containment and rename findings', () => {
  // Two source changes remain two affected memberships, not four low-level differences.
  const { assessment, snapshot } = compatibilityFixture()
  const issues = assetCompatibilityIssues(assessment, snapshot)
  expect([...issues.keys()]).toEqual([5, 7])
  expect(issues.get(5)).toEqual([
    {
      title: 'Column removed',
      summary: 'Missing column: postcode',
      subject: 'customer_address.postcode',
      expected: 'VARCHAR(10), nullable',
      observed: 'Column not found',
    },
  ])
  expect(issues.get(7)).toEqual([
    {
      title: 'Table renamed',
      summary: 'Table renamed: customer_profile → customer_master',
      subject: 'customer_profile',
      expected: 'customer_profile',
      observed: 'customer_master',
    },
  ])
})

it('keeps column-only projections distinct from implicit table membership', () => {
  // An explicitly published column must not color a parent that the Product never exposed.
  const { assessment, snapshot } = compatibilityFixture()
  snapshot.elements = {
    'out//5/6': {
      asset_id: 6,
      kind: 'column',
      parent: 'address',
      catalog_name: 'postcode',
      attributes: { native_type: 'VARCHAR(10)', nullable: true },
    },
  }
  snapshot.inferred_elements = []
  expect([...assetCompatibilityIssues(assessment, snapshot).keys()]).toEqual([6])
})

it('does not present additive or unknown evidence as a broken Asset', () => {
  // Only the server's breaking classifications justify red row emphasis.
  const { assessment, snapshot } = compatibilityFixture()
  assessment.sources[0].findings = assessment.sources[0].findings.map((finding) => ({
    ...finding,
    category: 'unknown',
  }))
  expect(assetCompatibilityIssues(assessment, snapshot).size).toBe(0)
})

it('explains scalar type changes using the immutable parent and column names', () => {
  // A fact-level pointer still identifies the exact table promised by the release.
  const { assessment, snapshot } = compatibilityFixture()
  assessment.sources[0].findings = [
    {
      code: 'TYPE_CHANGED',
      path: '/elements/out~1~15~16/metadata/native_type',
      category: 'breaking',
      scope: 'catalog_evidence',
      before: 'VARCHAR(10)',
      after: 'BIGINT',
    },
  ]
  expect(assetCompatibilityIssues(assessment, snapshot).get(5)?.[0]).toMatchObject({
    title: 'Column type changed',
    subject: 'customer_address.postcode',
    expected: 'VARCHAR(10)',
    observed: 'BIGINT',
  })
})

it('attributes changed relationships between inferred columns to both explicit tables', () => {
  // Column-level relationship evidence must not disappear merely because only tables are Product memberships.
  const { assessment, snapshot } = compatibilityFixture()
  snapshot.elements = {
    ...(snapshot.elements as Record<string, import('./generated/json_value').JsonValue>),
    'out//7/8': { asset_id: 8, kind: 'column', parent: 'profile', catalog_name: 'id' },
  }
  snapshot.inferred_elements = ['out//5/6', 'out//7/8']
  assessment.sources[0].findings = [
    {
      code: 'RELATIONSHIP_REMOVED',
      path: '/relationships/references',
      category: 'breaking',
      scope: 'catalog_evidence',
      before: { type: 'references', source_asset_id: 6, target_asset_id: 8 },
      after: null,
    },
  ]
  const issues = assetCompatibilityIssues(assessment, snapshot)
  expect([...issues.keys()]).toEqual([5, 7])
  expect(issues.get(5)?.[0]).toMatchObject({
    title: 'Relationship removed',
    subject: 'customer_address.postcode → customer_profile.id',
  })
})

it('explains an unexpected required column on its existing table', () => {
  // A newly scanned mandatory field can break a table without becoming a curated Product membership.
  const { assessment, snapshot } = compatibilityFixture()
  assessment.sources[0].findings = [
    {
      code: 'COLUMN_ADDED',
      path: '/elements/out~1~15~19',
      category: 'breaking',
      scope: 'catalog_evidence',
      before: null,
      after: {
        asset_id: 9,
        kind: 'column',
        parent: 'address',
        catalog_name: 'mandatory',
        metadata: { native_type: 'BIGINT', nullable: false },
      },
    },
  ]
  expect(assetCompatibilityIssues(assessment, snapshot).get(5)?.[0]).toMatchObject({
    title: 'Required column added',
    subject: 'customer_address.mandatory',
    observed: 'BIGINT, required',
  })
})

it('labels findings retained during incomplete recovery verification', () => {
  // A last-confirmed violation must not look like a fresh, exhaustive scan observation.
  const { assessment, snapshot } = compatibilityFixture()
  assessment.sources[0].warnings = [
    {
      code: 'SCAN_COMPATIBILITY_UNKNOWN',
      path: '/',
      message: 'Earlier breaking findings remain until recovery is fully verified',
    },
  ]
  expect(assetCompatibilityIssues(assessment, snapshot).get(5)?.[0]?.evidenceNote).toContain(
    'incomplete',
  )
})

it('rejects a changed baseline before retrieving or displaying a different version snapshot', async () => {
  // A concurrent publication cannot attach old red findings to the new version's Assets.
  const { assessment } = compatibilityFixture()
  const fetch = vi.fn(async () => Response.json({ ...assessment, version: '1.1.0' }))
  vi.stubGlobal('fetch', fetch)
  await expect(getProductCompatibility(30, '1.0.0')).rejects.toThrow('published version changed')
  expect(fetch).toHaveBeenCalledTimes(1)
})

it('clears row issues after the server verifies recovery', async () => {
  // Recovery needs no historical snapshot download and leaves no stale affected rows.
  const { assessment } = compatibilityFixture()
  const fetch = vi.fn(async () =>
    Response.json({ ...assessment, status: 'compatible', sources: [] }),
  )
  vi.stubGlobal('fetch', fetch)
  const result = await getProductCompatibility(30, '1.0.0')
  expect(result.assessment.status).toBe('compatible')
  expect(result.issues.size).toBe(0)
  expect(fetch).toHaveBeenCalledTimes(1)
})

it.each([
  ['OKF_BUNDLE_UNAVAILABLE', 'OKF bundle unavailable'],
  ['OKF_BUNDLE_MARKERS_MISSING', 'OKF bundle markers missing'],
])('describes the affected bundle for %s', (code, title) => {
  const { assessment, snapshot } = compatibilityFixture()
  const locator = 'unity_catalog://demo/banking/delivery/:volume:knowledge/loan-renewal'
  snapshot.elements = {
    'catalog/loan-renewal': {
      asset_id: 21,
      kind: 'directory',
      catalog_name: 'loan-renewal',
      qualified_name: locator,
    },
  }
  snapshot.inferred_elements = []
  assessment.sources[0].findings = [
    {
      code,
      path: '/elements/catalog~1loan-renewal',
      category: 'breaking',
      scope: 'catalog_evidence',
      before: locator,
    },
  ]
  expect(assetCompatibilityIssues(assessment, snapshot).get(21)?.[0]).toMatchObject({
    title,
    subject: 'loan-renewal',
  })
})
