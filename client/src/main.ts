import { createApp } from 'vue'
import App from './App.vue'
import { applyBranding, branding, refreshBranding } from './services/branding'
import { initializeTheme } from './composables/useTheme'
import './styles/main.css'

initializeTheme()
// Apply the bundled palette before requesting installation settings.
applyBranding(branding.value)
// Load palette styles and resolve installation identity before rendering the first frame.
void Promise.all([import('./styles/branding-presets.css'), refreshBranding()]).then(() =>
  createApp(App).mount('#app'),
)
