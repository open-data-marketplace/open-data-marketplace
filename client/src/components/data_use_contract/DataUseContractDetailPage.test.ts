import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { defineComponent } from 'vue'
import DataUseContractDetailPage from './DataUseContractDetailPage.vue'
import { snapshot } from '../../test/fixtures/ducRevision'

enableAutoUnmount(afterEach)
afterEach(() => vi.unstubAllGlobals())
const guest = {
  id: 7,
  username: 'guest',
  firstname: 'Current',
  lastname: 'Viewer',
  email: 'viewer@example.test',
  is_disabled: false,
  roles_and_responsibilities: [],
  role: 'guest' as const,
}
const admin = { ...guest, role: 'admin' as const }

function savedContract() {
  const person = {
    id: 20,
    username: 'persisted-requester',
    firstname: 'Saved',
    lastname: 'Requester',
  }
  return {
    id: 42,
    status: 'rejected',
    use_case_id: 12,
    updated_at: '2026-10-18T09:12:00',
    use_case_activity: { id: 21, name: 'Validate information', description: 'Check input data' },
    use_case: {
      id: 12,
      name: 'Canonical use case',
      description: 'Saved case description',
      type: 'offensive',
      status: 'active',
    },
    requested_by: person,
    created_at: '2026-10-16T09:12:00',
    purpose: 'Saved purpose',
    justification: 'Saved justification',
    start_date: '2026-10-20',
    end_date: null,
    approval_summary: { total: 3, approved: 1, pending: 1, rejected: 1 },
    data_products: ['approved', 'pending', 'rejected'].map((state, index) => ({
      id: index + 1,
      data_product_id: index + 4,
      data_product: {
        id: index + 4,
        name: `Product ${index + 4}`,
        definition: 'Persisted definition',
        type: 'subject-oriented',
        icon: 'database',
        data_product_owner_id: 999,
      },
      domain: { id: 1, name: 'Canonical domain' },
      data_product_owner: {
        ...person,
        id: index + 30,
        firstname: 'Snapshot',
        lastname: `Owner ${index}`,
      },
      approval_status: state,
      approval_comment: state === 'pending' ? null : `Saved ${state} comment`,
      approved_or_rejected_at: state === 'pending' ? null : '2026-10-17T10:30:00',
      decision_actor_user_id: null,
      decision_actor: null,
      is_admin_override: false,
    })),
  }
}

describe('DataUseContractDetailPage', () => {
  it.each([guest, admin])(
    'saves staged restrictions with one approval request for $role',
    async (reader) => {
      // Owners need only the scope motivation; administrators additionally explain their override.
      const contract = { ...savedContract(), current_revision_id: 1, status: 'proposed' }
      Object.assign(contract.data_products[1], { can_edit_scope: true, can_review: true })
      const revision = snapshot()
      revision.bindings![0].data_product_id = 5
      revision.policies!.columns![0].data_product_id = 5
      const posts: { url: string; body: Record<string, unknown> }[] = []
      vi.stubGlobal(
        'fetch',
        vi.fn(async (url: string, options?: RequestInit) => {
          if (options?.method === 'POST') {
            posts.push({ url, body: JSON.parse(String(options.body)) })
            return Response.json(contract)
          }
          if (url.includes('/approval-scope'))
            return Response.json({ revision_id: 1, data_product_id: 5, scope_hash: 'a'.repeat(64) })
          if (url.includes('/masking-catalog')) return Response.json([])
          if (url.includes('/revisions/current')) return Response.json(revision)
          return Response.json(contract)
        }),
      )
      const wrapper = mount(DataUseContractDetailPage, {
        props: { contractId: 42, currentUser: reader },
        attachTo: document.body,
      })
      await flushPromises()
      await wrapper
        .get(
          `button[aria-label="Pending approval for Product 5; ${reader.role === 'admin' ? 'approve as administrator' : 'approve usage'}"]`,
        )
        .trigger('click')
      await flushPromises()
      expect(wrapper.find('#detail-approval-reason').exists()).toBe(reader.role === 'admin')
      expect(wrapper.findAll('button').some((button) => button.text() === 'Save addendum')).toBe(
        false,
      )
      await wrapper.get('select[aria-label="email_address access"]').setValue('exclude')
      expect(wrapper.get('dialog button[type="submit"]').attributes('disabled')).toBeDefined()
      await wrapper.get('textarea[name="addendum-reason"]').setValue('Minimize sensitive data')
      if (reader.role === 'admin') {
        expect(wrapper.get('dialog button[type="submit"]').attributes('disabled')).toBeDefined()
        await wrapper.get('#detail-approval-reason').setValue('Governance override')
      }
      expect(wrapper.get('dialog button[type="submit"]').attributes('disabled')).toBeUndefined()
      expect(posts).toHaveLength(0)
      await wrapper.get('dialog form').trigger('submit')
      await flushPromises()
      expect(posts).toHaveLength(1)
      expect(posts[0].url).toContain(reader.role === 'admin' ? '/admin-approve' : '/approve')
      expect(posts[0].body).toMatchObject({
        expected_revision_id: 1,
        addendum_reason: 'Minimize sensitive data',
        approval_comment: reader.role === 'admin' ? 'Governance override' : null,
        policies: { columns: [{ action: 'exclude' }] },
      })
    },
  )

  it.each([guest, admin])(
    'shows saved scope without review controls for $role readers',
    async (reader) => {
      // Owners and administrators read the same saved schema; approval editors remain in Overview dialogs.
      const contract = savedContract()
      Object.assign(contract, { current_revision_id: 1 })
      Object.assign(contract.data_products[0], {
        can_edit_scope: true,
        can_review: true,
        can_admin_approve: true,
      })
      const revision = snapshot()
      revision.bindings![0].data_product_id = 4
      revision.policies!.columns![0].data_product_id = 4
      vi.stubGlobal(
        'fetch',
        vi.fn(async (url: string) =>
          Response.json(
            url.includes('/revisions?')
              ? { items: [revision], total: 1 }
              : url.includes('/revisions/')
                ? revision
                : contract,
          ),
        ),
      )
      const wrapper = mount(DataUseContractDetailPage, {
        props: { contractId: 42, currentUser: reader, routeQuery: 'section=data-contract' },
        attachTo: document.body,
      })
      await flushPromises()
      expect(wrapper.find('.table-toggle').attributes('aria-expanded')).toBe('false')
      expect(wrapper.get('.product-schema-identity h2 a').attributes('href')).toBe('#products/4')
      expect(
        wrapper.get('.product-schema-identity a[href="#domains/1"]').attributes('target'),
      ).toBe('_blank')
      expect(wrapper.find('.table-content').isVisible()).toBe(false)
      expect(wrapper.text()).not.toContain('Review and approve as administrator')
      expect(wrapper.text()).not.toContain('Review my scope')
      expect(wrapper.findComponent({ name: 'OwnerScopeReview' }).exists()).toBe(false)
      await wrapper.get('.table-toggle').trigger('click')
      expect(wrapper.get('.table-content').isVisible()).toBe(true)
      expect(wrapper.get('.column-row').text()).toContain('email_address')
      expect(wrapper.find('select[aria-label="email_address access"]').exists()).toBe(false)
    },
  )

  it('keeps section links within the current Contract and preserves other route context', async () => {
    // A section selection must never replace the Contract route with a bare page fragment.
    const fetch = vi.fn().mockResolvedValue(Response.json(savedContract()))
    vi.stubGlobal('fetch', fetch)
    const wrapper = mount(DataUseContractDetailPage, {
      props: { contractId: 42, currentUser: guest, routeQuery: 'submitted=1' },
      attachTo: document.body,
    })
    await flushPromises()
    const links = wrapper.findAll('.detail-tabs a')
    expect(links[0].attributes('href')).toBe('#data-use-contracts/42?submitted=1&section=overview')
    expect(links.map((link) => link.text())).toEqual(['Overview', 'Revisions'])
    expect(links[1].attributes('href')).toBe('#data-use-contracts/42?submitted=1&section=revisions')
    expect(wrapper.find('.detail-scope-link').exists()).toBe(false)
    await links[0].trigger('click')
    expect(wrapper.emitted('navigate')).toEqual([
      ['data-use-contracts/42?submitted=1&section=overview'],
    ])
    await wrapper.setProps({ routeQuery: 'submitted=1&section=overview' })
    await flushPromises()
    expect(links[0].attributes('aria-current')).toBe('location')
    expect(document.activeElement?.id).toBe('overview')
    expect(wrapper.get('#overview').isVisible()).toBe(true)
    expect(wrapper.get('#data-products').isVisible()).toBe(true)
    expect(fetch).toHaveBeenCalledTimes(1)
  })

  it('keeps legacy product links within Overview after removing the product tab', async () => {
    // Existing product links still scroll to approvals within the Overview page.
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json(savedContract())))
    const wrapper = mount(DataUseContractDetailPage, {
      props: { contractId: 42, currentUser: guest, routeQuery: 'section=data-products' },
      attachTo: document.body,
    })
    await flushPromises()
    expect(wrapper.get('.detail-tabs [aria-current="location"]').text()).toBe('Overview')
    expect(document.activeElement).toBe(document.body)
    expect(wrapper.emitted('navigate')).toBeUndefined()
  })

  it('uses one Manage approvals shortcut to the canonical products section', async () => {
    // The administrator shortcut changes navigation state without submitting an approval.
    const fetch = vi.fn().mockResolvedValue(Response.json(savedContract()))
    vi.stubGlobal('fetch', fetch)
    const wrapper = mount(DataUseContractDetailPage, {
      props: { contractId: 42, currentUser: admin },
    })
    await flushPromises()
    const actions = wrapper
      .findAll('button')
      .filter((button) => button.text() === 'Manage approvals')
    expect(actions).toHaveLength(1)
    await actions[0].trigger('click')
    expect(wrapper.emitted('navigate')).toEqual([['data-use-contracts/42?section=data-products']])
    expect(fetch).toHaveBeenCalledTimes(1)
  })

  it('reveals complete product descriptions without submitting an approval', async () => {
    // Approvers can read supporting business context while preserving the saved decision state.
    const contract = savedContract()
    const definition = 'Governed customer context for the requested business purpose. '.repeat(10)
    contract.data_products[0].data_product.definition = definition
    const fetch = vi.fn().mockResolvedValue(Response.json(contract))
    vi.stubGlobal('fetch', fetch)
    const wrapper = mount(DataUseContractDetailPage, {
      props: { contractId: 42, currentUser: guest },
    })
    await flushPromises()
    const preview = wrapper.get('tbody details')
    ;(preview.element as HTMLDetailsElement).open = true
    await preview.trigger('toggle')
    expect(preview.get('.description-preview__full').text()).toBe(definition.trim())
    expect(wrapper.text()).toContain('Saved approved comment')
    expect(wrapper.findAll('.detail-product-row')).toHaveLength(3)
    expect(fetch).toHaveBeenCalledTimes(1)
    expect(fetch).toHaveBeenCalledWith(
      '/api/data-use-contracts/42',
      expect.objectContaining({ method: 'GET' }),
    )
  })
  it('renders canonical requester, dates, context, snapshot owners and every approval decision', async () => {
    const fetch = vi.fn().mockResolvedValue(Response.json(savedContract()))
    vi.stubGlobal('fetch', fetch)
    const wrapper = mount(DataUseContractDetailPage, {
      props: { contractId: 42, currentUser: guest },
      attachTo: document.body,
    })
    await flushPromises()
    expect(wrapper.get('h1').text()).toBe('DUC-0042')
    // Contract context remains inside a full-width gradient with the shared breadcrumb inset.
    const hero = wrapper.get('.entity-hero--bleed')
    expect(hero.attributes('data-hero-family')).toBe('data-use-contract')
    expect(hero.attributes('data-entity-emphasis')).toBe('detail')
    expect(hero.find('.app-breadcrumb--overlay').exists()).toBe(true)
    expect(hero.text()).toContain('Access to data products for Validate information.')
    expect(wrapper.classes()).not.toContain('container')
    expect(document.activeElement).toBe(document.body)
    expect(wrapper.text()).toContain('Saved Requester')
    expect(wrapper.text()).toContain('Canonical use case')
    expect(wrapper.text()).toContain('Saved case description')
    expect(wrapper.text()).toContain('Saved purpose')
    expect(wrapper.text()).toContain('Saved justification')
    expect(wrapper.text()).toContain('From')
    expect(wrapper.text()).not.toContain('Invalid Date')
    expect(wrapper.get('progress').attributes()).toMatchObject({ value: '1', max: '3' })
    expect(wrapper.findAll('.detail-product-row')).toHaveLength(3)
    for (const [index, row] of wrapper.findAll('.detail-product-row').entries()) {
      expect(row.text()).toContain(`Snapshot Owner ${index}`)
      expect(row.text()).toContain('Canonical domain')
    }
    expect(wrapper.text()).toContain('Saved approved comment')
    expect(wrapper.text()).toContain('Saved rejected comment')
    expect(wrapper.text()).toContain('Awaiting review')
    expect(wrapper.findAll('tbody time')).toHaveLength(2)
    expect(wrapper.find('a[href="#use-cases/12"]').exists()).toBe(true)
    expect(wrapper.find('a[href="#products/4"]').exists()).toBe(true)
    expect(wrapper.find('a[href="#data-use-contracts"]').exists()).toBe(true)
    expect(wrapper.find('a[href="#discover"]').exists()).toBe(true)
    expect(wrapper.find('button[aria-label*="approve usage"]').exists()).toBe(false)
    expect(fetch).toHaveBeenCalledExactlyOnceWith(
      '/api/data-use-contracts/42',
      expect.objectContaining({ method: 'GET' }),
    )
  })

  it('discloses saved decisions and comments without changing approval state', async () => {
    // Readers can inspect either decision while the product rows stay compact by default.
    const fetch = vi.fn().mockResolvedValue(Response.json(savedContract()))
    vi.stubGlobal('fetch', fetch)
    const wrapper = mount(DataUseContractDetailPage, {
      props: { contractId: 42, currentUser: guest },
      attachTo: document.body,
    })
    await flushPromises()
    const decisions = wrapper.findAll('.detail-decision-button')
    const approved = wrapper.get('#decision-1')
    const rejected = wrapper.get('#decision-3')
    expect(approved.isVisible()).toBe(false)
    await decisions[0].trigger('click')
    expect(decisions[0].attributes('aria-expanded')).toBe('true')
    expect(approved.isVisible()).toBe(true)
    expect(approved.text()).toContain('Saved approved comment')
    await decisions[2].trigger('click')
    expect(approved.isVisible()).toBe(false)
    expect(rejected.isVisible()).toBe(true)
    expect(rejected.text()).toContain('Saved rejected comment')
    await decisions[2].trigger('click')
    expect(rejected.isVisible()).toBe(false)
    expect(fetch).toHaveBeenCalledTimes(1)
  })

  it.each([
    ['proposed', 'Approval required'],
    ['approved', 'Contract approved'],
    ['rejected', 'Contract rejected'],
    ['implemented', 'Contract implemented'],
  ])('uses the saved %s lifecycle for approval guidance', async (status, title) => {
    // An imported contract can have no product decisions, so progress must remain determinate.
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        Response.json({
          ...savedContract(),
          status,
          data_products: [],
          approval_summary: { total: 0, approved: 0, pending: 0, rejected: 0 },
        }),
      ),
    )
    const wrapper = mount(DataUseContractDetailPage, {
      props: { contractId: 42, currentUser: guest },
    })
    await flushPromises()
    expect(wrapper.get('.detail-governance h3').text()).toBe(title)
    expect(wrapper.get('.detail-progress-count strong').text()).toBe('0 of 0')
    expect(wrapper.find('progress').exists()).toBe(false)
    expect(wrapper.get('.detail-empty').text()).toContain('No Data Products')
  })

  it('retains the submitted notice and retries only GET after a detail failure', async () => {
    const fetch = vi
      .fn()
      .mockResolvedValueOnce(Response.json({ detail: 'Temporarily unavailable' }, { status: 503 }))
      .mockResolvedValueOnce(Response.json(savedContract()))
    vi.stubGlobal('fetch', fetch)
    const wrapper = mount(DataUseContractDetailPage, {
      props: { contractId: 42, currentUser: guest, justSubmitted: true },
    })
    await flushPromises()
    expect(wrapper.get('h1').text()).toBe('Data use contract DUC-0042')
    expect(wrapper.text()).toContain('DUC-0042 has been saved')
    expect(wrapper.get('[role="alert"]').text()).toContain('Temporarily unavailable')
    await wrapper.get('button').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('Canonical use case')
    expect(fetch).toHaveBeenCalledTimes(2)
    expect(fetch.mock.calls.every(([, init]) => init.method === 'GET')).toBe(true)
  })

  it('does not claim successful creation for an inaccessible restored ID', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(Response.json({ detail: 'Contract not found.' }, { status: 404 })),
    )
    const wrapper = mount(DataUseContractDetailPage, {
      props: { contractId: 42, currentUser: guest },
    })
    await flushPromises()
    expect(wrapper.get('h1').text()).toBe('Data use contract DUC-0042')
    expect(wrapper.text()).not.toContain('submitted successfully')
    expect(wrapper.text()).not.toContain('has been saved')
    expect(wrapper.get('[role="alert"]').text()).toContain('Contract not found')
  })

  it('expands and collapses long saved purpose and justification accessibly', async () => {
    const saved = savedContract()
    saved.purpose = 'A long persisted purpose. '.repeat(25)
    saved.justification = 'A long persisted justification. '.repeat(25)
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json(saved)))
    const wrapper = mount(DataUseContractDetailPage, {
      props: { contractId: 42, currentUser: guest },
    })
    await flushPromises()
    for (const field of ['purpose', 'justification']) {
      const button = wrapper.get(`button[aria-controls="detail-${field}"]`)
      expect(button.attributes('aria-expanded')).toBe('false')
      expect(wrapper.get(`#detail-${field}`).classes()).toContain('detail-copy-clamp')
      await button.trigger('click')
      expect(button.attributes('aria-expanded')).toBe('true')
      expect(wrapper.get(`#detail-${field}`).classes()).not.toContain('detail-copy-clamp')
      await button.trigger('click')
      expect(button.attributes('aria-expanded')).toBe('false')
    }
  })

  it.each(['proposed', 'approved', 'rejected', 'implemented'])(
    'preserves the persisted %s status and shows bounded dates',
    async (status) => {
      const saved = { ...savedContract(), status, end_date: '2027-10-20' }
      vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json(saved)))
      const wrapper = mount(DataUseContractDetailPage, {
        props: { contractId: 42, currentUser: guest },
      })
      await flushPromises()
      expect(wrapper.get('.detail-title__row').text()).toContain(
        status[0].toUpperCase() + status.slice(1),
      )
      expect(wrapper.get('.detail-summary').text()).toContain('2027')
      expect(wrapper.get('.detail-summary').text()).not.toContain('From')
    },
  )

  it('ignores stale detail responses after navigating to another contract', async () => {
    let resolveFirst!: (response: Response) => void
    const fetch = vi
      .fn()
      .mockImplementationOnce(
        () =>
          new Promise((resolve) => {
            resolveFirst = resolve
          }),
      )
      .mockResolvedValueOnce(
        Response.json({ ...savedContract(), id: 43, purpose: 'New saved purpose' }),
      )
    vi.stubGlobal('fetch', fetch)
    const wrapper = mount(DataUseContractDetailPage, {
      props: { contractId: 42, currentUser: guest },
    })
    await wrapper.setProps({ contractId: 43 })
    await flushPromises()
    resolveFirst(Response.json(savedContract()))
    await flushPromises()
    expect(wrapper.text()).toContain('DUC-0043')
    expect(wrapper.text()).toContain('New saved purpose')
    expect(wrapper.text()).not.toContain('Saved purpose')
  })

  it('lets administrators approve pending associations with a required reason and refreshes canonical details', async () => {
    const initial = savedContract()
    const updated = {
      ...initial,
      status: 'rejected',
      approval_summary: { total: 3, approved: 2, pending: 0, rejected: 1 },
      data_products: initial.data_products.map((approval, index) =>
        index === 1
          ? {
              ...approval,
              approval_status: 'approved' as const,
              approval_comment: 'Reviewed and approved by governance',
              decision_actor_user_id: admin.id,
              decision_actor: {
                id: admin.id,
                username: admin.username,
                firstname: 'Current',
                lastname: 'Viewer',
              },
              is_admin_override: true,
            }
          : approval,
      ),
    }
    const fetch = vi
      .fn()
      .mockResolvedValueOnce(Response.json(savedContract()))
      .mockResolvedValueOnce(Response.json({}))
      .mockResolvedValueOnce(Response.json(updated))
    vi.stubGlobal('fetch', fetch)
    const wrapper = mount(DataUseContractDetailPage, {
      props: { contractId: 42, currentUser: admin },
    })
    await flushPromises()
    const pendingButton = wrapper.get(
      'button[aria-label="Pending approval for Product 5; approve as administrator"]',
    )
    await pendingButton.trigger('click')
    expect(wrapper.get('dialog').text()).toContain('Approve data product usage?')
    expect(wrapper.get('dialog').text()).toContain('Snapshot Owner 1')
    expect(wrapper.get('dialog button[type="submit"]').attributes('disabled')).toBeDefined()
    await wrapper.get('#detail-approval-reason').setValue('Reviewed and approved by governance')
    await wrapper.get('dialog form').trigger('submit')
    await flushPromises()
    expect(fetch.mock.calls[1]?.[0]).toBe(
      '/api/data-use-contracts/42/data-products/5/admin-approve',
    )
    expect(JSON.parse(String(fetch.mock.calls[1]?.[1]?.body))).toEqual({
      approval_comment: 'Reviewed and approved by governance',
    })
    expect(fetch.mock.calls[2]?.[0]).toBe('/api/data-use-contracts/42')
    expect(wrapper.get('progress').attributes()).toMatchObject({ value: '2', max: '3' })
    expect(wrapper.get('.detail-title__row').text()).toContain('Rejected')
    expect(wrapper.text()).toContain('Administrator override by Current Viewer')
    expect(wrapper.text()).toContain('Reviewed and approved by governance')
    expect(wrapper.get('[role="status"]').text()).toContain(
      'Product 5 usage approved by an administrator.',
    )
  })

  it('closes the approval dialog from its header without approving and clears the reason', async () => {
    const fetch = vi.fn().mockResolvedValue(Response.json(savedContract()))
    vi.stubGlobal('fetch', fetch)
    const wrapper = mount(DataUseContractDetailPage, {
      props: { contractId: 42, currentUser: admin },
    })
    const open = async () => {
      await wrapper
        .get('button[aria-label="Pending approval for Product 5; approve as administrator"]')
        .trigger('click')
    }
    await flushPromises()
    await open()
    await wrapper.get('#detail-approval-reason').setValue('Unsubmitted reason')
    const close = wrapper.get('button[aria-label="Close approval dialog"]')
    expect(close.classes()).toContain('icon-button')
    expect(close.attributes('type')).toBe('button')
    await close.trigger('click')
    expect(wrapper.find('dialog').exists()).toBe(false)
    expect(fetch).toHaveBeenCalledTimes(1)
    await open()
    expect(wrapper.get<HTMLTextAreaElement>('#detail-approval-reason').element.value).toBe('')
  })

  it('keeps the header close action behind the scope review discard guard', async () => {
    let discard: (() => void) | undefined
    const confirmDiscard = vi.fn((action: () => void) => {
      discard = action
    })
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(Response.json({ ...savedContract(), current_revision_id: 1 })),
    )
    const wrapper = mount(DataUseContractDetailPage, {
      props: { contractId: 42, currentUser: admin },
      global: {
        stubs: {
          OwnerScopeReview: defineComponent({
            setup(_, { expose }) {
              expose({ confirmDiscard })
              return () => null
            },
          }),
        },
      },
    })
    await flushPromises()
    await wrapper
      .get('button[aria-label="Pending approval for Product 5; approve as administrator"]')
      .trigger('click')
    await wrapper.get('button[aria-label="Close approval dialog"]').trigger('click')
    expect(confirmDiscard).toHaveBeenCalledOnce()
    expect(wrapper.find('dialog').exists()).toBe(true)
    discard?.()
    await flushPromises()
    expect(wrapper.find('dialog').exists()).toBe(false)
  })

  it.each([false, true])(
    'shows approval progress until success or failure (fails=%s)',
    async (fails) => {
      let finishApproval!: (response: Response) => void
      const fetch = vi
        .fn()
        .mockResolvedValueOnce(Response.json(savedContract()))
        .mockImplementationOnce(
          () =>
            new Promise<Response>((resolve) => {
              finishApproval = resolve
            }),
        )
        .mockResolvedValueOnce(Response.json(savedContract()))
      vi.stubGlobal('fetch', fetch)
      const wrapper = mount(DataUseContractDetailPage, {
        props: { contractId: 42, currentUser: admin },
      })
      await flushPromises()
      await wrapper
        .get('button[aria-label="Pending approval for Product 5; approve as administrator"]')
        .trigger('click')
      await wrapper.get('#detail-approval-reason').setValue('Reviewed')
      await wrapper.get('dialog form').trigger('submit')
      // A slow decision remains visible inside the modal and cannot be submitted twice.
      const progress = wrapper.get('dialog [role="status"]')
      expect(progress.text()).toContain('Saving your approval')
      expect(progress.get('progress').attributes('value')).toBeUndefined()
      expect(wrapper.get('dialog button[type="submit"]').attributes('disabled')).toBeDefined()
      await wrapper.get('dialog form').trigger('submit')
      expect(fetch).toHaveBeenCalledTimes(2)
      const close = wrapper.get('button[aria-label="Close approval dialog"]')
      expect(close.attributes('disabled')).toBeDefined()
      await close.trigger('click')
      expect(wrapper.find('dialog').exists()).toBe(true)
      finishApproval(
        Response.json(fails ? { detail: 'Approval could not be saved.' } : {}, {
          status: fails ? 503 : 200,
        }),
      )
      await flushPromises()
      expect(wrapper.find('dialog').exists()).toBe(fails)
      if (fails) {
        // Failed saves release the busy state and preserve the review for a deliberate retry.
        expect(wrapper.find('dialog [role="status"]').exists()).toBe(false)
        expect(wrapper.get('dialog [role="alert"]').text()).toContain(
          'Approval could not be saved.',
        )
        expect(wrapper.get('dialog button[type="submit"]').attributes('disabled')).toBeUndefined()
        expect(wrapper.get<HTMLTextAreaElement>('#detail-approval-reason').element.value).toBe(
          'Reviewed',
        )
      }
    },
  )

  it('keeps pending approval statuses non-interactive for non-administrators', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json(savedContract())))
    const wrapper = mount(DataUseContractDetailPage, {
      props: { contractId: 42, currentUser: guest },
    })
    await flushPromises()
    expect(wrapper.find('button[aria-label*="approve as administrator"]').exists()).toBe(false)
    expect(wrapper.find('.detail-approval-button').exists()).toBe(false)
    expect(wrapper.findAll('button').some((button) => button.text() === 'Manage approvals')).toBe(
      false,
    )
  })

  it('refreshes after a stale administrator decision and reports the conflict', async () => {
    const fetch = vi
      .fn()
      .mockResolvedValueOnce(Response.json(savedContract()))
      .mockResolvedValueOnce(
        Response.json({ detail: 'Approval already decided.' }, { status: 409 }),
      )
      .mockResolvedValueOnce(
        Response.json({
          ...savedContract(),
          data_products: savedContract().data_products.map((approval, index) =>
            index === 1
              ? {
                  ...approval,
                  approval_status: 'approved',
                  approved_or_rejected_at: '2026-10-18T09:12:00',
                  decision_actor_user_id: 9,
                  decision_actor: {
                    id: 9,
                    username: 'admin',
                    firstname: 'Admin',
                    lastname: 'User',
                  },
                  is_admin_override: true,
                }
              : approval,
          ),
        }),
      )
    vi.stubGlobal('fetch', fetch)
    const wrapper = mount(DataUseContractDetailPage, {
      props: { contractId: 42, currentUser: admin },
    })
    await flushPromises()
    await wrapper
      .get('button[aria-label="Pending approval for Product 5; approve as administrator"]')
      .trigger('click')
    await wrapper.get('#detail-approval-reason').setValue('Reviewed')
    await wrapper.get('dialog form').trigger('submit')
    await flushPromises()
    expect(fetch.mock.calls[2]?.[0]).toBe('/api/data-use-contracts/42')
    expect(wrapper.get('[role="alert"]').text()).toContain('This approval has changed')
  })
})

it('shows an external requester without linking its identity to a human profile', async () => {
  // The agent ID may equal a User ID; attribution must never imply that user's ownership.
  vi.stubGlobal(
    'fetch',
    vi.fn().mockResolvedValue(
      Response.json({
        ...savedContract(),
        requested_by: null,
        requested_by_user_id: null,
        requested_by_agent_id: 20,
        requested_by_agent_name: 'Portfolio analysis agent',
      }),
    ),
  )
  const wrapper = mount(DataUseContractDetailPage, {
    props: { contractId: 42, currentUser: guest },
  })
  await flushPromises()
  expect(wrapper.text()).toContain('Portfolio analysis agent')
  expect(wrapper.find('.owner-avatar svg.lucide-bot').exists()).toBe(true)
  expect(wrapper.text()).not.toContain('External agent · MCP request')
  expect(wrapper.find('a[href="#users/20"]').exists()).toBe(false)
})

it.each([true, false, undefined])(
  'uses server editing capability %s and blocks unsaved approval',
  async (capability) => {
    // Server scope capabilities control editing; a dirty editor clears the revision-bound approval evidence.
    const saved = {
      ...savedContract(),
      status: 'proposed',
      current_revision_id: 1,
      data_products: savedContract().data_products.map((row) => ({
        ...row,
        can_edit_scope: row.approval_status === 'pending' ? capability : false,
        can_admin_approve: true,
      })),
    }
    const fetch = vi.fn().mockResolvedValue(Response.json(saved))
    vi.stubGlobal('fetch', fetch)
    const wrapper = mount(DataUseContractDetailPage, {
      props: { contractId: 42, currentUser: admin },
      global: {
        stubs: {
          OdcsContractWorkspace: true,
          OwnerScopeReview: {
            name: 'OwnerScopeReview',
            props: ['editable'],
            template: '<section class="review-stub" />',
          },
        },
      },
      attachTo: document.body,
    })
    await flushPromises()
    await wrapper
      .get('button[aria-label="Pending approval for Product 5; approve as administrator"]')
      .trigger('click')
    const review = wrapper.findComponent({ name: 'OwnerScopeReview' })
    expect(review.props('editable')).toBe(capability === true)
    await wrapper.get('#detail-approval-reason').setValue('Reviewed explicitly')
    review.vm.$emit('ready', { revision_id: 1, data_product_id: 5, scope_hash: 'a'.repeat(64) })
    await flushPromises()
    expect(wrapper.get('dialog button[type="submit"]').attributes('disabled')).toBeUndefined()
    review.vm.$emit('ready', null)
    await flushPromises()
    expect(wrapper.get('dialog button[type="submit"]').attributes('disabled')).toBeDefined()
    await wrapper.get('dialog form').trigger('submit')
    expect(fetch).toHaveBeenCalledTimes(1)
  },
)
