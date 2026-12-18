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
    active = new AbortController()
    const { signal } = active
    try {
      // Public quality filters use safe catalogue identities, not connector configuration.
      const isPublic = anonymousVisitor.value
      const loadSources = (offset: number) =>
        isPublic
          ? listPublicExplorerSources(offset, 100, signal)
          : listSourceSystems({ offset, limit: 100 }, signal)
      const [typePage, domainRows, sources] = await Promise.all([
        listAssetTypes(),
        listDomains({ signal }),
        loadSources(0),
      ])
      if (signal.aborted) return
      const rows = [...sources.items]
      for (let next = rows.length; next < sources.total; next += 100) {
        const page = await loadSources(next)
        if (signal.aborted) return
        rows.push(...page.items)
      }
      assetTypes.value = typePage.items
      domains.value = domainRows
      sourceSystems.value = rows
      optionsError.value = ''
    } catch {
      if (!signal.aborted) optionsError.value = 'Filter options could not be loaded.'
    }
  }
  return { assetTypes, domains, sourceSystems, optionsError, loadOptions }
}
