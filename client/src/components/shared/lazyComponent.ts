import {
  defineAsyncComponent,
  defineComponent,
  h,
  ref,
  type AsyncComponentLoader,
  type Component,
} from 'vue'
import AsyncContentState from './AsyncContentState.vue'

export function lazyComponent<T extends Component>(loader: AsyncComponentLoader<T>): T {
  // Inline panels keep their own lightweight fallback instead of replacing the Marketplace content.
  return lazyComponentWithState(loader, AsyncContentState, 150)
}

export function createLazyRouteComponent(loadingState: Component) {
  // Route changes use the full transition only when a destination stays unavailable long enough to matter.
  return <T extends Component>(loader: AsyncComponentLoader<T>): T =>
    lazyComponentWithState(loader, loadingState, 200)
}

function lazyComponentWithState<T extends Component>(
  loader: AsyncComponentLoader<T>,
  loadingState: Component,
  delay: number,
): T {
  // Load content on demand and offer explicit recovery after a failed module download.
  const failed = ref(false)
  const loadingComponent = defineComponent({
    setup: () => () =>
      h(loadingState, {
        failed: failed.value,
        onReload: () => window.location.reload(),
      }),
  })
  return defineAsyncComponent({
    loader,
    delay,
    loadingComponent,
    onError() {
      // Browsers cache failed module imports; an explicit reload clears that failed module state.
      failed.value = true
    },
  })
}
