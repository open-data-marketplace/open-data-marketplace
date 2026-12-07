// @vitest-environment node
import { ESLint } from 'eslint'
import stylelint from 'stylelint'
import { describe, expect, it } from 'vitest'
import { format, resolveConfig } from 'prettier'
import { compileTemplate, parse } from 'vue/compiler-sfc'

it('keeps multi-statement Vue event handlers compilable after formatting', async () => {
  const filepath = 'src/App.vue'
  const options = await resolveConfig(filepath)
  const formatted = await format(
    '<template><button @click="close(); navigate(\'domains\')">Browse</button></template>',
    { ...options, filepath },
  )
  const { descriptor } = parse(formatted)
  const result = compileTemplate({
    source: descriptor.template?.content ?? '',
    filename: filepath,
    id: 'formatting-regression',
  })
  expect(result.errors).toEqual([])
  expect(result.code).toContain('navigate')
})

describe('Vue ESLint configuration', () => {
  const eslint = new ESLint()

  it('accepts TypeScript bindings used in a Vue template', async () => {
    const [result] = await eslint.lintText(
      '<script setup lang="ts">const label: string = "Marketplace"</script>' +
        '<template><button>{{ label }}</button></template>',
      { filePath: 'src/App.vue' },
    )
    expect(result.messages).toEqual([])
    // The first lint initializes the typed Vue project while other CI workers run.
  }, 60_000)

  it('reports template errors and TypeScript errors in the same SFC', async () => {
    const [result] = await eslint.lintText(
      '<script setup lang="ts">const label: any = "Marketplace"</script>' +
        '<template><button id="first" id="second">{{ label }}</button></template>',
      { filePath: 'src/App.vue' },
    )
    expect(result.messages.map((message) => message.ruleId)).toEqual(
      expect.arrayContaining(['vue/no-duplicate-attributes', '@typescript-eslint/no-explicit-any']),
    )
  })

  it.each([
    ['src/main.ts', ''],
    ['src/App.vue', 'script'],
    ['src/App.vue', 'script setup'],
  ])('applies type-aware rules to %s %s', async (filePath, tag) => {
    const script = 'const promise: Promise<void> = Promise.resolve(); promise;'
    const code = tag ? `<${tag} lang="ts">${script}</script><template><div /></template>` : script
    const [result] = await eslint.lintText(code, { filePath })
    expect(result.messages.map((message) => message.ruleId)).toContain(
      '@typescript-eslint/no-floating-promises',
    )
    expect(result.messages.some((message) => message.fatal)).toBe(false)
  })

  it.each(['src/main.ts', 'src/App.vue'])(
    'keeps correctness rules active for %s',
    async (filePath) => {
      // ESLint permits missing flat config entries in its public API.
      const config = await eslint.calculateConfigForFile(filePath)
      expect.assert(config?.rules)
      const parserOptions = config.languageOptions?.parserOptions as { projectService?: boolean }
      for (const rule of [
        'no-explicit-any',
        'no-unused-vars',
        'no-unnecessary-type-constraint',
        'await-thenable',
        'no-floating-promises',
        'no-misused-promises',
        'no-duplicate-type-constituents',
        'no-unnecessary-type-assertion',
      ]) {
        expect(config.rules[`@typescript-eslint/${rule}`][0]).toBe(2)
      }
      expect(parserOptions?.projectService).toBe(true)
      if (filePath.endsWith('.vue')) {
        const parser = config.languageOptions?.parser as { meta?: { name?: string } }
        expect(parser?.meta?.name).toBe('vue-eslint-parser')
        expect(config.rules['vue/no-duplicate-attributes'][0]).toBe(2)
      }
      for (const rule of ['indent', 'quotes', 'semi', 'vue/html-indent', 'prettier/prettier']) {
        expect(config.rules[rule]?.[0] ?? 0).toBe(0)
      }
    },
  )
})

describe.each(['css', 'vue'])('Stylelint configuration for %s', (extension) => {
  function lint(code: string) {
    return stylelint.lint({
      code:
        extension === 'vue'
          ? `<script setup lang="ts">const size: string = "1rem"</script>
           <template><div>{{ size }}</div></template><style scoped>${code}</style>`
          : code,
      codeFilename: `src/LintFixture.${extension}`,
    })
  }

  it.each([
    ['.example { colr: red; }', 'property-no-unknown'],
    ['.example { display: definitely-invalid; }', 'declaration-property-value-no-unknown'],
    ['.example { color: red; color: red; }', 'declaration-block-no-duplicate-properties'],
    ['.example { width: mystery(1px); }', 'function-no-unknown'],
    ['.example { color: red;', 'CssSyntaxError'],
  ])('rejects %s', async (code, rule) => {
    const result = await lint(code)
    expect(result.errored).toBe(true)
    expect(result.results[0].warnings.map((warning) => warning.rule)).toContain(rule)
  })

  it('accepts existing naming and compact formatting', async () => {
    const result = await lint('.example__label { color: rgba(0, 0, 0, 0.5); margin: 0px 0px; }')
    expect(result.results[0].warnings).toEqual([])
    expect(result.errored).toBe(false)
  })
})

it('accepts Vue scoped styles, bindings, and multiple style blocks', async () => {
  const result = await stylelint.lint({
    code:
      '<script setup lang="ts">const size: string = "1rem"</script>' +
      '<template><div>{{ size }}</div></template>' +
      '<style scoped>.example :deep(.label) { width: v-bind(size); }</style>' +
      '<style>.other :global(.label) { color: red; }</style>',
    codeFilename: 'src/LintFixture.vue',
  })
  expect(result.results[0].warnings).toEqual([])
  expect(result.errored).toBe(false)
})

it('accepts Vue scoped selectors in shared component CSS', async () => {
  const result = await stylelint.lint({
    code: '.editor :deep(.label) { color: red; }',
    codeFilename: 'src/components/shared/lint-fixture.css',
  })
  expect(result.results[0].warnings).toEqual([])
  expect(result.errored).toBe(false)
})
