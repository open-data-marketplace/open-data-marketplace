import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import * as service from '../../services/accessRequests'
import type { AccessRequestResult } from '../../services/generated/access_request_result'
import AccessRequestReviewPage from './AccessRequestReviewPage.vue'

vi.mock('../../services/accessRequests', () => ({
  getAccessRequest: vi.fn(),
  submitAccessRequest: vi.fn(),
}))

const review: AccessRequestResult = {
  id: 8,
  request_key: '5dcf5ef9-0113-4c70-b355-0add56dca920',
  state: 'review_required',
  information: {
    use_case_activity_id: 7,
    data_product_ids: [3],
    purpose: 'Analyze retention',
    justification: 'Improve customer outcomes',
    start_date: '2026-10-21',
    end_date: null,
  },
  summary: {
    use_case_activity_id: 21,
    use_case_activity_name: 'Validate information',
    use_case_id: 7,
    use_case_name: 'Customer retention',
    products: [{ id: 3, name: 'Customer 360', owner_id: 2, owner_name: 'Product owner' }],
  },
  review_url: '#access-requests/8',
}
const receipt: AccessRequestResult = {
  ...review,
  state: 'submitted',
  contract_id: 42,
  reference: 'DUC-0042',
  status: 'proposed',
  contract_url: '#data-use-contracts/42',
}

beforeEach(() => {
  vi.resetAllMocks()
  vi.mocked(service.getAccessRequest).mockResolvedValue(review)
  vi.mocked(service.submitAccessRequest).mockResolvedValue(receipt)
})

describe('access request review', () => {
  it('shows saved scope and creates no contract until the user submits', async () => {
    // Consent applies to the exact purpose, dates, products and owners displayed here.
    const wrapper = mount(AccessRequestReviewPage, { props: { reviewId: 8 } })
    await flushPromises()
    for (const text of [
      'Customer retention',
      'Analyze retention',
      'Improve customer outcomes',
      '2026-10-21',
      'No end date',
      'Customer 360',
      'Product owner',
    ])
      expect(wrapper.text()).toContain(text)
    await vi.waitFor(() => expect(wrapper.find('.data-minimization-banner').exists()).toBe(true))
    expect(service.submitAccessRequest).not.toHaveBeenCalled()
    await wrapper.get('button').trigger('click')
    await flushPromises()
    expect(service.submitAccessRequest).toHaveBeenCalledWith(review)
    expect(wrapper.text()).toContain('DUC-0042')
    expect(wrapper.find('.data-minimization-banner').exists()).toBe(false)
    expect(wrapper.find('button').exists()).toBe(false)
    expect(wrapper.get('a[href="#data-use-contracts/42"]').text()).toBe('View Data Use Contract')
    expect(wrapper.text()).toContain('does not provision source-system access')
  })

  it('blocks duplicate clicks and retries the same review after uncertain submission', async () => {
    // Failed delivery retains the durable identity instead of generating a second intent.
    let fail: (reason?: unknown) => void = () => {}
    vi.mocked(service.submitAccessRequest).mockImplementationOnce(
      () =>
        new Promise((_, reject) => {
          fail = reject
        }),
    )
    const wrapper = mount(AccessRequestReviewPage, { props: { reviewId: 8 } })
    await flushPromises()
    await wrapper.get('button').trigger('click')
    expect(wrapper.get('button').attributes('disabled')).toBeDefined()
    expect(service.submitAccessRequest).toHaveBeenCalledTimes(1)
    fail(new Error('Connection lost'))
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('Retry uses the same request')
    await wrapper.get('button').trigger('click')
    await flushPromises()
    expect(
      vi.mocked(service.submitAccessRequest).mock.calls.map(([value]) => value.request_key),
    ).toEqual([review.request_key, review.request_key])
  })

  it('restores submitted receipts and supports retrying unavailable reviews', async () => {
    // Refreshing cannot re-submit a saved contract or expose a submit button on load failure.
    vi.mocked(service.getAccessRequest)
      .mockRejectedValueOnce(new Error('Unavailable'))
      .mockResolvedValueOnce(receipt)
    const wrapper = mount(AccessRequestReviewPage, { props: { reviewId: 8 } })
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('could not be loaded')
    expect(wrapper.get('button').text()).toBe('Retry')
    await wrapper.get('button').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('Request submitted: DUC-0042')
    expect(service.submitAccessRequest).not.toHaveBeenCalled()
  })
})
