import { enableAutoUnmount, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it } from 'vitest'
import type { IssueDetail } from '../../services/generated/issue_detail'
import { ISSUE_LIFECYCLE, isPreviousStage } from '../../services/issueLifecycle'
import DataIssueLifecycle from './DataIssueLifecycle.vue'

enableAutoUnmount(afterEach)

describe('DataIssueLifecycle', () => {
  for (const [index, stage] of ISSUE_LIFECYCLE.entries()) {
    it(`exposes only the ${index} earlier stages when ${stage.status} is current`, async () => {
      // Navigation depends on canonical stage order, not an incomplete page of audit events.
      const wrapper = mount(DataIssueLifecycle, {
        props: {
          issue: { status: stage.status, closure_outcome: null, closed_at: null } as IssueDetail,
        },
      })
      expect(wrapper.findAll('li')).toHaveLength(6)
      expect(wrapper.get('[aria-current="step"]').text()).toContain(stage.label)
      expect(wrapper.get('[aria-current="step"]').find('button').exists()).toBe(false)
      expect(
        wrapper.findAll('button').map((button) => button.text().replace('✓', '').trim()),
      ).toEqual(ISSUE_LIFECYCLE.slice(0, index).map((entry) => entry.label))
      expect(wrapper.findAll('.is-traversed')).toHaveLength(index)
      expect(wrapper.findAll('.has-traversed-connector')).toHaveLength(index)
      expect(wrapper.findAll('.is-future button')).toHaveLength(0)
      for (const earlier of ISSUE_LIFECYCLE.slice(0, index)) {
        expect(isPreviousStage(earlier.status, stage.status)).toBe(true)
      }
      for (const later of ISSUE_LIFECYCLE.slice(index)) {
        expect(isPreviousStage(later.status, stage.status)).toBe(false)
      }
      if (index) {
        await wrapper.findAll('button')[index - 1].trigger('click')
        expect(wrapper.emitted('historical')).toEqual([[ISSUE_LIFECYCLE[index - 1].status]])
      }
    })
  }
  it('does not expose historical navigation for unknown current statuses', () => {
    // Unknown server states cannot accidentally unlock future stages.
    expect(ISSUE_LIFECYCLE.some((stage) => isPreviousStage(stage.status, 'UNKNOWN'))).toBe(false)
  })
  it('retains the saved alternative closure description', () => {
    const wrapper = mount(DataIssueLifecycle, {
      props: {
        issue: {
          status: 'CLOSED',
          closure_outcome: 'RISK_ACCEPTED',
          closed_at: '2026-10-28T12:00:00Z',
        } as IssueDetail,
      },
    })
    expect(wrapper.text()).toContain('Closed as risk accepted')
    expect(wrapper.text()).toContain('2026')
  })
})
