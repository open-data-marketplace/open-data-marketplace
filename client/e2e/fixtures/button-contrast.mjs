import { readdir, readFile } from 'node:fs/promises'
import { dirname, resolve } from 'node:path'
import { parse, compileStyle } from '@vue/compiler-sfc'
import { baseParse } from '@vue/compiler-dom'

// Inventory actual template controls and their ancestor classes so scoped state rules stay exercised.
export async function buttonInventory(directory = 'src') {
  const entries = await readdir(directory, { withFileTypes: true })
  const files = (
    await Promise.all(
      entries.map(async (entry) => {
        const path = `${directory}/${entry.name}`
        return entry.isDirectory() ? buttonInventory(path) : path.endsWith('.vue') ? [path] : []
      }),
    )
  ).flat()
  return files
}

export async function renderButtonInventory(page) {
  // Use the shipped baseline, including App's global button defaults, without mounting business actions.
  const styles = await Promise.all(
    ['tokens', 'themes', 'reset', 'typography', 'utilities', 'marketplace'].map((name) =>
      readFile(`src/styles/${name}.css`, 'utf8'),
    ),
  )
  // Component script imports supply shared styles that do not appear in the SFC style blocks.
  const importedStyles = new Set()
  const app = parse(await readFile('src/App.vue', 'utf8')).descriptor
  const samples = []
  const files = await buttonInventory()
  const componentScope = (name) =>
    `data-v-audit${files.findIndex((file) => file.endsWith(`/${name}.vue`))}`
  for (const [index, file] of files.entries()) {
    const { descriptor } = parse(await readFile(file, 'utf8'))
    if (!descriptor.template) continue
    const scope = `data-v-audit${index}`
    for (const script of [descriptor.script, descriptor.scriptSetup]) {
      for (const [, path] of (script?.content ?? '').matchAll(
        /^\s*import\s+['"](\.[^'"]+\.css)['"]/gm,
      )) {
        const filename = resolve(dirname(file), path)
        if (importedStyles.has(filename)) continue
        styles.push(await readFile(filename, 'utf8'))
        importedStyles.add(filename)
      }
    }
    for (const style of descriptor.styles) {
      const filename = style.src ? resolve(dirname(file), style.src) : file
      const source = style.src ? await readFile(filename, 'utf8') : style.content
      styles.push(
        style.scoped ? compileStyle({ source, filename, id: scope, scoped: true }).code : source,
      )
    }
    const tree = baseParse(descriptor.template.content)
    // Static and conditional classes cover alternate variants without changing application state.
    const attrs = (node, conditional = false) =>
      node.props
        ?.map((prop) => {
          if (
            prop.type === 6 &&
            ['class', 'role', 'aria-label', 'title', 'type'].includes(prop.name)
          )
            return `${prop.name}="${prop.value?.content ?? ''}"`
          if (conditional && prop.type === 7 && prop.arg?.content === 'class') {
            const names = [...(prop.exp?.content ?? '').matchAll(/['"]([\w -]+)['"]/g)]
              .map((match) => match[1])
              .join(' ')
            return `data-extra-class="${names}"`
          }
          return ''
        })
        .join(' ') ?? ''
    function walk(node, ancestors = []) {
      // Preserve ancestor backgrounds and selectors, but remove layout constraints from the specimen gallery.
      if (node.type !== 1) {
        node.children?.forEach((child) => walk(child, ancestors))
        return
      }
      const isControl =
        node.tag === 'button' ||
        node.tag === 'summary' ||
        node.props.some((prop) => prop.name === 'role' && prop.value?.content === 'button') ||
        (node.tag === 'a' &&
          node.props.some(
            (prop) => prop.name === 'class' && /button/.test(prop.value?.content ?? ''),
          ))
      if (isControl) {
        for (const selected of [false, true]) {
          const wrappers = ancestors.filter((parent) => parent.tag !== 'template')
          // Preserve list tags for selectors that distinguish a rule from its list container.
          const wrapperTag = ({ tag }) => (['ul', 'ol', 'li'].includes(tag) ? tag : 'div')
          const open = wrappers
            .map((parent) => {
              // Shared navigation owns its slot controls' palette as well as their geometry.
              let attributes = attrs(parent)
              if (['MarketplacePageNavigation', 'MarketplaceFilterPanel'].includes(parent.tag)) {
                // Shared filter slots inherit their readable palette from the panel's real root.
                const rootClass =
                  parent.tag === 'MarketplaceFilterPanel'
                    ? 'marketplace-filter-panel'
                    : 'marketplace-page-navigation'
                attributes = attributes.includes('class="')
                  ? attributes.replace('class="', `class="${rootClass} `)
                  : `${attributes} class="${rootClass}"`
                attributes += ` ${componentScope(parent.tag)}`
              }
              return `<${wrapperTag(parent)} ${scope} ${attributes} data-audit-wrapper>`
            })
            .join('')
          function contents(child) {
            // Retain nested text colors; shared badges own their own contrasting foregrounds.
            if (child.type === 2)
              return child.content.replaceAll('&', '&amp;').replaceAll('<', '&lt;')
            if (child.type === 5) return 'Action'
            if (child.type !== 1) return ''
            if (child.tag === 'template') return child.children.map(contents).join('')
            if (child.tag === 'EntityIconBadge')
              return `<span ${scope} ${componentScope(child.tag)} class="entity-icon-badge">${icon}</span>`
            if (child.tag === 'MarketplaceStatusBadge')
              return `<span ${scope} ${componentScope(child.tag)} class="marketplace-status-badge marketplace-status-badge--neutral">Status</span>`
            if (/^[A-Z]/.test(child.tag) || child.tag === 'component' || child.tag === 'svg') {
              const classes =
                child.props.find((prop) => prop.type === 6 && prop.name === 'class')?.value
                  ?.content ?? ''
              return icon.replace('class="icon"', `class="icon ${classes}"`)
            }
            if (['input', 'img', 'br'].includes(child.tag)) return ''
            return `<${child.tag} ${scope} ${attrs(child)}>${child.children.map(contents).join('')}</${child.tag}>`
          }
          const icon = `<svg ${scope} class="icon" aria-hidden="true" width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor"><path d="M2 8h12"/></svg>`
          const tag = node.tag === 'summary' ? 'summary' : 'button'
          const close = wrappers
            .map((parent) => `</${wrapperTag(parent)}>`)
            .reverse()
            .join('')
          samples.push(
            `${open}<${tag} ${scope} ${attrs(node, selected)} data-audit-source="${file}:${descriptor.template.loc.start.line + node.loc.start.line - 1}" ${selected ? 'aria-pressed="true" aria-selected="true" aria-current="page"' : ''}>${node.children.map(contents).join('')}</${tag}>${close}`,
          )
        }
      }
      node.children?.forEach((child) => walk(child, [...ancestors, node]))
    }
    walk(tree)
  }
  await page.goto('/')
  await page.setContent(`<html><head></head><body><div id="specimens"></div></body></html>`)
  await page.addStyleTag({
    content: [...styles, ...app.styles.map((style) => style.content)].join('\n'),
  })
  await page.locator('#specimens').evaluate((root, html) => {
    root.innerHTML = html
    root
      .querySelectorAll('[data-extra-class]')
      .forEach((element) =>
        element.classList.add(...element.dataset.extraClass.split(' ').filter(Boolean)),
      )
  }, samples.join(''))
  // Layout is deliberately neutralized only in the isolated inventory; colors remain production CSS.
  await page.addStyleTag({
    content:
      '[data-audit-wrapper] { display:block !important; position:static !important; width:auto !important; height:auto !important; min-height:0 !important; padding:4px !important; margin:0 !important; overflow:visible !important; transform:none !important; } [data-audit-source] { position:static !important; display:inline-flex !important; visibility:visible !important; transition:none !important; animation:none !important; }',
  })
}

const sessions = new WeakMap()

export async function forceButtonState(page, state) {
  // Browser pseudo states exercise real CSS without invoking destructive or submitting actions.
  let session = sessions.get(page)
  if (!session) {
    session = await page.context().newCDPSession(page)
    await session.send('DOM.enable')
    await session.send('CSS.enable')
    sessions.set(page, session)
  }
  const { root } = await session.send('DOM.getDocument', { depth: 0 })
  const { nodeIds } = await session.send('DOM.querySelectorAll', {
    nodeId: root.nodeId,
    selector: 'button, [role="button"], a.button, summary',
  })
  await Promise.all(
    nodeIds.map((nodeId) =>
      session.send('CSS.forcePseudoState', {
        nodeId,
        forcedPseudoClasses:
          state === 'default'
            ? []
            : state === 'focus'
              ? ['focus', 'focus-visible']
              : state === 'active'
                ? ['hover', 'active']
                : ['hover'],
      }),
    ),
  )
  // Finish visual transitions only; a paused fixture clock must not stall a contrast measurement.
  await page.evaluate(() => {
    for (const animation of document.getAnimations())
      if (animation.effect?.getTiming().iterations !== Infinity) animation.finish()
  })
}

export async function buttonContrasts(
  page,
  selector = 'button, [role="button"], a.button, summary',
) {
  // Navigation disclosures can measure ordinary links with the same text/icon contrast rules.
  return page.locator(selector).evaluateAll((elements) => {
    // Composite translucent foregrounds and ancestor backgrounds in sRGB before WCAG luminance.
    const probe = document.createElement('canvas').getContext('2d', { willReadFrequently: true })
    const colors = new Map()
    const rgba = (value) => {
      // Let the browser resolve modern CSS colors, including color-mix(), into sRGB channels.
      if (!colors.has(value)) {
        probe.clearRect(0, 0, 1, 1)
        probe.fillStyle = value
        probe.fillRect(0, 0, 1, 1)
        const [r, g, b, alpha] = probe.getImageData(0, 0, 1, 1).data
        colors.set(value, [r, g, b, alpha / 255])
      }
      return colors.get(value)
    }
    const over = (front, back) => {
      const alpha = front[3] + back[3] * (1 - front[3])
      return [0, 1, 2]
        .map((i) =>
          alpha ? (front[i] * front[3] + back[i] * back[3] * (1 - front[3])) / alpha : 0,
        )
        .concat(alpha)
    }
    const pixel = (element, foreground = null, stop = 0) => {
      // Apply group opacity while compositing from the control through every ancestor.
      let color = foreground ?? [0, 0, 0, 0]
      for (let current = element; current; current = current.parentElement) {
        const style = getComputedStyle(current)
        // Inspect both ends of CSS-only gradients; ignoring them falsely treats glass pills as transparent.
        const stops = !style.backgroundImage.includes('url(')
          ? style.backgroundImage.match(/rgba?\([^)]*\)/g)
          : null
        if (stops?.length) color = over(color, rgba(stops[stop ? stops.length - 1 : 0]))
        color = over(color, rgba(style.backgroundColor))
        color[3] *= Number(style.opacity)
      }
      return over(color, [255, 255, 255, 1])
    }
    const luminance = (color) =>
      color
        .slice(0, 3)
        .map((value) => {
          const c = value / 255
          return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4
        })
        .reduce((sum, value, i) => sum + value * [0.2126, 0.7152, 0.0722][i], 0)
    const contrast = (a, b) => {
      const x = luminance(a),
        y = luminance(b)
      return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05)
    }
    return elements
      .filter(
        (element) =>
          element.getClientRects().length && getComputedStyle(element).visibility !== 'hidden',
      )
      .map((element) => {
        // Inspect each rendered text run and icon rather than assuming the root's inherited color.
        const runs = []
        const walker = document.createTreeWalker(element, NodeFilter.SHOW_TEXT)
        while (walker.nextNode()) {
          if (walker.currentNode.textContent.trim()) runs.push(walker.currentNode.parentElement)
        }
        runs.push(...element.querySelectorAll('svg, img'))
        const measures = runs
          .filter(
            (run) => run.getClientRects().length && getComputedStyle(run).visibility !== 'hidden',
          )
          .map((run) => {
            const style = getComputedStyle(run)
            const icon = run.matches('svg, img')
            const large =
              parseFloat(style.fontSize) >= 24 ||
              (parseFloat(style.fontSize) >= 18.66 && Number(style.fontWeight) >= 700)
            const ratio = Math.min(
              ...[0, 1].map((stop) =>
                contrast(pixel(run, rgba(style.color), stop), pixel(run, null, stop)),
              ),
            )
            return { ratio, minimum: icon || large ? 3 : 4.5, color: style.color }
          })
        const worst = measures.sort((a, b) => a.ratio / a.minimum - b.ratio / b.minimum)[0]
        const style = getComputedStyle(element)
        const ratio = worst?.ratio ?? 21
        return {
          source: element.dataset.auditSource,
          label: element.textContent.trim().slice(0, 65),
          classes: element.className,
          ratio,
          minimum: worst?.minimum ?? 4.5,
          disabled: element.matches(':disabled, [aria-disabled="true"]'),
          color: worst?.color ?? style.color,
          background: style.backgroundColor,
        }
      })
  })
}
