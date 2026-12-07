import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

export default defineConfig({
  plugins: [vue()],
  optimizeDeps: {
    // Open lineage with the same Vue runtime as the catalogue, even when its graph loads later.
    include: ['vue', '@vue-flow/core'],
  },
  // Keep built files separate from the existing /assets API routes.
  build: {
    assetsDir: 'static',
    manifest: true,
    rolldownOptions: {
      output: {
        codeSplitting: {
          // Shared bundler helpers must not pull an otherwise deferred graph into the shell.
          groups: [
            // A single Vue runtime avoids duplicate compressed scaffolding as policy-aware screens share more helpers.
            {
              name: 'vue',
              test: /node_modules\/(?:vue|@vue\/(?:runtime-core|runtime-dom|reactivity|shared))\//,
              entriesAware: false,
              includeDependenciesRecursively: false,
            },
            { name: 'vendor', test: /node_modules/, entriesAware: true },
            // Keep the small shared contribution guard and notice together on deferred authoring screens.
            {
              name: 'contributions',
              test: /\/(?:useContribution(?:Access|DomainOptions)\.ts|ContributionNotice\.vue)(?:\?|$)/,
              entriesAware: false,
              includeDependenciesRecursively: false,
            },
          ],
        },
      },
    },
  },
  server: {
    host: '0.0.0.0',
    port: 8080,
    strictPort: true,
    proxy: {
      '/api': {
        target: process.env.MARKETPLACE_API_TARGET ?? 'http://127.0.0.1:8000',
        rewrite: (path) => path.replace(/^\/api/, ''),
      },
    },
  },
})
