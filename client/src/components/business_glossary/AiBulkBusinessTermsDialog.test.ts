import { flushAsyncViews } from '../../testUtils'
import { mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import AiBulkBusinessTermsDialog from './AiBulkBusinessTermsDialog.vue'

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

function button(label: string): HTMLButtonElement {
  const found = [...document.body.querySelectorAll('button')].find((item) =>
    item.textContent?.includes(label),
  )
  if (!found) throw new Error(`Button not found: ${label}`)
  return found
}

function textarea(): HTMLTextAreaElement {
  const found = document.body.querySelector('textarea')
  if (!found) throw new Error('Source text input not found')
  return found
}

function checkbox(index = 0): HTMLInputElement {
  const found = document.body.querySelectorAll<HTMLInputElement>('input[type="checkbox"]')[index]
  if (!found) throw new Error(`Checkbox ${index} not found`)
  return found
}

afterEach(() => {
  document.body.innerHTML = ''
  vi.unstubAllGlobals()
})

describe('AiBulkBusinessTermsDialog', () => {
  it('reviews both business layer kinds and preserves their types when creating drafts', async () => {
    const suggestions = [
      {
        term: 'Insurance Policy',
        definition: 'An agreement defining insurance coverage.',
        kind: 'business_object',
        duplicate_status: 'new',
      },
      {
        term: 'Policy effective date',
        definition: 'The date policy coverage begins.',
        kind: 'business_attribute',
        duplicate_status: 'new',
      },
    ]
    const fetch = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse({ suggestions, total_suggestions: 2 }))
      .mockResolvedValueOnce(
        jsonResponse(
          suggestions.map((item, index) => ({
            ...item,
            id: index + 1,
            name: item.term,
          })),
        ),
      )
    vi.stubGlobal('fetch', fetch)
    const wrapper = mount(AiBulkBusinessTermsDialog, {
      props: { glossaryId: 20, collectionContext: true },
      attachTo: document.body,
    })
    try {
      await flushAsyncViews()
      expect(document.body.textContent).toContain('Add multiple objects & attributes (AI)')
      textarea().value = 'Each insurance policy has an effective date.'
      textarea().dispatchEvent(new Event('input', { bubbles: true }))
      await flushAsyncViews()
      button('Analyze text').click()
      await flushAsyncViews()
      expect(fetch.mock.calls[0]?.[1].body).toBe(
        JSON.stringify({
          source_text: 'Each insurance policy has an effective date.',
          scope: 'business_layer',
        }),
      )
      expect(
        [...document.body.querySelectorAll('th')].map((cell) => cell.textContent?.trim()),
      ).toContain('Type')
      expect(document.body.textContent).toContain('Business Object')
      expect(document.body.textContent).toContain('Business Attribute')
      button('All').click()
      await flushAsyncViews()
      button('Add 2 selected items').click()
      await flushAsyncViews()
      expect(JSON.parse(fetch.mock.calls[1]?.[1].body)).toEqual({
        terms: suggestions.map(({ term, definition, kind }) => ({ name: term, definition, kind })),
      })
      expect(document.body.textContent).toContain('Objects & attributes added successfully')
      expect(button('View Collection')).toBeDefined()
    } finally {
      wrapper.unmount()
    }
  })

  it('requires source text, reviews suggestions, adds only selected terms and shows success', async () => {
    const fetch = vi
      .fn()
      .mockResolvedValueOnce(
        jsonResponse({
          total_suggestions: 2,
          suggestions: [
            {
              term: 'Customer Journey',
              definition: 'The experience a customer has across interactions.',
              source_excerpt: 'customer experience',
              duplicate_status: 'new',
            },
            {
              term: 'Existing Concept',
              definition: 'A term that is already in this glossary.',
              source_excerpt: null,
              duplicate_status: 'possible_duplicate',
            },
          ],
        }),
      )
      .mockResolvedValueOnce(
        jsonResponse([
          {
            id: 41,
            glossary_id: 20,
            name: 'Customer Journey',
            definition: 'The experience a customer has across interactions.',
          },
        ]),
      )
    vi.stubGlobal('fetch', fetch)
    const wrapper = mount(AiBulkBusinessTermsDialog, {
      props: { glossaryId: 20 },
      attachTo: document.body,
    })
    try {
      await flushAsyncViews()
      expect(button('Analyze text').disabled).toBe(true)
      textarea().value = '   '
      textarea().dispatchEvent(new Event('input', { bubbles: true }))
      await flushAsyncViews()
      expect(button('Analyze text').disabled).toBe(true)

      textarea().value = 'A customer uses different channels to get service.'
      textarea().dispatchEvent(new Event('input', { bubbles: true }))
      await flushAsyncViews()
      expect(button('Analyze text').disabled).toBe(false)
      button('Analyze text').click()
      await flushAsyncViews()

      expect(document.body.textContent).toContain('We found 2 possible business terms')
      expect(checkbox(0).checked).toBe(false)
      expect(checkbox(1).disabled).toBe(true)
      button('All').click()
      await flushAsyncViews()
      expect(checkbox(0).checked).toBe(true)
      expect(button('Add 1 selected terms').disabled).toBe(false)
      button('None').click()
      await flushAsyncViews()
      expect(checkbox(0).checked).toBe(false)
      expect(button('Add 0 selected terms').disabled).toBe(true)
      button('All').click()
      await flushAsyncViews()

      button('Add 1 selected terms').click()
      await flushAsyncViews()
      expect(document.body.textContent).toContain('Business terms added successfully')
      expect(document.body.textContent).toContain('Customer Journey')
      expect(wrapper.emitted('completed')).toHaveLength(1)
      expect(fetch).toHaveBeenNthCalledWith(
        2,
        '/api/glossaries/20/business-terms/bulk',
        expect.objectContaining({
          method: 'POST',
          body: JSON.stringify({
            terms: [
              {
                name: 'Customer Journey',
                definition: 'The experience a customer has across interactions.',
              },
            ],
          }),
        }),
      )
    } finally {
      wrapper.unmount()
    }
  })

  it('preserves the source when analysis fails and when returning from review', async () => {
    const fetch = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse({ detail: 'AI analysis is unavailable.' }, 503))
      .mockResolvedValueOnce(
        jsonResponse({
          total_suggestions: 1,
          suggestions: [
            {
              term: 'Customer Journey',
              definition: 'The experience a customer has across interactions.',
              source_excerpt: null,
              duplicate_status: 'new',
            },
          ],
        }),
      )
    vi.stubGlobal('fetch', fetch)
    const wrapper = mount(AiBulkBusinessTermsDialog, {
      props: { glossaryId: 20 },
      attachTo: document.body,
    })
    try {
      await flushAsyncViews()
      textarea().value = 'A customer uses several channels.'
      textarea().dispatchEvent(new Event('input', { bubbles: true }))
      await flushAsyncViews()

      button('Analyze text').click()
      await flushAsyncViews()
      expect(document.body.textContent).toContain('AI analysis is unavailable.')
      expect(textarea().value).toBe('A customer uses several channels.')

      button('Analyze text').click()
      await flushAsyncViews()
      expect(document.body.textContent).toContain('Review and select business terms')
      button('Back to input').click()
      await flushAsyncViews()
      expect(textarea().value).toBe('A customer uses several channels.')
    } finally {
      wrapper.unmount()
    }
  })

  it('announces analysis and prevents dismissal while the request is pending', async () => {
    let finishAnalysis: (response: Response) => void = () => {}
    const pending = new Promise<Response>((resolve) => {
      finishAnalysis = resolve
    })
    vi.stubGlobal(
      'fetch',
      vi.fn(() => pending),
    )
    const wrapper = mount(AiBulkBusinessTermsDialog, {
      props: { glossaryId: 20 },
      attachTo: document.body,
    })
    try {
      await flushAsyncViews()
      textarea().value = 'A customer uses several channels.'
      textarea().dispatchEvent(new Event('input', { bubbles: true }))
      await flushAsyncViews()
      button('Analyze text').click()
      await flushAsyncViews()

      expect(document.body.textContent).toContain(
        'Analyzing your text and preparing suggestions...',
      )
      expect(button('Analyzing...').disabled).toBe(true)
      expect(
        document.body.querySelector<HTMLButtonElement>('[aria-label="Close dialog"]')?.disabled,
      ).toBe(true)
      expect(textarea().disabled).toBe(true)

      finishAnalysis(jsonResponse({ suggestions: [], total_suggestions: 0 }))
      await flushAsyncViews()
      expect(document.body.textContent).toContain('No new business terms were found')
    } finally {
      wrapper.unmount()
    }
  })
})
