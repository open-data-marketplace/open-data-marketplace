import { afterEach, beforeEach, vi } from 'vitest'
import type { AuthorizationResource, CapabilityContext } from './services/authorization'
import type { EffectiveCapabilities } from './services/generated/effective_capabilities'
import type { EffectiveCapabilitiesPage } from './services/generated/effective_capabilities_page'

const capabilityMocks = vi.hoisted(() => {
  const allowedCapabilities = {
    contribution_restriction: null,
    manage_logical_mappings: true,
    manage_classification: true,
    access_filter_groups: true,
    read: true,
    read_contribution_history: true,
    create: true,
    edit: true,
    edit_description: true,
    scan: true,
    delete: true,
    publish: true,
    archive: true,
    restore: true,
    manage_relationships: true,
    manage_ownership: false,
    manage_stewards: true,
    manage_assets: true,
    certify: false,
    link_business_terms: true,
    submit_access_request: true,
    edit_pending_request: true,
    approve_access_request: true,
    reject_access_request: true,
  }
  const capabilitiesFor = (
    resourceType: AuthorizationResource,
  ): Required<EffectiveCapabilities> => ({
    resource_type: resourceType,
    ...allowedCapabilities,
  })
  return {
    capabilitiesFor,
    getEffectiveCapabilities: vi.fn(
      async (
        resourceType: AuthorizationResource,
        _context?: CapabilityContext,
      ): Promise<EffectiveCapabilities> => ({
        resource_type: resourceType,
        ...allowedCapabilities,
      }),
    ),
    getEffectiveCapabilitiesForResources: vi.fn(
      async (
        resourceType: AuthorizationResource,
        resourceIds: number[],
      ): Promise<EffectiveCapabilitiesPage> => ({
        resource_type: resourceType,
        items: resourceIds.map((resource_id) => ({
          resource_id,
          capabilities: { resource_type: resourceType, ...allowedCapabilities },
        })),
      }),
    ),
    getEffectiveCapabilitiesForDomains: vi.fn(
      async (
        resourceType: AuthorizationResource,
        domainIds: number[],
      ): Promise<EffectiveCapabilitiesPage> => ({
        resource_type: resourceType,
        items: domainIds.map((resource_id) => ({
          resource_id,
          capabilities: capabilityMocks.capabilitiesFor(resourceType),
        })),
      }),
    ),
  }
})

// Mock effective capability checks while allowing other authorization requests to use test fixtures.
vi.mock('./services/authorization', async (original) => ({
  ...(await original<typeof import('./services/authorization')>()),
  ...capabilityMocks,
}))

beforeEach(() => {
  // jsdom has no viewport to scroll when a page or form moves focus to its heading.
  vi.stubGlobal('scrollTo', vi.fn())
  vi.stubGlobal(
    'ResizeObserver',
    class {
      observe() {}
      unobserve() {}
      disconnect() {}
    },
  )
  // Domain-batch fixtures follow the same policy fixture as individual capabilities.
  capabilityMocks.getEffectiveCapabilitiesForDomains.mockImplementation(
    async (resourceType, domainIds) => ({
      resource_type: resourceType,
      items: await Promise.all(
        domainIds.map(async (resource_id) => ({
          resource_id,
          capabilities: await capabilityMocks.getEffectiveCapabilities(resourceType, {
            domainId: resource_id,
          }),
        })),
      ),
    }),
  )
  capabilityMocks.getEffectiveCapabilities.mockImplementation(async (resourceType) =>
    capabilityMocks.capabilitiesFor(resourceType),
  )
  capabilityMocks.getEffectiveCapabilitiesForResources.mockImplementation(
    async (resourceType, resourceIds) => ({
      resource_type: resourceType,
      items: resourceIds.map((resource_id) => ({
        resource_id,
        capabilities: capabilityMocks.capabilitiesFor(resourceType),
      })),
    }),
  )
})

afterEach(() => vi.clearAllMocks())

// Detail-page tests keep their existing API fixtures focused; Tag contracts are exercised in Tags.test.ts.
vi.mock('./services/tags', async (original) => ({
  ...(await original<typeof import('./services/tags')>()),
  getEntityTags: vi.fn(async () => []),
  getTagPermissions: vi.fn(async () => ({ can_assign: false, contexts: [] })),
}))

// Existing detail fixtures stay focused; Comments component and service tests exercise their own contracts.
vi.mock('./services/commentsApi', async (original) => ({
  ...(await original<typeof import('./services/commentsApi')>()),
  listComments: vi.fn(async () => ({
    items: [],
    total: 0,
    comment_count: 0,
    can_post: false,
    viewer_id: 0,
    viewer_name: '',
  })),
}))

// jsdom lacks native dialog methods; browser tests verify focus trapping with the real implementation.
if (typeof HTMLDialogElement !== 'undefined' && !HTMLDialogElement.prototype.showModal) {
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true
  }
  HTMLDialogElement.prototype.close = function () {
    this.open = false
  }
}
