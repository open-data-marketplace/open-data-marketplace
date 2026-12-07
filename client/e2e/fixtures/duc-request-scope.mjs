// Give each requested Product its own two table identities and a confidential column to review.
export function requestScopeFixture(productIds) {
  const schema = []
  const bindings = []
  const columns = []
  for (const productId of productIds) {
    for (const index of [1, 2]) {
      const tableId = productId * 10 + index
      const name = `review_table_${tableId}`
      const objectId = `product-${productId}-table-${tableId}`
      const columnBindings = []
      const properties = []
      for (const [position, columnName] of ['customer_id', 'segment', 'date_of_birth'].entries()) {
        const id = tableId * 10 + position
        const classification = position === 2 ? 'CONFIDENTIAL' : 'INTERNAL'
        const propertyId = `column-${id}`
        columnBindings.push({
          column_asset_id: id,
          odcs_property_id: propertyId,
          classification_code: classification,
        })
        properties.push({ id: propertyId, name: columnName, logicalType: 'string' })
        columns.push({
          data_product_id: productId,
          table_asset_id: tableId,
          column_asset_id: id,
          action: 'include',
          reason: 'Requested by the consumer',
        })
      }
      bindings.push({
        data_product_id: productId,
        table_asset_id: tableId,
        odcs_object_id: objectId,
        canonical_location: `mysql://demo/customer/${name}`,
        classification_code: 'INTERNAL',
        columns: columnBindings,
      })
      schema.push({ id: objectId, name, physicalName: name, properties })
    }
  }
  return {
    fingerprint: 'a'.repeat(64),
    bindings,
    odcs_document: { schema },
    policies: { target: 'source_system', columns },
    masking_catalog: [
      { policy_id: 'redact', version: '1', output_type: 'string', parameter_schema: {} },
    ],
  }
}
