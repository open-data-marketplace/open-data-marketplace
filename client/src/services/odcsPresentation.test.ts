import { describe, expect, it } from 'vitest'
import { odcsComparison, odcsYaml, record, schemaColumns } from './odcsPresentation'
import { contractYamlDiff } from './contractYamlDiff'
import { snapshot } from '../test/fixtures/ducRevision'

describe('ODCS snapshot presentation', () => {
  it('preserves scalar types, line breaks, unsafe keys and empty containers in readable YAML', () => {
    // Quoted scalar strings cannot become timestamps, YAML booleans or executable fragments on export.
    expect(
      odcsYaml({
        apiVersion: 'v3.2.0',
        enabled: true,
        nullable: null,
        count: 42,
        text: 'true\nWHERE a = 1; <script>',
        'unsafe: key': '2026-10-31',
        empty: [],
        object: {},
        properties: [{ name: 'email_address' }],
      }),
    ).toBe(
      'apiVersion: "v3.2.0"\nenabled: true\nnullable: null\ncount: 42\ntext: "true\\nWHERE a = 1; <script>"\n"unsafe: key": "2026-10-31"\nempty: []\nobject: {}\nproperties:\n  -\n    name: "email_address"\n',
    )
  })
  it('quotes scalar-looking keys and Unicode separators without changing document values', () => {
    // Marketplace extension keys are strings even when a YAML reader otherwise recognizes booleans or null.
    expect(
      odcsYaml({
        true: 'yes',
        null: 'no',
        off: 'on',
        text: 'first\u0085second\u2028third\u2029last',
        big: 1e21,
      }),
    ).toBe(
      '"true": "yes"\n"null": "no"\n"off": "on"\ntext: "first\\u0085second\\u2028third\\u2029last"\nbig: 1.0e+21\n',
    )
  })
  it('resolves columns through stable bindings and retains recorded classifications and physical types', () => {
    // Current catalogue names and array positions never substitute for the captured Asset mapping.
    const revision = snapshot()
    expect(schemaColumns(revision, revision.bindings![0])).toEqual([
      {
        id: 30,
        name: 'email_address',
        type: 'string',
        physicalType: 'VARCHAR(255)',
        description: 'Contact address',
        classification: 'CONFIDENTIAL',
      },
    ])
    expect(record(['not an object'])).toEqual({})
  })
  it('derives only absent legacy access from recorded policies without changing either artifact', () => {
    // Product/table precedence and masked columns match the server's effective-access allowlist.
    const base = snapshot()
    base.policies!.columns = [30, 31, 32, 33].map((id) => ({
      data_product_id: id === 33 ? 11 : 10,
      table_asset_id: id === 33 ? 21 : 20,
      column_asset_id: id,
      action: id === 32 ? 'exclude' : id === 31 ? 'mask' : 'include',
      reason: 'Reviewed scope',
    }))
    base.policies!.tables = [
      { data_product_id: 11, table_asset_id: 21, action: 'exclude', reason: 'Not needed' },
    ]
    base.odcs_document!.customProperties = [
      { vendor: 'marketplace', property: 'contractScope', value: { extension_version: 1 } },
    ]
    base.odcs_yaml = '# Original formatting\n' + odcsYaml(base.odcs_document!)
    const target = structuredClone(base)
    target.odcs_document!.customProperties = [
      {
        vendor: 'marketplace',
        property: 'contractScope',
        value: {
          extension_version: 1,
          effective_access: [
            { data_product_id: 10, table_asset_id: 20, column_asset_ids: [30, 31] },
          ],
        },
      },
    ]
    target.odcs_yaml = odcsYaml(target.odcs_document!)
    const original = JSON.stringify([base, target])
    const comparison = odcsComparison(base, target)
    expect(comparison).toMatchObject({ derived: true, unavailable: false })
    expect(comparison.baseText).toBe(comparison.targetText)
    expect(odcsComparison(target, base).baseText).toBe(comparison.targetText)
    expect(JSON.stringify([base, target])).toBe(original)
    // Real access changes remain visible rather than being erased by normalization.
    target.odcs_document!.customProperties = [
      {
        vendor: 'marketplace',
        property: 'contractScope',
        value: {
          extension_version: 1,
          effective_access: [{ data_product_id: 10, table_asset_id: 20, column_asset_ids: [31] }],
        },
      },
    ]
    const changed = odcsComparison(base, target)
    expect(contractYamlDiff(changed.baseText, changed.targetText)).toMatchObject({
      additions: 0,
      removals: 1,
    })
  })
  it('keeps exact YAML unless one complete recorded scope needs legacy access derivation', () => {
    // Missing JSON or policies never produce a success-shaped synthetic baseline.
    const base = snapshot()
    const target = snapshot()
    expect(odcsComparison(base, target)).toMatchObject({ derived: false, unavailable: false })
    base.odcs_document!.customProperties = [
      { vendor: 'marketplace', property: 'contractScope', value: {} },
    ]
    target.odcs_document!.customProperties = [
      { vendor: 'marketplace', property: 'contractScope', value: { effective_access: [] } },
    ]
    base.policies = null
    expect(odcsComparison(base, target)).toEqual({
      derived: false,
      unavailable: true,
      baseText: base.odcs_yaml,
      targetText: target.odcs_yaml,
    })
    base.odcs_document = null
    expect(odcsComparison(base, target).derived).toBe(false)
  })
})
