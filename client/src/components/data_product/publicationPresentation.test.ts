import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import PublicationMethodBadge from './PublicationMethodBadge.vue'
import {
  declarationFilename,
  publicationChannel,
  publicationCheckDescription,
  publicationMethod,
  yamlParts,
} from './publicationPresentation'

describe('publication presentation', () => {
  it('distinguishes initial and new-major checks from their structural change classification', () => {
    const check = { key: 'compatibility', label: 'Compatibility outcome' }
    expect(publicationCheckDescription({ ...check, status: 'initial', detail: 'initial' })).toBe(
      'Initial release',
    )
    expect(publicationCheckDescription({ ...check, status: 'new_major', detail: 'breaking' })).toBe(
      'New major release',
    )
    expect(
      publicationCheckDescription({ ...check, status: 'passed', detail: 'catalog_proven' }),
    ).toBe('Catalog-compatible at publication')
    expect(publicationCheckDescription({ ...check, status: 'unknown', detail: null })).toBe(
      'Evidence unavailable',
    )
  })
  it('describes the creation route, independently from the latest channel', () => {
    expect(publicationMethod('programmatic', true).label).toBe('Engineering-published')
    expect(publicationChannel('steward_ui')).toBe('UI')
    expect(publicationMethod('steward_ui', true).explanation).toBe(
      'Created through the Marketplace UI.',
    )
    expect(publicationChannel('mcp')).toBe('MCP')
    expect(publicationChannel('api')).toBe('API')
    expect(publicationChannel('programmatic')).toBe('API / MCP')
    expect(publicationChannel(null)).toBe('Unavailable')
  })

  it('does not reconstruct unknown legacy provenance from a default method', () => {
    const wrapper = mount(PublicationMethodBadge, { props: { method: 'steward_ui', known: false } })
    expect(wrapper.text()).toBe('Publication method unavailable')
    expect(wrapper.attributes('title')).toBe('Creation provenance was not recorded.')
    expect(publicationMethod(null, false).label).toBe('Publication method unavailable')
  })

  it('highlights plain text without interpreting embedded declaration content', () => {
    const line = '  description: "<script>alert(1)</script>"'
    const parts = yamlParts(line)
    expect(`${parts.prefix}${parts.key}${parts.value}`).toBe(line)
    expect(yamlParts('# keep the original comment').value).toBe('# keep the original comment')
  })

  it('uses the selected product and release in a safe download filename', () => {
    expect(declarationFilename('Application & Platform Portfolio', '2.1.0')).toBe(
      'application-platform-portfolio-v2.1.0.yaml',
    )
    expect(declarationFilename('../', '1.0.0')).toBe('data-product-v1.0.0.yaml')
  })
})

it('labels unpublished creation provenance without claiming a published release', () => {
  // Working successors have a creation channel before they have a formal declaration.
  expect(publicationMethod('steward_ui', true, false).label).toBe('Created via UI')
  expect(publicationMethod('programmatic', true, false).label).toBe('Created via API / MCP')
  const wrapper = mount(PublicationMethodBadge, {
    props: { method: 'steward_ui', known: true, published: false },
  })
  expect(wrapper.text()).toBe('Created via UI')
  wrapper.unmount()
})

it('defaults release-viewer badges to published and preserves explicit proposal labels', async () => {
  // Vue boolean props need an explicit true default so omitted release context cannot become an unpublished badge.
  const wrapper = mount(PublicationMethodBadge, { props: { method: 'steward_ui', known: true } })
  expect(wrapper.text()).toBe('Steward-published')
  await wrapper.setProps({ published: false })
  expect(wrapper.text()).toBe('Created via UI')
  wrapper.unmount()
})
