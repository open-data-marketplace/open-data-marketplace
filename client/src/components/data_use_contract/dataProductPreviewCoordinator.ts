import { ref } from 'vue'

export const activeDataProductPreviewId = ref<string | null>(null)

let nextPreviewId = 0
export function createDataProductPreviewId(): string {
  return `data-product-preview-${++nextPreviewId}`
}
