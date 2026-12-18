import assert from 'node:assert/strict'
import test from 'node:test'
import { initialFiles } from './initial-payload.mjs'

test('shared dependencies cannot pull deferred lineage or its worker into Discover', () => {
  // A tiny fixture must catch accidental preloading even below the byte budget.
  const panel = 'src/components/AssetLineagePanel.vue'
  const manifest = {
    shell: { file: 'shell.js', imports: ['common'], dynamicImports: [panel], css: ['shared.css'] },
    common: { file: 'common.js', css: ['shared.css'] },
    [panel]: { file: 'panel.js', imports: ['graph'] },
    graph: { file: 'graph.js', assets: ['static/elk-worker.min-example.js'] },
  }
  const load = () => initialFiles(manifest, ['shell'], 'Discover')
  assert.deepEqual(load(), new Set(['shell.js', 'shared.css', 'common.js']))
  manifest.common.imports = [panel]
  assert.throws(load, /eagerly loads detail/)
  manifest.common.imports = ['graph']
  assert.throws(load, /graph worker/)
})
