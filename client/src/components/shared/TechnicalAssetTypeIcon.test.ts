import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import { Database, FileChartColumn, Table2 } from '@lucide/vue'
import TechnicalAssetTypeIcon from './TechnicalAssetTypeIcon.vue'

describe('technical asset identity', () => {
  it.each([
    ['Database', Database],
    ['Schema', Database],
    ['Table', Table2],
    ['Report', FileChartColumn],
  ] as const)('uses the shared decorative icon for %s', (type, icon) => {
    const wrapper = mount(TechnicalAssetTypeIcon, { props: { type } })
    expect(wrapper.findComponent(icon).exists()).toBe(true)
    expect(wrapper.attributes('aria-hidden')).toBe('true')
    expect(wrapper.classes()).toContain(`technical-asset-icon--${type.toLowerCase()}`)
  })
})
