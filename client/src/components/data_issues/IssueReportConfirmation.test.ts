import { mount } from '@vue/test-utils'
import { expect, it } from 'vitest'
import IssueReportConfirmation from './IssueReportConfirmation.vue'

it('announces the saved receipt and lets the reporter dismiss it', async () => {
  const wrapper = mount(IssueReportConfirmation, {
    props: {
      reference: 'DI-6CD3C9F421B345329C3B24B0515BA573',
      domainName: 'Human Resources',
    },
  })
  const receipt = wrapper.get('[role="status"]')
  expect(receipt.text()).toContain('Issue reported')
  expect(receipt.text()).toContain('Routed to Human Resources triage.')
  expect(receipt.text()).toContain(wrapper.props('reference'))
  await wrapper.get('button[aria-label="Dismiss issue confirmation"]').trigger('click')
  expect(wrapper.emitted('dismiss')).toHaveLength(1)
  wrapper.unmount()
})
