import { odcsYaml } from '../../src/services/odcsPresentation.ts'
// Deterministic browser projections mirror the server's two-owner, five-table, forty-column acceptance fixture.
export async function setupOdcs(page, options = {}) {
  const user = (id) => ({
    id,
    username: `user${id}`,
    firstname: id === 1 ? 'Emma' : id === 2 ? 'Thomas' : 'Alex',
    lastname: id === 1 ? 'van Dijk' : id === 2 ? 'Bakker' : 'Consumer',
    email: `user${id}@example.test`,
    role: id === 99 ? 'admin' : 'guest',
    is_disabled: false,
    roles_and_responsibilities: [],
  })
  let actor = options.actor ?? 1
  let decision = ['pending', 'pending']
  const decisionActors = [null, null]
  let snapshots = []
  const posted = []
  const productNames = ['Customer Profile Data Product', 'Claims Analytics']
  const tableNames = [
    'customer_profile',
    'customer_contact',
    'claim',
    'claim_line',
    'claim_payment',
  ]
  const counts = [12, 10, 6, 6, 6]
  let columnId = 100
  const bindings = tableNames.map((name, index) => ({
    data_product_id: index < 2 ? 10 : 11,
    table_asset_id: 20 + index,
    odcs_object_id: `table-${20 + index}`,
    canonical_location: `unity_catalog://source-${index < 2 ? 'customer' : 'claims'}/prod/${index < 2 ? 'customer' : 'claims'}/${name}`,
    classification_code: index < 2 ? 'CONFIDENTIAL' : 'INTERNAL',
    columns: Array.from({ length: counts[index] }, () => ({
      column_asset_id: columnId++,
      odcs_property_id: `column-${columnId - 1}`,
      classification_code: index < 2 ? 'CONFIDENTIAL' : 'INTERNAL',
    })),
  }))
  const schema = bindings.map((binding, index) => ({
    id: binding.odcs_object_id,
    name: tableNames[index],
    physicalName: tableNames[index],
    physicalType: 'table',
    description: [
      'Customer master data',
      'Contact and communication details',
      'Claims header data',
      'Claims line items',
      'Claim payment information',
    ][index],
    properties: binding.columns.map((column, i) => ({
      id: column.odcs_property_id,
      name:
        index === 0
          ? [
              'customer_id',
              'first_name',
              'last_name',
              'date_of_birth',
              'gender',
              'email_address',
              'country_code',
              'account_status',
              'customer_segment',
              'created_at',
              'updated_at',
              'customer_reference',
            ][i]
          : `${tableNames[index]}_${i + 1}`,
      logicalType: index === 0 && i === 3 ? 'date' : 'string',
      physicalType: index === 0 && i === 3 ? 'DATE' : 'VARCHAR(255)',
      description: '',
      required: i === 0,
    })),
  }))
  let policies = {
    target: 'source_system',
    columns: bindings.flatMap((table) =>
      table.columns.map((column) => ({
        data_product_id: table.data_product_id,
        table_asset_id: table.table_asset_id,
        column_asset_id: column.column_asset_id,
        action: 'include',
        masking_policy_id: null,
        masking_policy_version: null,
        expected_output_type: null,
        parameters: {},
        reason: 'Consumer request',
      })),
    ),
    row_filters: [],
    product_conditions: [],
    shared_conditions: [],
  }
  function append(type, summary) {
    const id = snapshots.length + 1
    const document = {
      apiVersion: 'v3.2.0',
      kind: 'DataContract',
      id: 'urn:marketplace:duc:42',
      name: 'Customer Profile and Claims Analytics',
      version: String(id),
      status: decision.every((value) => value === 'approved') ? 'active' : 'proposed',
      schema,
      customProperties: [
        {
          vendor: 'marketplace',
          property: 'contractScope',
          value: {
            policies: structuredClone(policies),
            filter_previews: policies.row_filters.map((row) => ({
              filter_id: row.filter_id,
              data_product_id: row.data_product_id,
              table_asset_id: row.table_asset_id,
              where_preview: 'WHERE (`country_code` = :p0)',
              parameters: { p0: 'NL' },
            })),
          },
        },
      ],
    }
    snapshots.push({
      id,
      revision_number: id,
      parent_revision_id: id > 1 ? id - 1 : null,
      revision_type: type,
      revision_status: decision.every((value) => value === 'approved') ? 'approved' : 'committed',
      author: { user_id: type === 'requested' ? 3 : actor, agent_id: null },
      created_at: `2026-10-31T${String(9 + id).padStart(2, '0')}:00:00Z`,
      submitted_at: '2026-10-31T09:00:00Z',
      approved_at: decision.every((value) => value === 'approved') ? '2026-10-31T15:00:00Z' : null,
      validation_status: 'valid',
      is_current: true,
      is_effective: decision.every((value) => value === 'approved'),
      change_summary: summary,
      content_hash: String(id).repeat(64).slice(0, 64),
      odcs_api_version: 'v3.2.0',
      product_changes: [],
      comparison_complete: true,
      committed_changes: type === 'addendum' ? [{ data_product_id: actor === 1 ? 10 : 11 }] : [],
      odcs_document: document,
      odcs_yaml: odcsYaml(document),
      policies: structuredClone(policies),
      bindings,
    })
  }
  append('requested', 'Initial consumer request · 2 Data Products, 5 tables, 40 columns')
  const contract = () => ({
    id: 42,
    current_revision_id: options.historical ? null : snapshots.length,
    effective_revision_id: decision.every((value) => value === 'approved')
      ? snapshots.length
      : null,
    implemented_revision_id: null,
    status: decision.some((value) => value === 'rejected')
      ? 'rejected'
      : decision.every((value) => value === 'approved')
        ? 'approved'
        : 'proposed',
    use_case_id: 12,
    use_case_activity: {
      id: 51,
      name: 'Validate source data',
      description: 'Check published inputs',
    },
    use_case: {
      id: 12,
      name: 'Customer Retention Insights',
      description: 'Identify customers at risk of leaving and improve retention.',
      domain_id: 1,
      use_case_owner_id: 3,
      type: 'offensive',
      status: 'active',
    },
    purpose: 'Analyze customer churn to prioritize retention outreach.',
    justification:
      'Retention analysts need customer profile attributes for the existing retention use case.',
    start_date: '2026-11-01',
    end_date: null,
    created_at: '2026-10-31T09:00:00Z',
    updated_at: '2026-10-31T09:00:00Z',
    requested_by_user_id: 3,
    requested_by: user(3),
    approval_summary: {
      total: 2,
      pending: decision.filter((value) => value === 'pending').length,
      approved: decision.filter((value) => value === 'approved').length,
      rejected: decision.filter((value) => value === 'rejected').length,
    },
    data_products: [10, 11].map((id, index) => ({
      id,
      data_use_contract_id: 42,
      data_product_id: id,
      data_product_owner_id: index + 1,
      data_product_owner: user(index + 1),
      can_edit_scope:
        !options.historical &&
        !options.unauthorized &&
        (actor === index + 1 || actor === 99) &&
        decision[index] === 'pending',
      can_admin_approve: actor === 99 && decision[index] === 'pending',
      can_review:
        !options.historical &&
        !options.unauthorized &&
        actor === index + 1 &&
        decision[index] === 'pending',
      data_product: {
        id,
        name: productNames[index],
        definition: index
          ? 'Curated claims data for analytical use cases and customer insights.'
          : 'Provides a governed and reusable representation of customers, parties, and customer attributes.',
        domain_id: index + 1,
        data_product_owner_id: 99,
        type: 'subject-oriented',
        icon: 'database',
        update_frequency: 'daily',
        certification_status: false,
      },
      domain: { id: index + 1, name: index ? 'Claims' : 'Customer' },
      approval_status: decision[index],
      approval_comment: null,
      approved_or_rejected_at: decision[index] === 'approved' ? '2026-10-31T15:00:00Z' : null,
      decision_actor_user_id: decisionActors[index],
      decision_actor: decisionActors[index] ? user(decisionActors[index]) : null,
      is_admin_override: decisionActors[index] === 99,
      created_at: '2026-10-31T09:00:00Z',
      updated_at: '2026-10-31T09:00:00Z',
    })),
  })
  await page.route('**/api/**', async (route) => {
    const url = new URL(route.request().url())
    const path = url.pathname.replace('/api', '')
    let body = []
    if (path === '/config/public')
      body = { access_mode: 'private', authentication_enabled: true, registration_enabled: true }
    else if (path === '/auth/session') body = user(actor)
    else if (path === '/domains')
      body = [
        { id: 1, name: 'Customer' },
        { id: 2, name: 'Claims' },
      ]
    else if (path.endsWith('/summary'))
      body = { open: 0, completed: 0, pending: 0, approved: 0, rejected: 0, completed_by_me: 0 }
    else if (path === '/data-use-contracts/42') {
      if (options.error)
        return route.fulfill({ status: 503, json: { detail: 'Contract temporarily unavailable' } })
      body = contract()
    } else if (path.endsWith('/revisions/current')) body = snapshots[snapshots.length - 1]
    else if (path.endsWith('/revisions/compare')) {
      const before = snapshots[Number(url.searchParams.get('from_revision_id')) - 1]
      const after = snapshots[Number(url.searchParams.get('to_revision_id')) - 1]
      body = {
        from_revision_id: before.id,
        to_revision_id: after.id,
        complete: true,
        products: [10, 11].map((id) => ({
          data_product_id: id,
          changes: [],
          tables: bindings
            .filter((table) => table.data_product_id === id)
            .map((table) => ({
              table_asset_id: table.table_asset_id,
              changes: (() => {
                const oldFilters = before.policies.row_filters.filter(
                  (row) => row.table_asset_id === table.table_asset_id,
                )
                const newFilters = after.policies.row_filters.filter(
                  (row) => row.table_asset_id === table.table_asset_id,
                )
                return [
                  ...new Set([...oldFilters, ...newFilters].map((row) => row.filter_id)),
                ].flatMap((id) => {
                  const oldValue = oldFilters.find((row) => row.filter_id === id) ?? null
                  const newValue = newFilters.find((row) => row.filter_id === id) ?? null
                  return JSON.stringify(oldValue) === JSON.stringify(newValue)
                    ? []
                    : [
                        {
                          change_type: !oldValue
                            ? 'row_filter_added'
                            : !newValue
                              ? 'row_filter_removed'
                              : 'row_filter_modified',
                          field: `row_filters/${id}`,
                          before: oldValue,
                          after: newValue,
                          actor: after.author,
                          reason: newValue?.reason ?? after.change_summary,
                        },
                      ]
                })
              })(),
              columns: table.columns.flatMap((column) => {
                const oldPolicy = before.policies.columns.find(
                  (item) => item.column_asset_id === column.column_asset_id,
                )
                const newPolicy = after.policies.columns.find(
                  (item) => item.column_asset_id === column.column_asset_id,
                )
                return JSON.stringify({ ...oldPolicy, reason: '' }) ===
                  JSON.stringify({ ...newPolicy, reason: '' })
                  ? []
                  : [
                      {
                        column_asset_id: column.column_asset_id,
                        changes: [
                          {
                            change_type: `${oldPolicy.action}_to_${newPolicy.action}`,
                            field: 'access_policy',
                            before: oldPolicy,
                            after: newPolicy,
                            actor: after.author,
                            reason: newPolicy.reason,
                          },
                        ],
                      },
                    ]
              }),
            })),
        })),
        shared_changes: [],
        limitations: [],
      }
    } else if (/\/revisions\/\d+$/.test(path)) body = snapshots[Number(path.split('/').pop()) - 1]
    else if (path.endsWith('/revisions'))
      body = {
        items: [...snapshots]
          .reverse()
          .slice(
            Number(url.searchParams.get('offset') ?? 0),
            Number(url.searchParams.get('offset') ?? 0) + 25,
          )
          .map((item) => ({ ...item, is_current: item.id === snapshots.length })),
        total: snapshots.length,
        offset: 0,
        limit: 25,
      }
    else if (path.endsWith('/approval-scope')) {
      if (options.unauthorized)
        return route.fulfill({
          status: 403,
          json: { detail: 'Only the assigned approval owner can decide' },
        })
      body = {
        revision_id: snapshots.length,
        data_product_id: Number(path.split('/data-products/')[1].split('/')[0]),
        scope_hash: 'a'.repeat(64),
      }
    } else if (path.endsWith('/masking-catalog'))
      body = [
        {
          policy_id: 'redact',
          version: '1',
          output_type: 'string',
          parameter_schema: { replacement: 'string' },
        },
      ]
    else if (path.endsWith('/access-policies/validate')) {
      if (options.invalid)
        return route.fulfill({
          status: 422,
          json: { detail: 'A typed value is required for the selected column' },
        })
      body = {
        valid: true,
        official_status: 'not_run',
        marketplace_status: 'valid',
        previews: route
          .request()
          .postDataJSON()
          .policies.row_filters.map((row) => ({
            filter_id: row.filter_id,
            data_product_id: row.data_product_id,
            table_asset_id: row.table_asset_id,
            where_preview: 'WHERE (`country_code` = :p0)',
            parameters: { p0: 'NL' },
          })),
      }
    } else if (path.endsWith('/addendums')) {
      if (options.conflict)
        return route.fulfill({ status: 409, json: { detail: 'Stale current revision' } })
      const data = route.request().postDataJSON()
      if (data.expected_revision_id !== snapshots.length)
        return route.fulfill({ status: 409, json: { detail: 'Stale current revision' } })
      posted.push(data)
      policies = data.policies
      append('addendum', data.reason)
      body = snapshots[snapshots.length - 1]
    } else if (
      path.endsWith('/approve') ||
      path.endsWith('/reject') ||
      path.endsWith('/admin-approve')
    ) {
      const data = route.request().postDataJSON()
      if (options.conflict || data.expected_revision_id !== snapshots.length)
        return route.fulfill({ status: 409, json: { detail: 'Stale current revision' } })
      posted.push(data)
      if (data.policies) policies = data.policies
      // Decision attribution follows the requested Product, including explicit administrator overrides.
      const index = Number(path.split('/data-products/')[1].split('/')[0]) - 10
      decision[index] = path.endsWith('/reject') ? 'rejected' : 'approved'
      decisionActors[index] = actor
      append(
        path.endsWith('/reject') ? 'rejection' : 'approval',
        `${user(actor).firstname} ${path.endsWith('/reject') ? 'rejected' : 'approved'} assigned Product`,
      )
      body = contract()
    }
    await route.fulfill({ json: body })
  })
  return {
    posted,
    setActor: (value) => {
      actor = value
    },
    snapshots,
    contract,
    otherOwnerAddendum: () => {
      // Another authenticated owner commits independently while this browser retains its original actor.
      const originalActor = actor
      actor = 2
      policies = structuredClone(policies)
      const column = policies.columns.find((item) => item.data_product_id === 11)
      column.action = 'exclude'
      column.reason = 'Independent owner restriction'
      append('addendum', 'Other owner committed an independent Product change')
      actor = originalActor
    },
    approveAll: () => {
      decision = ['approved', 'approved']
    },
  }
}
