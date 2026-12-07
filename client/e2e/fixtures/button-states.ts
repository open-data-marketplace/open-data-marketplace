import { createApp } from 'vue'
import ButtonStates from './ButtonStates.vue'
import '../../src/styles/main.css'
// Include the production fallback styles alongside the actual shared components.
import '../../src/App.vue'
createApp(ButtonStates).mount('#app')
