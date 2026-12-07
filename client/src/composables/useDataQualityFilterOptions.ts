import { ref } from 'vue'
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
  let sequence = 0
  async function loadOptions() {
    const request = ++sequence
    try {
      // Public quality filters use safe catalogue identities, not connector configuration.
      const loadSources = (offset: number) =>
        anonymousVisitor.value
          ? listPublicExplorerSources(offset, 100)
          : listSourceSystems({ offset, limit: 100 })
      const [typePage, domainRows, sources] = await Promise.all([
        listAssetTypes(),
        listDomains(),
        loadSources(0),
      ])
      const rows = [...sources.items]
      for (let next = rows.length; next < sources.total; next += 100)
        rows.push(...(await loadSources(next)).items)
      if (request !== sequence) return
      assetTypes.value = typePage.items
      domains.value = domainRows
      sourceSystems.value = rows
      optionsError.value = ''
    } catch {
      if (request === sequence) optionsError.value = 'Filter options could not be loaded.'
    }
  }
  return { assetTypes, domains, sourceSystems, optionsError, loadOptions }
}
