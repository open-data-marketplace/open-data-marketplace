import { onMounted, onUnmounted } from 'vue'

let openDialogs = 0
let previousOverflow = ''

export function useDialogScrollLock() {
  // A nested editor shares the page lock with the dialog that opened it.
  onMounted(() => {
    if (openDialogs === 0) {
      previousOverflow = document.body.style.overflow
      document.body.style.overflow = 'hidden'
    }
    openDialogs++
  })
  // Navigation can tear down the whole tree in a different order from Escape.
  onUnmounted(() => {
    openDialogs--
    if (openDialogs === 0) document.body.style.overflow = previousOverflow
  })
}
