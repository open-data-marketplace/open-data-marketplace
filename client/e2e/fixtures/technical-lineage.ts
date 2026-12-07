import { createApp, h } from 'vue'
import AssetLineagePanel from '../../src/components/asset/AssetLineagePanel.vue'
import '../../src/styles/main.css'

createApp({
  render: () => h(AssetLineagePanel, { assetId: 5, assetType: 'table' }),
}).mount('#app')
