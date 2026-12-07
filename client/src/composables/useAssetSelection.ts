import { shallowRef } from 'vue'

// Asset pickers retain checked rows when search filters or pages change.
export function useAssetSelection<T extends { id: number }>() {
  const selected = shallowRef<T[]>([])
  const isSelected = (id: number) => selected.value.some((asset) => asset.id === id)
  const toggleSelection = (asset: T) => {
    selected.value = isSelected(asset.id)
      ? selected.value.filter((item) => item.id !== asset.id)
      : [...selected.value, asset]
  }
  return { selected, isSelected, toggleSelection }
}
