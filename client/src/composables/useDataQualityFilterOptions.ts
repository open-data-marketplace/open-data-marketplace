import { onScopeDispose, ref } from 'vue'
import { listAssetTypes } from '../services/assets'
import { listDomains } from '../services/domains'
import {
  listPublicExplorerSources,
  listSourceSystems,
  type SourceSystem,
} from '../services/sourceSystems'
import { anonymousVisitor } from '../services/accessState'
import type { AssetTypeListItem } from '../services/generated/asset_type_list_item'
import type { Domain } from '../services/generated/domain'

// Both source projections cap pages at 100. Limit parallel reads on large installations.
const pageSize = 100
const batchSize = 4

export function useDataQualityFilterOptions() {
  const assetTypes = ref<AssetTypeListItem[]>([])
  const domains = ref<Domain[]>([])
  const sourceSystems = ref<Pick<SourceSystem, 'id' | 'name'>[]>([])
  const optionsError = ref('')
  let active: AbortController | undefined
  // A departed inventory must stop enumerating source systems.
  onScopeDispose(() => active?.abort())
  async function loadOptions() {
    // A retry owns the complete choice list, including any subsequent pages.
    active?.abort()
    const controller = new AbortController()
    active = controller
    const { signal } = controller
    try {
      // Public quality filters use safe catalogue identities, not connector configuration.
      const isPublic = anonymousVisitor.value
      const loadSources = (offset: number) =>
        isPublic
          ? listPublicExplorerSources(offset, pageSize, signal)
          : listSourceSystems({ offset, limit: pageSize }, signal)
      const [typePage, domainRows, sources] = await Promise.all([
        listAssetTypes(),
        listDomains({ signal }),
        loadSources(0),
      ])
      if (signal.aborted) return
      const rows = [...sources.items]
      // Keep the API's ordering even when later pages arrive first. Publish only complete lists.
      for (let offset = pageSize; offset < sources.total; offset += batchSize * pageSize) {
        const pending = []
        for (let i = 0; i < batchSize && offset + i * pageSize < sources.total; i++) {
          pending.push(loadSources(offset + i * pageSize))
        }
        const pages = await Promise.all(pending)
        if (signal.aborted) return
        for (const page of pages) rows.push(...page.items)
      }
      assetTypes.value = typePage.items
      domains.value = domainRows
      sourceSystems.value = rows
      optionsError.value = ''
    } catch {
      if (signal.aborted) return
      // Stop siblings of a failed read without cancelling a replacement inventory.
      controller.abort()
      optionsError.value = 'Filter options could not be loaded.'
    }
  }
  return { assetTypes, domains, sourceSystems, optionsError, loadOptions }
}
