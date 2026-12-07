import { expect, it, vi } from 'vitest'
import { request } from './auth'
import { changeCheckBusinessRule, deleteBusinessRule, listBusinessRules } from './businessRules'
vi.mock('./auth', () => ({ request: vi.fn() }))

it('unlinks only the reviewed evidence source through the versioned command', async () => {
  // An explicit null destination removes a link without selecting a replacement requirement.
  await changeCheckBusinessRule(7, { source_rule_id: 11, target_rule_id: null })
  expect(request).toHaveBeenLastCalledWith('/business-rules/checks/7', 'POST', {
    source_rule_id: 11,
    target_rule_id: null,
  })
})

it('deletes the reviewed draft version through the Business Rule endpoint', async () => {
  await deleteBusinessRule(7)
  expect(request).toHaveBeenLastCalledWith('/business-rules/7', 'DELETE')
})

it('sends server filters, including false, and omits Any', async () => {
  await listBusinessRules({
    search: 'a & b',
    has_logical_entities: false,
    has_logical_attributes: true,
    has_data_quality_checks: null,
    data_domain_id: 2,
    status: 'draft',
    offset: 25,
    limit: 25,
  })
  const calls = vi.mocked(request).mock.calls
  const [url, method] = calls[calls.length - 1]
  const params = new URL(String(url), 'http://localhost').searchParams
  expect(method).toBe('GET')
  expect(params.get('search')).toBe('a & b')
  expect(params.get('has_logical_entities')).toBe('false')
  expect(params.get('has_logical_attributes')).toBe('true')
  expect(params.has('has_data_quality_checks')).toBe(false)
  expect(params.get('data_domain_id')).toBe('2')
  expect(params.get('offset')).toBe('25')
})

it('keeps editor domain lookup separate from discovery and sends immutable version commands', async () => {
  const {
    listRuleManagementDomains,
    getBusinessRule,
    createBusinessRule,
    createBusinessRuleVersion,
    lookupRuleLinks,
  } = await import('./businessRules')
  await listRuleManagementDomains()
  expect(request).toHaveBeenLastCalledWith('/business-rules/management-domains', 'GET')
  await getBusinessRule(7)
  expect(request).toHaveBeenLastCalledWith('/business-rules/7', 'GET')
  const payload = {
    rule_key: 'POLICY',
    name: 'Dates',
    code: 'POL',
    rule_type: 'VALIDATION' as const,
    data_domain_id: 2,
    logical_entity_ids: [],
    logical_attribute_ids: [],
    data_quality_check_ids: [],
  }
  await createBusinessRule(payload)
  expect(request).toHaveBeenLastCalledWith('/business-rules', 'POST', payload)
  await createBusinessRuleVersion(7, { name: 'Revised', data_quality_check_ids: [] })
  expect(request).toHaveBeenLastCalledWith('/business-rules/7/versions', 'POST', {
    name: 'Revised',
    data_quality_check_ids: [],
  })
  const controller = new AbortController()
  await lookupRuleLinks('attributes', 'Policy & Customer', 25, controller.signal)
  expect(request).toHaveBeenLastCalledWith(
    '/business-rules/lookups/attributes?search=Policy+%26+Customer&offset=25&limit=25',
    'GET',
    undefined,
    undefined,
    controller.signal,
  )
})
