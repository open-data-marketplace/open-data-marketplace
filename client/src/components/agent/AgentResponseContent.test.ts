import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import AgentResponseContent from './AgentResponseContent.vue'
import type { AgentEntity } from './agentExperience'

const entities: AgentEntity[] = [
  {
    entityType: 'data_product',
    id: 42,
    name: 'Customer Profile Data Product',
    description: 'A reusable customer profile.',
    domain: { id: 2, name: 'Customer' },
    status: 'published',
  },
  {
    entityType: 'data_product',
    id: 43,
    name: 'Customer Interaction Data Product',
    status: 'published',
  },
]

describe('AgentResponseContent', () => {
  it('links only Data Issue citations backed by current authorized cards', async () => {
    // A guessed or redacted issue reference must remain plain text without navigation.
    const issue: AgentEntity = {
      entityType: 'data_issue',
      id: 23,
      name: 'Synthetic issue',
      status: 'IN_PROGRESS',
    }
    const wrapper = mount(AgentResponseContent, {
      props: { answer: 'Known [data_issue:23]; unknown [data_issue:24].', entities: [issue] },
    })
    expect(wrapper.findAll('.agent-response-reference')).toHaveLength(1)
    await wrapper.get('a[href="#data-issues/23"]').trigger('click')
    expect(wrapper.emitted('navigate')).toEqual([['data-issues/23']])
    expect(wrapper.text()).toContain('[data_issue:24]')
    await wrapper.setProps({ entities: [] })
    expect(wrapper.findAll('a')).toHaveLength(0)
  })

  it('renders conversational Markdown as semantic, scoped rich text', () => {
    const wrapper = mount(AgentResponseContent, {
      props: {
        answer: [
          '# Marketplace findings',
          '',
          'A **trusted** answer with *emphasis* and `inline code`.',
          '',
          '1. **Customer Profile Data Product** [data_product:42]',
          '   - Governed profile with **customer identifiers**.',
          '   - Supports analytics use cases.',
          '2. Customer Interaction Data Product [2]',
          '',
          '- First supporting point',
          '- Second supporting point',
          '',
          '> Review the current catalogue details.',
          '',
          '```ts',
          'const ready = true',
          '```',
          '',
          '---',
        ].join('\n'),
        entities,
      },
    })

    expect(wrapper.find('h1').text()).toBe('Marketplace findings')
    expect(wrapper.findAll('strong')).toHaveLength(3)
    expect(wrapper.find('em').text()).toBe('emphasis')
    expect(wrapper.find('code').text()).toContain('inline code')
    expect(wrapper.find('ol > li').text()).toContain('Customer Profile Data Product [1]')
    expect(wrapper.find('ol ul li').text()).toContain('customer identifiers')
    expect(wrapper.findAll('.agent-response-prose > ul > li')).toHaveLength(2)
    expect(wrapper.find('blockquote').text()).toContain('Review the current catalogue details.')
    expect(wrapper.find('pre code').text()).toBe('const ready = true')
    expect(wrapper.find('hr').exists()).toBe(true)
    expect(wrapper.find('[aria-label="Source: Customer Profile Data Product"]').exists()).toBe(true)
    expect(wrapper.text()).not.toContain('**trusted**')
  })

  it('routes trusted citations and internal Marketplace links through the parent', async () => {
    const wrapper = mount(AgentResponseContent, {
      props: {
        answer:
          'Product [data_product:42], numbered source [2], and [catalogue page](#products/42).',
        entities,
      },
    })

    const references = wrapper.findAll('.agent-response-reference')
    expect(references).toHaveLength(2)
    expect(references.map((reference) => reference.text())).toEqual(['[1]', '[2]'])
    await references[0].trigger('click')
    await wrapper.get('a[href="#products/42"]').trigger('click')
    expect(wrapper.emitted('navigate')).toEqual([['products/42'], ['products/42']])
  })

  it('keeps safe external links usable and rejects executable markup and URLs', () => {
    const wrapper = mount(AgentResponseContent, {
      props: {
        answer: [
          '[Marketplace](https://example.com/catalogue)',
          '',
          '[unsafe](javascript:alert(1))',
          '',
          '<img src=x onerror="alert(1)">',
          '<script>alert(1)</script>',
        ].join('\n'),
        entities,
      },
    })

    const externalLink = wrapper.get('a[href="https://example.com/catalogue"]')
    expect(externalLink.attributes('target')).toBe('_blank')
    expect(externalLink.attributes('rel')).toBe('noopener noreferrer')
    expect(wrapper.find('a[href^="javascript:"]').exists()).toBe(false)
    expect(wrapper.find('img').exists()).toBe(false)
    expect(wrapper.find('script').exists()).toBe(false)
    expect(wrapper.find('[onerror]').exists()).toBe(false)
  })

  it('renders incomplete streaming Markdown safely and omits empty content', () => {
    const partial = mount(AgentResponseContent, {
      props: { answer: '**Customer Prof', entities },
    })
    expect(partial.text()).toContain('**Customer Prof')
    expect(partial.find('strong').exists()).toBe(false)

    const empty = mount(AgentResponseContent, { props: { answer: '', entities } })
    expect(empty.find('.agent-response-prose').exists()).toBe(false)
  })

  it('leaves citation-like text in code and unknown sources non-navigable', () => {
    const wrapper = mount(AgentResponseContent, {
      props: {
        answer:
          'Unknown [data_product:999].\n\n`[data_product:42]`\n\n```text\n[data_product:42]\n```',
        entities,
      },
    })

    expect(wrapper.findAll('.agent-response-reference')).toHaveLength(0)
    expect(wrapper.find('code').text()).toBe('[data_product:42]')
    expect(wrapper.find('pre code').text()).toBe('[data_product:42]')
    expect(wrapper.text()).toContain('[data_product:999]')
  })
})

it('renders authorized domain citations with readable labels and removes navigation after revocation', async () => {
  // Domain governance uses the same current-source contract as Product and ownership citations.
  const wrapper = mount(AgentResponseContent, {
    props: {
      answer: 'Customer governance [data_domain:11].',
      entities: [{ entityType: 'data_domain', id: 11, name: 'Customer', status: 'current' }],
    },
  })
  expect(wrapper.get('a').attributes('aria-label')).toBe('Source: Customer')
  expect(wrapper.get('a').attributes('href')).toBe('#domains/11')
  expect(wrapper.text()).not.toContain('[data_domain:11]')
  await wrapper.get('a').trigger('click')
  expect(wrapper.emitted('navigate')).toEqual([['domains/11']])
  await wrapper.setProps({ entities: [] })
  expect(wrapper.findAll('a')).toHaveLength(0)
})
