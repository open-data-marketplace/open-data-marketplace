import { defineConfig } from 'vitest/config'
import vue from '@vitejs/plugin-vue'

export default defineConfig({
  plugins: [vue()],
  test: {
    environment: 'jsdom',
    // Let Vue resolve external SFC styles before Vitest substitutes ordinary CSS imports.
    css: { include: [/\?vue&type=style&.*\bsrc=/] },
    include: ['src/**/*.test.ts'],
    maxWorkers: 4,
    setupFiles: ['./src/testSetup.ts'],
  },
})
