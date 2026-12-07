import { flushPromises, mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import VocabularyGuidedEmptyState from './VocabularyGuidedEmptyState.vue'
import RelationshipGuideDialog from './RelationshipGuideDialog.vue'
import ConsistencyGuideDialog from './ConsistencyGuideDialog.vue'
import GlossaryBusinessTermGuideDialog from './GlossaryBusinessTermGuideDialog.vue'
import GlossaryDefinitionGuideDialog from './GlossaryDefinitionGuideDialog.vue'

describe('Vocabulary guided empty state', () => {
  it.each([false, true])(
    'explains the next steps and points readers to the tiles from a text-only help bar (Collection: %s)',
    (collectionContext) => {
      const wrapper = mount(VocabularyGuidedEmptyState, {
        props: { collectionContext },
        attachTo: document.body,
      })
      try {
        const heading = wrapper.get('h2')
        expect(wrapper.attributes('aria-labelledby')).toBe(heading.attributes('id'))
        expect(heading.text()).toBe(
          collectionContext ? 'This collection is empty' : 'This glossary is empty',
        )
        expect(wrapper.findAll('.guide-step h4').map((item) => item.text())).toEqual(
          collectionContext
            ? [
                'Add business objects',
                'Add business attributes',
                'Link with relationships',
                'Keep it consistent',
              ]
            : [
                'Add business terms',
                'Write clear definitions',
                'Link with relationships',
                'Keep it consistent',
              ],
        )
        expect(wrapper.findAll('.guide-step__number').map((item) => item.text())).toEqual([
          '1',
          '2',
          '3',
          '4',
        ])
        expect(wrapper.findAll('.guide-step button')).toHaveLength(4)
        expect(wrapper.findAll('.guide-step')[3]?.find('button').exists()).toBe(true)
        if (!collectionContext) {
          expect(wrapper.findAll('.guide-step')[0].find('button').exists()).toBe(true)
          expect(wrapper.findAll('.guide-step')[1].find('button').exists()).toBe(true)
        }
        expect(wrapper.findAll('em').map((item) => item.text())).toEqual(
          collectionContext
            ? [
                'Customer',
                'Customer Address',
                'Street Name',
                'Postal Code',
                'Customer Type',
                'is derived from',
                'is a kind of',
                'is part of',
                'is related to',
              ]
            : [
                'Customer',
                'Active Customer',
                'Customer Segment',
                'is derived from',
                'is a kind of',
                'is part of',
                'is related to',
              ],
        )
        expect(wrapper.get('.guided-empty-state__illustration').attributes('aria-hidden')).toBe(
          'true',
        )
        const help = wrapper.get('.guided-empty-state__help')
        expect(help.attributes('aria-labelledby')).toBe(help.get('h4').attributes('id'))
        expect(help.get('h4').text()).toBe('Need more guidance?')
        expect(help.get('p').text()).toBe(
          `Select the tiles above for more information about the different aspects of building a ${collectionContext ? 'collection' : 'glossary'}.`,
        )
        expect(help.find('button, a, [tabindex]').exists()).toBe(false)
        expect(document.body.querySelector('.vocabulary-guide')).toBeNull()
      } finally {
        wrapper.unmount()
      }
    },
  )

  it('teaches definition writing with illustrative, read-only Customer examples', async () => {
    const wrapper = mount(VocabularyGuidedEmptyState, { attachTo: document.body })
    const previousOverflow = document.body.style.overflow
    try {
      expect(wrapper.findComponent(GlossaryDefinitionGuideDialog).exists()).toBe(false)
      const tile = wrapper.findAll('.guide-step')[1]
      const trigger = tile.get('[aria-label="Learn more about writing clear business definitions"]')
      expect(trigger.attributes('type')).toBe('button')
      expect(trigger.attributes('aria-haspopup')).toBe('dialog')
      expect(trigger.attributes('aria-describedby')).toBe(tile.get('p').attributes('id'))
      expect(trigger.attributes('aria-expanded')).toBe('false')
      await trigger.trigger('click')
      await flushPromises()
      expect(wrapper.findComponent(GlossaryDefinitionGuideDialog).exists()).toBe(true)
      const dialog = wrapper.get<HTMLDialogElement>('dialog.definition-guide-dialog')
      expect(dialog.element.open).toBe(true)
      expect(dialog.attributes('aria-modal')).toBe('true')
      expect(document.getElementById(dialog.attributes('aria-labelledby')!)?.textContent).toBe(
        'Write clear definitions',
      )
      expect(document.getElementById(dialog.attributes('aria-describedby')!)?.textContent).toBe(
        'Explain the meaning, scope and context in simple business language',
      )
      expect(dialog.findAll('h3').map((heading) => heading.text())).toEqual([
        'Why clear definitions matter',
        'Guidelines for good definitions',
        'Example',
        'Tip',
      ])
      expect(dialog.get('.definition-guide-explanation p').text()).toContain(
        'reduces ambiguity, supports consistent use across the organization',
      )
      expect(dialog.findAll('.definition-guideline h4').map((heading) => heading.text())).toEqual([
        'Use business language',
        'Be clear and concise',
        'Explain the scope',
        'Add context where helpful',
      ])
      expect(dialog.get('.definition-guidelines').text()).toContain(
        'Clarify what is included and, when relevant, what is excluded.',
      )
      expect(dialog.get('.definition-example').attributes('aria-label')).toBe(
        'Illustrative Customer definition examples',
      )
      expect(
        dialog.findAll('.definition-example__case h4').map((heading) => heading.text()),
      ).toEqual(['Too technical', 'Clear and effective'])
      expect(dialog.findAll('.definition-example__term').map((term) => term.text())).toEqual([
        'Customer',
        'Customer',
      ])
      expect(
        dialog.findAll('.definition-example__definition').map((definition) => definition.text()),
      ).toEqual([
        'A party record in the CRM system representing an individual or legal entity with an active policy.',
        'A person or organisation that has, or may have, a contractual relationship with the organization to receive products or services.',
      ])
      expect(dialog.get('.definition-example__explanation').text()).toBe(
        'This definition uses technical or system-specific language and does not clearly explain the business meaning.',
      )
      expect(dialog.findAll('.definition-example__checks li').map((item) => item.text())).toEqual([
        'Uses clear business language',
        'Explains the meaning in a concise way',
        'Applicable across the organisation',
      ])
      expect(dialog.get('.definition-guide-tip p').text()).toBe(
        'A good definition answers: What is it? What is included? And, when relevant, what is excluded?',
      )
      expect(
        dialog.findAll('button').map((button) => button.text() || button.attributes('aria-label')),
      ).toEqual(['Close Write clear definitions', 'Got it'])
      expect(
        dialog
          .findAll('button')
          .some((button) => /open guide|save|create|edit|validate|generate/i.test(button.text())),
      ).toBe(false)
      expect(dialog.findAll('a').some((link) => /open guide/i.test(link.text()))).toBe(false)
      expect(dialog.find('input, select, textarea, a, [contenteditable="true"]').exists()).toBe(
        false,
      )
      expect(wrapper.findComponent(GlossaryBusinessTermGuideDialog).exists()).toBe(false)
      expect(wrapper.find('.collection-concept-guide').exists()).toBe(false)
      expect(trigger.attributes('aria-expanded')).toBe('true')
      expect(document.body.style.overflow).toBe('hidden')
      await dialog.get('.tag-dialog__footer button').trigger('click')
      await flushPromises()
      expect(wrapper.findComponent(GlossaryDefinitionGuideDialog).exists()).toBe(false)
      expect(trigger.attributes('aria-expanded')).toBe('false')
      expect(document.activeElement).toBe(trigger.element)
      expect(document.body.style.overflow).toBe(previousOverflow)
      expect(wrapper.get('.guided-empty-state__help').find('button').exists()).toBe(false)
    } finally {
      wrapper.unmount()
    }
  })

  it.each(['X', 'native Escape', 'backdrop'])(
    'restores the second Glossary tile after closing definition guidance with %s',
    async (method) => {
      const wrapper = mount(VocabularyGuidedEmptyState, { attachTo: document.body })
      const previousOverflow = document.body.style.overflow
      try {
        const trigger = wrapper.get(
          '[aria-label="Learn more about writing clear business definitions"]',
        )
        await trigger.trigger('click')
        await flushPromises()
        const dialog = wrapper.get('dialog.definition-guide-dialog')
        if (method === 'X')
          await dialog.get('[aria-label="Close Write clear definitions"]').trigger('click')
        else if (method === 'native Escape') await dialog.trigger('cancel')
        else await dialog.trigger('click')
        await flushPromises()
        expect(wrapper.findComponent(GlossaryDefinitionGuideDialog).exists()).toBe(false)
        expect(document.activeElement).toBe(trigger.element)
        expect(trigger.attributes('aria-expanded')).toBe('false')
        expect(document.body.style.overflow).toBe(previousOverflow)
      } finally {
        wrapper.unmount()
      }
    },
  )

  it('explains lightweight business meaning in Glossary-specific guidance without starting a workflow', async () => {
    const wrapper = mount(VocabularyGuidedEmptyState, { attachTo: document.body })
    const previousOverflow = document.body.style.overflow
    try {
      expect(wrapper.findComponent(GlossaryBusinessTermGuideDialog).exists()).toBe(false)
      const tile = wrapper.findAll('.guide-step')[0]
      const trigger = tile.get('[aria-label="Learn more about adding business terms"]')
      expect(trigger.attributes('type')).toBe('button')
      expect(trigger.attributes('aria-haspopup')).toBe('dialog')
      expect(trigger.attributes('aria-describedby')).toBe(tile.get('p').attributes('id'))
      expect(trigger.attributes('aria-expanded')).toBe('false')
      await trigger.trigger('click')
      await flushPromises()
      expect(wrapper.findComponent(GlossaryBusinessTermGuideDialog).exists()).toBe(true)
      const dialog = wrapper.get<HTMLDialogElement>('dialog.business-term-guide-dialog')
      expect(dialog.element.open).toBe(true)
      expect(dialog.attributes('aria-modal')).toBe('true')
      expect(document.getElementById(dialog.attributes('aria-labelledby')!)?.textContent).toBe(
        'Add business terms',
      )
      expect(document.getElementById(dialog.attributes('aria-describedby')!)?.textContent).toBe(
        'Define key business terminology for your glossary',
      )
      expect(dialog.get('h3').text()).toBe('What is a business term?')
      expect(dialog.text()).toContain('without going into technical or system-specific details')
      expect(dialog.text()).toContain(
        'add context to data, processes, policies and other business concepts',
      )
      expect(dialog.findAll('.business-term-practice h4').map((heading) => heading.text())).toEqual(
        [
          'Check before you create',
          'Use clear business language',
          'Provide a concise definition',
          'Add relevant context',
        ],
      )
      expect(dialog.get('.business-term-practices').text()).toContain(
        'Search existing glossaries to see whether the term already exists.',
      )
      expect(dialog.get('.business-term-practices').text()).toContain(
        'Include examples, synonyms or related terms where helpful.',
      )
      expect(dialog.findAll('dt').map((label) => label.text())).toEqual([
        'Business term',
        'Definition',
        'Examples',
        'Related terms',
        'Used in',
      ])
      expect(dialog.get('.business-term-example__term').text()).toBe('Active Customer')
      expect(dialog.get('.business-term-example__definition').text()).toBe(
        'A customer who currently has at least one active product or policy with the organization.',
      )
      expect(
        dialog.findAll('.business-term-example__card li').map((example) => example.text()),
      ).toEqual([
        'A customer with an active insurance policy',
        'A customer with an active investment product',
      ])
      expect(dialog.findAll('.business-term-example__chip').map((chip) => chip.text())).toEqual([
        'Customer',
        'Inactive Customer',
        'Customer Management',
        'Reporting',
      ])
      expect(dialog.get('.business-term-meaning h4').text()).toBe('Focus on business meaning')
      expect(dialog.get('.business-term-meaning p').text()).toBe(
        'Keep the definition business-oriented and avoid technical or system-specific details.',
      )
      expect(dialog.get('.business-term-guide-info h3').text()).toBe(
        'A well-defined glossary creates a shared understanding',
      )
      expect(dialog.get('.business-term-guide-info p').text()).toContain(
        'Consistent terminology helps people find, understand and use data and business concepts effectively across the organization.',
      )
      expect(
        dialog.findAll('button').map((button) => button.text() || button.attributes('aria-label')),
      ).toEqual(['Close Add business terms', 'Got it'])
      expect(dialog.findAll('button').some((button) => /open guide/i.test(button.text()))).toBe(
        false,
      )
      expect(dialog.findAll('a').some((link) => /open guide/i.test(link.text()))).toBe(false)
      expect(dialog.find('input, select, textarea, a, [contenteditable="true"]').exists()).toBe(
        false,
      )
      expect(dialog.find('.business-term-example__chips button').exists()).toBe(false)
      expect(wrapper.find('.collection-concept-guide').exists()).toBe(false)
      expect(trigger.attributes('aria-expanded')).toBe('true')
      expect(document.body.style.overflow).toBe('hidden')
      await dialog.get('.tag-dialog__footer button').trigger('click')
      await flushPromises()
      expect(wrapper.findComponent(GlossaryBusinessTermGuideDialog).exists()).toBe(false)
      expect(trigger.attributes('aria-expanded')).toBe('false')
      expect(document.activeElement).toBe(trigger.element)
      expect(document.body.style.overflow).toBe(previousOverflow)
      expect(wrapper.get('.guided-empty-state__help').find('button').exists()).toBe(false)
    } finally {
      wrapper.unmount()
    }
  })

  it.each(['X', 'native Escape', 'backdrop'])(
    'restores the first Glossary tile after closing Business Term guidance with %s',
    async (method) => {
      const wrapper = mount(VocabularyGuidedEmptyState, { attachTo: document.body })
      const previousOverflow = document.body.style.overflow
      try {
        const trigger = wrapper.get('[aria-label="Learn more about adding business terms"]')
        await trigger.trigger('click')
        await flushPromises()
        const dialog = wrapper.get('dialog.business-term-guide-dialog')
        if (method === 'X')
          await dialog.get('[aria-label="Close Add business terms"]').trigger('click')
        else if (method === 'native Escape') await dialog.trigger('cancel')
        else await dialog.trigger('click')
        await flushPromises()
        expect(wrapper.findComponent(GlossaryBusinessTermGuideDialog).exists()).toBe(false)
        expect(document.activeElement).toBe(trigger.element)
        expect(trigger.attributes('aria-expanded')).toBe('false')
        expect(document.body.style.overflow).toBe(previousOverflow)
      } finally {
        wrapper.unmount()
      }
    },
  )

  it.each([false, true])(
    'opens shared consistency guidance without guide actions or editing controls (Collection: %s)',
    async (collectionContext) => {
      const wrapper = mount(VocabularyGuidedEmptyState, {
        props: { collectionContext },
        attachTo: document.body,
      })
      const previousOverflow = document.body.style.overflow
      try {
        const trigger = wrapper
          .findAll('.guide-step')[3]
          .get('[aria-label="Learn more about keeping business concepts consistent"]')
        expect(trigger.attributes('type')).toBe('button')
        expect(trigger.attributes('aria-haspopup')).toBe('dialog')
        expect(trigger.attributes('aria-expanded')).toBe('false')
        await trigger.trigger('click')
        await flushPromises()
        expect(wrapper.findComponent(ConsistencyGuideDialog).exists()).toBe(true)
        const dialog = wrapper.get<HTMLDialogElement>('dialog.consistency-guide-dialog')
        expect(dialog.element.open).toBe(true)
        expect(dialog.attributes('aria-modal')).toBe('true')
        expect(document.getElementById(dialog.attributes('aria-labelledby')!)?.textContent).toBe(
          'Keep it consistent',
        )
        expect(document.getElementById(dialog.attributes('aria-describedby')!)?.textContent).toBe(
          'Use clear names and definitions, and check before adding new concepts',
        )
        expect(dialog.findAll('h3').map((heading) => heading.text())).toEqual([
          'Why consistency matters',
          'Good practices',
          'Example',
          'Need more guidance?',
        ])
        expect(dialog.findAll('.consistency-practice h4').map((heading) => heading.text())).toEqual(
          [
            'Check before you create',
            'Use clear and business-friendly names',
            'Provide a good definition',
            'Reuse instead of duplicate',
          ],
        )
        expect(dialog.get('.consistency-guide-quote').text()).toContain(
          'A consistent business vocabulary helps people speak the same language',
        )
        expect(dialog.get('.consistency-guide-practices').text()).toContain(
          'Search existing collections and glossaries',
        )
        expect(dialog.get('.consistency-guide-practices').text()).toContain(
          'Reuse or reference existing terms, objects and attributes',
        )
        const examples = dialog.findAll('.consistency-example-section')
        expect(examples[0].get('h4').text()).toBe('Avoid duplicates')
        expect(
          examples[0].findAll('.consistency-example-record').map((record) => record.text()),
        ).toEqual(['CustomerCollection: Sales', 'CustomerCollection: Marketing'])
        expect(examples[0].text()).toContain(
          'The same concept should not be created independently in multiple collections or glossaries.',
        )
        expect(examples[1].get('h4').text()).toBe('Better: reuse and reference')
        expect(examples[1].findAll('.consistency-example-record')).toHaveLength(1)
        expect(examples[1].get('.marketplace-status-badge').text()).toBe('Reused')
        expect(examples[1].text()).toContain(
          'Use the existing concept and reference it from another collection or glossary.',
        )
        expect(dialog.get('.consistency-guide-info').text()).toContain(
          'Follow the naming and modelling guidelines for examples and best practices.',
        )
        expect(
          dialog
            .findAll('button')
            .map((button) => button.text() || button.attributes('aria-label')),
        ).toEqual(['Close Keep it consistent', 'Got it'])
        expect(dialog.findAll('button').some((button) => /open guide/i.test(button.text()))).toBe(
          false,
        )
        expect(dialog.findAll('a').some((link) => /open guide/i.test(link.text()))).toBe(false)
        expect(dialog.find('input, select, textarea, a, .lucide-external-link').exists()).toBe(
          false,
        )
        expect(dialog.find('.consistency-guide-info button').exists()).toBe(false)
        expect(wrapper.findComponent(RelationshipGuideDialog).exists()).toBe(false)
        expect(wrapper.find('.collection-concept-guide').exists()).toBe(false)
        expect(trigger.attributes('aria-expanded')).toBe('true')
        expect(document.body.style.overflow).toBe('hidden')
        await dialog.get('.tag-dialog__footer button').trigger('click')
        await flushPromises()
        expect(wrapper.findComponent(ConsistencyGuideDialog).exists()).toBe(false)
        expect(trigger.attributes('aria-expanded')).toBe('false')
        expect(document.activeElement).toBe(trigger.element)
        expect(document.body.style.overflow).toBe(previousOverflow)
        expect(wrapper.get('.guided-empty-state__help').find('button').exists()).toBe(false)
      } finally {
        wrapper.unmount()
      }
    },
  )

  it.each([
    [false, 'X'],
    [false, 'native Escape'],
    [false, 'backdrop'],
    [true, 'X'],
    [true, 'native Escape'],
    [true, 'backdrop'],
  ] as const)(
    'restores the fourth tile after closing consistency guidance (Collection: %s, %s)',
    async (collectionContext, method) => {
      const wrapper = mount(VocabularyGuidedEmptyState, {
        props: { collectionContext },
        attachTo: document.body,
      })
      const previousOverflow = document.body.style.overflow
      try {
        const trigger = wrapper.get(
          '[aria-label="Learn more about keeping business concepts consistent"]',
        )
        await trigger.trigger('click')
        await flushPromises()
        const dialog = wrapper.get('dialog.consistency-guide-dialog')
        if (method === 'X')
          await dialog.get('[aria-label="Close Keep it consistent"]').trigger('click')
        else if (method === 'native Escape') await dialog.trigger('cancel')
        else await dialog.trigger('click')
        await flushPromises()
        expect(wrapper.findComponent(ConsistencyGuideDialog).exists()).toBe(false)
        expect(document.activeElement).toBe(trigger.element)
        expect(trigger.attributes('aria-expanded')).toBe('false')
        expect(document.body.style.overflow).toBe(previousOverflow)
      } finally {
        wrapper.unmount()
      }
    },
  )

  it.each([false, true])(
    'opens the same generic relationship guidance without creating relationships (Collection: %s)',
    async (collectionContext) => {
      const wrapper = mount(VocabularyGuidedEmptyState, {
        props: { collectionContext },
        attachTo: document.body,
      })
      const previousOverflow = document.body.style.overflow
      try {
        const trigger = wrapper.get('[aria-label="Learn more about linking with relationships"]')
        expect(trigger.attributes('type')).toBe('button')
        expect(trigger.attributes('aria-haspopup')).toBe('dialog')
        expect(trigger.attributes('aria-expanded')).toBe('false')
        await trigger.trigger('click')
        await flushPromises()
        expect(wrapper.findComponent(RelationshipGuideDialog).exists()).toBe(true)
        const dialog = wrapper.get<HTMLDialogElement>('dialog.relationship-guide-dialog')
        expect(dialog.element.open).toBe(true)
        expect(dialog.attributes('aria-modal')).toBe('true')
        expect(document.getElementById(dialog.attributes('aria-labelledby')!)?.textContent).toBe(
          'Link with relationships',
        )
        expect(document.getElementById(dialog.attributes('aria-describedby')!)?.textContent).toBe(
          'Connect business concepts using relationship types',
        )
        expect(dialog.findAll('thead th').map((cell) => cell.text())).toEqual([
          'Relationship type',
          'Description',
          'Inverse',
        ])
        expect(
          dialog
            .findAll('tbody tr')
            .map((row) => [
              row.get('strong').text(),
              row.get('code').text(),
              row.findAll('td')[0]?.text(),
              row.findAll('td')[1]?.text().replace('Inverse: ', ''),
            ]),
        ).toEqual([
          [
            'is derived from',
            'derived_from',
            'Indicates that the subject originates from or is based on the object.',
            'is source of',
          ],
          [
            'is a kind of',
            'is_a',
            'Indicates that the subject is a subtype or specialization of the object.',
            'has subtype',
          ],
          [
            'is part of',
            'part_of',
            'Indicates that the subject is a constituent part of the object.',
            'has part',
          ],
          [
            'is related to',
            'related_to',
            'Indicates a general association between the subject and the object.',
            'is related to',
          ],
        ])
        expect(
          dialog.findAll('[role="img"]').map((example) => example.attributes('aria-label')),
        ).toEqual([
          'Customer is a kind of Party',
          'Customer Address is part of Customer',
          'Customer Segment is derived from Customer Profile',
          'Customer is related to Agreement',
        ])
        expect(dialog.find('[aria-label="Examples in context"]').exists()).toBe(true)
        expect(
          dialog
            .findAll('.relationship-example__connector')
            .every((connector) => connector.attributes('aria-hidden') === 'true'),
        ).toBe(true)
        expect(dialog.get('.relationship-guide-callout h3').text()).toBe(
          'Choose the right relationship type',
        )
        expect(dialog.get('.relationship-guide-callout p').text()).toBe(
          'Select the relationship type that best matches the business meaning of the connection.',
        )
        expect(dialog.text()).not.toMatch(
          /HierarchicalAcyclic|Business Object|Business Attribute|Collection|Glossary/,
        )
        expect(wrapper.find('.collection-concept-guide').exists()).toBe(false)
        expect(trigger.attributes('aria-expanded')).toBe('true')
        expect(document.body.style.overflow).toBe('hidden')
        await dialog.get('.tag-dialog__footer button').trigger('click')
        await flushPromises()
        expect(wrapper.findComponent(RelationshipGuideDialog).exists()).toBe(false)
        expect(trigger.attributes('aria-expanded')).toBe('false')
        expect(document.activeElement).toBe(trigger.element)
        expect(document.body.style.overflow).toBe(previousOverflow)
      } finally {
        wrapper.unmount()
      }
    },
  )

  it.each([
    [false, 'X'],
    [false, 'native Escape'],
    [false, 'backdrop'],
    [true, 'X'],
    [true, 'native Escape'],
    [true, 'backdrop'],
  ] as const)(
    'dismisses generic guidance from either host (Collection: %s, %s)',
    async (collectionContext, method) => {
      const wrapper = mount(VocabularyGuidedEmptyState, {
        props: { collectionContext },
        attachTo: document.body,
      })
      const previousOverflow = document.body.style.overflow
      try {
        const trigger = wrapper.get('[aria-label="Learn more about linking with relationships"]')
        await trigger.trigger('click')
        await flushPromises()
        const dialog = wrapper.get('dialog.relationship-guide-dialog')
        if (method === 'X')
          await dialog.get('[aria-label="Close Link with relationships"]').trigger('click')
        else if (method === 'native Escape') await dialog.trigger('cancel')
        else await dialog.trigger('click')
        await flushPromises()
        expect(wrapper.findComponent(RelationshipGuideDialog).exists()).toBe(false)
        expect(document.activeElement).toBe(trigger.element)
        expect(trigger.attributes('aria-expanded')).toBe('false')
        expect(document.body.style.overflow).toBe(previousOverflow)
      } finally {
        wrapper.unmount()
      }
    },
  )
  it.each([
    {
      index: 0,
      label: 'Learn more about adding business objects',
      title: 'Add business objects',
      subtitle: 'Define the key business concepts in this domain',
      question: 'What is a business object?',
      definition: 'independent business meaning',
      examples: ['Customer', 'Customer Address', 'Product', 'Agreement', 'Claim', 'Employee'],
      callout: 'An object can be subordinate to another object.',
    },
    {
      index: 1,
      label: 'Learn more about adding business attributes',
      title: 'Add business attributes',
      subtitle: 'Describe the important characteristics of business objects',
      question: 'What is a business attribute?',
      definition: 'close to an atomic value',
      examples: [
        'Street Name',
        'House Number',
        'Postal Code',
        'City',
        'Country Code',
        'Customer Type',
      ],
      callout: 'An attribute describes one characteristic of an object.',
    },
  ])('explains $title without starting a creation flow', async (guide) => {
    const wrapper = mount(VocabularyGuidedEmptyState, {
      props: { collectionContext: true },
      attachTo: document.body,
    })
    const previousOverflow = document.body.style.overflow
    try {
      const trigger = wrapper.get(`[aria-label="${guide.label}"]`)
      const summary = wrapper.findAll('.guide-step p')[guide.index]
      expect(trigger.attributes('type')).toBe('button')
      expect(trigger.attributes('aria-describedby')).toBe(summary.attributes('id'))
      expect(trigger.attributes('aria-expanded')).toBe('false')
      await trigger.trigger('click')
      await flushPromises()
      const dialog = document.querySelector<HTMLDialogElement>('.collection-concept-guide')!
      expect(dialog.open).toBe(true)
      expect(dialog.getAttribute('aria-modal')).toBe('true')
      expect(document.getElementById(dialog.getAttribute('aria-labelledby')!)?.textContent).toBe(
        guide.title,
      )
      expect(document.getElementById(dialog.getAttribute('aria-describedby')!)?.textContent).toBe(
        guide.subtitle,
      )
      expect(dialog.querySelector('h3')?.textContent).toBe(guide.question)
      expect(dialog.textContent).toContain(guide.definition)
      expect(
        [...dialog.querySelectorAll('.concept-guide-examples li')].map((item) => item.textContent),
      ).toEqual(guide.examples)
      expect(dialog.querySelector('.concept-guide-callout')?.textContent).toContain(guide.callout)
      expect(
        [...dialog.querySelectorAll('.concept-guide-node--object strong')].map(
          (item) => item.textContent,
        ),
      ).toEqual(['Customer', 'Customer Address'])
      expect(
        [...dialog.querySelectorAll('.concept-guide-node--object span')].map(
          (item) => item.textContent,
        ),
      ).toEqual(['Business Object', 'Business Object'])
      expect(dialog.querySelector('.concept-guide-relationship')?.textContent).toBe('has')
      expect(dialog.textContent).not.toContain('is a kind of')
      expect(
        [...dialog.querySelectorAll('[aria-label="Business Attributes"] strong')].map(
          (item) => item.textContent,
        ),
      ).toEqual(['Street Name', 'House Number', 'Postal Code', 'City', 'Country Code'])
      expect(trigger.attributes('aria-expanded')).toBe('true')
      expect(document.body.style.overflow).toBe('hidden')
      dialog.querySelector<HTMLButtonElement>('.tag-dialog__footer button')!.click()
      await flushPromises()
      expect(document.querySelector('.collection-concept-guide')).toBeNull()
      expect(trigger.attributes('aria-expanded')).toBe('false')
      expect(document.activeElement).toBe(trigger.element)
      expect(document.body.style.overflow).toBe(previousOverflow)
    } finally {
      wrapper.unmount()
    }
  })

  it.each(['close button', 'native cancel', 'backdrop'])(
    'closes with %s and restores the Attribute tile and previous scrolling',
    async (method) => {
      const previousOverflow = document.body.style.overflow
      document.body.style.overflow = 'auto'
      const wrapper = mount(VocabularyGuidedEmptyState, {
        props: { collectionContext: true },
        attachTo: document.body,
      })
      try {
        const trigger = wrapper.get('[aria-label="Learn more about adding business attributes"]')
        await trigger.trigger('click')
        await flushPromises()
        const dialog = document.querySelector<HTMLDialogElement>('.collection-concept-guide')!
        if (method === 'close button')
          dialog
            .querySelector<HTMLButtonElement>('[aria-label="Close Add business attributes"]')!
            .click()
        else if (method === 'native cancel')
          dialog.dispatchEvent(new Event('cancel', { cancelable: true }))
        else dialog.click()
        await flushPromises()
        expect(document.querySelector('.collection-concept-guide')).toBeNull()
        expect(trigger.attributes('aria-expanded')).toBe('false')
        expect(document.activeElement).toBe(trigger.element)
        expect(document.body.style.overflow).toBe('auto')
      } finally {
        wrapper.unmount()
        document.body.style.overflow = previousOverflow
      }
    },
  )

  it('restores background scrolling when the Collection leaves the page with guidance open', async () => {
    const previousOverflow = document.body.style.overflow
    const wrapper = mount(VocabularyGuidedEmptyState, {
      props: { collectionContext: true },
      attachTo: document.body,
    })
    try {
      await wrapper.get('[aria-label="Learn more about adding business objects"]').trigger('click')
      await flushPromises()
      expect(document.body.style.overflow).toBe('hidden')
    } finally {
      wrapper.unmount()
    }
    expect(document.body.style.overflow).toBe(previousOverflow)
    expect(document.querySelector('.collection-concept-guide')).toBeNull()
  })
})
