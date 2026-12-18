import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import OwnerScopeReview from './OwnerScopeReview.vue'
import OwnerPredicateEditor from './OwnerPredicateEditor.vue'
import { resolveActionDecision } from '../../composables/useActionConfirmation'

enableAutoUnmount(afterEach)
afterEach(() => vi.unstubAllGlobals())

function setup(fail = false, consumerExcluded = false, sharedColumn = false) {
  // Stable IDs and native types reproduce an owner review without weakening backend validation tests.
  let id = 1
  let policies = {
    target: 'source_system',
    ...(consumerExcluded
      ? {
          tables: [
            {
              data_product_id: 10,
              table_asset_id: 20,
              action: 'exclude',
              reason: 'Requester data minimization',
            },
          ],
        }
      : {}),
    columns: [
      ...(sharedColumn
        ? [
            {
              data_product_id: 11,
              table_asset_id: 20,
              column_asset_id: 30,
              action: 'exclude',
              reason: 'Unrelated',
            },
          ]
        : []),
      {
        data_product_id: 10,
        table_asset_id: 20,
        column_asset_id: 30,
        action: 'include',
        masking_policy_id: null,
        masking_policy_version: null,
        parameters: {},
        expected_output_type: null,
        reason: 'Requested',
      },
    ],
    row_filters: [],
    product_conditions: [],
    shared_conditions: [],
  }
  const posts: Record<string, unknown>[] = []
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string, options?: RequestInit) => {
      if (url.includes('/access-policies/validate'))
        return Response.json({ valid: true, previews: [] })
      if (url.includes('approval-scope'))
        return Response.json({ revision_id: id, data_product_id: 10, scope_hash: 'a'.repeat(64) })
      if (url.includes('masking-catalog'))
        return Response.json([
          { policy_id: 'redact', version: '1', output_type: 'string', parameter_schema: {} },
        ])
      if (url.endsWith('/approve')) {
        if (fail) return Response.json({ detail: 'Stale current revision' }, { status: 409 })
        const body = JSON.parse(String(options?.body))
        posts.push(body)
        policies = body.policies ?? policies
        id = 2
      }
      return Response.json({
        id,
        revision_number: id,
        revision_status: 'committed',
        policies,
        bindings: [
          {
            data_product_id: 10,
            table_asset_id: 20,
            odcs_object_id: 'table-20',
            canonical_location: 'unity_catalog://source/prod/customer/profile',
            columns: [{ column_asset_id: 30, odcs_property_id: 'column-30' }],
          },
        ],
        odcs_document: {
          schema: [
            {
              id: 'table-20',
              properties: [{ id: 'column-30', name: 'email_address', logicalType: 'string' }],
            },
          ],
        },
      })
    }),
  )
  return posts
}

describe('Owner ODCS scope review', () => {
  it("prefills the requester's saved table exclusion as the owner's starting scope", async () => {
    // A Revision 1 decision is displayed immediately and does not count as a local owner change.
    const posts = setup(false, true)
    const wrapper = mount(OwnerScopeReview, { props: { contractId: 1, productId: 10 } })
    await flushPromises()
    expect(wrapper.get<HTMLSelectElement>('.table-access select').element.value).toBe('exclude')
    expect(wrapper.text()).toContain('Table excluded')
    expect(wrapper.text()).toContain('0 unsaved modifications')
    expect(posts).toEqual([])
  })

  it('saves table restrictions and motivation with approval, without an addendum request', async () => {
    // Local table decisions become a permanent addendum only when the owner approves usage.
    const posts = setup()
    const wrapper = mount(OwnerScopeReview, { props: { contractId: 1, productId: 10 } })
    await flushPromises()
    await wrapper.get('.table-access select').setValue('exclude')
    expect(wrapper.emitted('ready')?.slice(-1)[0]?.[0]).toBeNull()
    expect(
      wrapper.get<HTMLSelectElement>('select[aria-label="email_address access"]').element.value,
    ).toBe('include')
    expect(wrapper.text()).toContain('1 unsaved modifications')
    await wrapper.get('textarea[name="addendum-reason"]').setValue('This table is unnecessary')
    expect(posts).toEqual([])
    expect(wrapper.findAll('button').some((button) => button.text() === 'Save addendum')).toBe(
      false,
    )
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Approve usage')!
      .trigger('click')
    await flushPromises()
    resolveActionDecision(true)
    await flushPromises()
    expect(posts[0]).toMatchObject({
      expected_revision_id: 1,
      approved_scope_hash: 'a'.repeat(64),
      addendum_reason: 'This table is unnecessary',
      policies: {
        tables: [{ table_asset_id: 20, action: 'exclude', reason: 'This table is unnecessary' }],
        columns: [{ column_asset_id: 30, action: 'include' }],
      },
    })
    expect(wrapper.get<HTMLSelectElement>('.table-access select').element.value).toBe('exclude')
    expect(wrapper.emitted('ready')?.slice(-1)[0]?.[0]).toMatchObject({ revision_id: 2 })
    await wrapper.get('.table-access select').setValue('include')
    await wrapper.get('textarea[name="addendum-reason"]').setValue('')
    expect(wrapper.emitted('ready')?.slice(-1)[0]?.[0]).toBeNull()
    expect(
      wrapper.get<HTMLSelectElement>('select[aria-label="email_address access"]').element.value,
    ).toBe('include')
    await wrapper.get('.table-access select').setValue('exclude')
    expect(wrapper.emitted('ready')?.slice(-1)[0]?.[0]).toMatchObject({ revision_id: 2 })
  })
  it('clears changes on revert and leaves another product with the same column ID intact', async () => {
    // Only the assigned product can receive the approval reason.
    setup(false, false, true)
    const wrapper = mount(OwnerScopeReview, { props: { contractId: 1, productId: 10 } })
    await flushPromises()
    const access = wrapper.get('select[aria-label="email_address access"]')
    await access.setValue('exclude')
    expect(wrapper.text()).toContain('1 unsaved modifications')
    await access.setValue('include')
    expect(wrapper.text()).toContain('0 unsaved modifications')
    await access.setValue('exclude')
    await wrapper.findAll('textarea')[1].setValue('Limit data')
    expect(wrapper.vm.approvalFields().policies?.columns?.map((item) => item.reason)).toEqual([
      'Unrelated',
      'Limit data',
    ])
  })

  it('requires motivation for changes and makes validation optional and read-only', async () => {
    // Validation previews do not save policies or require a second save before approving.
    const posts = setup()
    const wrapper = mount(OwnerScopeReview, { props: { contractId: 1, productId: 10 } })
    await flushPromises()
    expect(wrapper.emitted('ready')?.slice(-1)[0]?.[0]).toEqual({
      revision_id: 1,
      data_product_id: 10,
      scope_hash: 'a'.repeat(64),
    })
    await wrapper.get('select[aria-label="email_address access"]').setValue('exclude')
    expect(wrapper.emitted('ready')?.slice(-1)[0]?.[0]).toBeNull()
    expect(
      wrapper
        .findAll('button')
        .find((button) => button.text() === 'Approve usage')
        ?.attributes('disabled'),
    ).toBeDefined()
    await wrapper.findAll('textarea')[1].setValue('Minimize sensitive data')
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Validate policies')!
      .trigger('click')
    await flushPromises()
    expect(posts).toEqual([])
    expect(wrapper.text()).toContain('Approve usage to save')
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Approve usage')!
      .trigger('click')
    await flushPromises()
    resolveActionDecision(true)
    await flushPromises()
    expect(posts[0]).toMatchObject({
      expected_revision_id: 1,
      addendum_reason: 'Minimize sensitive data',
      policies: { columns: [{ column_asset_id: 30, action: 'exclude' }] },
    })
    expect(wrapper.emitted('ready')?.slice(-1)[0]?.[0]).toMatchObject({ revision_id: 2 })
  })
  it('offers only server-approved masking and keeps stale edits visible', async () => {
    // An optimistic conflict never silently applies the owner's stale policy choices.
    setup(true)
    const wrapper = mount(OwnerScopeReview, { props: { contractId: 1, productId: 10 } })
    await flushPromises()
    await wrapper.get('select[aria-label="email_address access"]').setValue('mask')
    expect(wrapper.text()).toContain('redact v1')
    expect(wrapper.text()).not.toContain('Tokenization')
    await wrapper.findAll('textarea')[1].setValue('Mask contact information')
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Approve usage')!
      .trigger('click')
    await flushPromises()
    resolveActionDecision(true)
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('revision changed')
    expect(
      wrapper.get<HTMLSelectElement>('select[aria-label="email_address access"]').element.value,
    ).toBe('mask')
  })
  it('approves unchanged scope without a motivation or administrator reason', async () => {
    // Owners can accept requested usage without inventing an addendum or administrator justification.
    const posts = setup()
    const wrapper = mount(OwnerScopeReview, { props: { contractId: 1, productId: 10 } })
    await flushPromises()
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Approve usage')!
      .trigger('click')
    await flushPromises()
    resolveActionDecision(true)
    await flushPromises()
    expect(posts[0]).toMatchObject({ expected_revision_id: 1, approval_comment: null })
    expect(posts[0]).not.toHaveProperty('policies')
    expect(posts[0]).not.toHaveProperty('addendum_reason')
    expect(wrapper.text()).not.toContain('Administrator approval reason')
  })
  it('submits nested row predicates without cloning reactive editor nodes', async () => {
    // Adding a group retains existing comparisons alongside the new nested restriction.
    const posts = setup()
    const wrapper = mount(OwnerScopeReview, { props: { contractId: 1, productId: 10 } })
    await flushPromises()
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Add table row filter')!
      .trigger('click')
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Add AND/OR group')!
      .trigger('click')
    await wrapper.get('textarea[name="addendum-reason"]').setValue('Limit the requested rows')
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Approve usage')!
      .trigger('click')
    await flushPromises()
    resolveActionDecision(true)
    await flushPromises()
    expect(posts[0]).toMatchObject({
      addendum_reason: 'Limit the requested rows',
      policies: {
        row_filters: [
          {
            predicate: {
              op: 'and',
              arguments: [{ op: 'eq' }, { op: 'and', arguments: [{ op: 'eq' }] }],
            },
          },
        ],
      },
    })
  })
  it('keeps parameter values typed and separates AND/OR structure from SQL', async () => {
    // Integer source columns produce numeric parameters; nested groups preserve deliberate precedence.
    const wrapper = mount(OwnerPredicateEditor, {
      props: {
        expression: { op: 'eq', column_asset_id: 30, parameter: 'country' },
        parameters: {},
        columns: [{ id: 30, name: 'age', type: 'integer' }],
      },
    })
    await wrapper.get('input').setValue('42')
    expect(wrapper.emitted('parameters')?.[0]?.[0]).toEqual({ country: 42 })
    expect(wrapper.find('textarea').exists()).toBe(false)
    await wrapper.setProps({
      expression: { op: 'and', arguments: [{ op: 'eq', column_asset_id: 30, parameter: 'age' }] },
    })
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Add AND/OR group')!
      .trigger('click')
    expect(wrapper.emitted('change')?.slice(-1)[0]?.[0]).toMatchObject({
      op: 'and',
      arguments: [{ column_asset_id: 30 }, { op: 'and' }],
    })
  })
  it('allows a pending decision while scope edits are forbidden', async () => {
    // Another Product's rejection must not remove this owner's independent pending decision.
    setup()
    const wrapper = mount(OwnerScopeReview, {
      props: { contractId: 1, productId: 10, editable: false, showDecisions: true },
    })
    await flushPromises()
    expect(wrapper.find('textarea[name="addendum-reason"]').attributes('disabled')).toBeUndefined()
    expect(wrapper.findAll('button').some((button) => button.text() === 'Save addendum')).toBe(
      false,
    )
    expect(
      wrapper
        .findAll('button')
        .find((button) => button.text() === 'Approve usage')
        ?.attributes('disabled'),
    ).toBeUndefined()
  })
})
