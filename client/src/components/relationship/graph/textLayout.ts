const MAX_LINES = 2
const FONT = '600 13px system-ui, sans-serif'
let context: CanvasRenderingContext2D | null | undefined

function canvasContext(): CanvasRenderingContext2D | null {
  if (context !== undefined) return context
  context = null
  const jsdom = typeof navigator !== 'undefined' && navigator.userAgent.includes('jsdom')
  if (!jsdom && typeof document !== 'undefined') {
    context = document.createElement('canvas').getContext('2d')
    if (context) context.font = FONT
  }
  return context
}

export function measureText(text: string): number {
  const canvas = canvasContext()
  return canvas ? canvas.measureText(text).width : text.length * 7
}

export interface WrappedLabel {
  lines: string[]
  width: number
}

/** Wraps on word boundaries into at most two lines; only the last line is ellipsised. */
export function wrapLabel(label: string, maxWidth: number): WrappedLabel {
  const words = label.split(/\s+/).filter(Boolean)
  const lines: string[] = []
  let current = ''
  for (const word of words) {
    const candidate = current ? `${current} ${word}` : word
    if (!current || measureText(candidate) <= maxWidth) {
      current = candidate
    } else {
      lines.push(current)
      current = word
    }
  }
  if (current) lines.push(current)

  if (lines.length > MAX_LINES) {
    const rest = lines.splice(MAX_LINES - 1).join(' ')
    lines.push(rest)
  }
  const last = lines.length - 1
  if (last >= 0 && measureText(lines[last]) > maxWidth) {
    let text = lines[last]
    while (text.length > 1 && measureText(`${text}…`) > maxWidth) text = text.slice(0, -1)
    lines[last] = `${text.trimEnd()}…`
  }
  return { lines, width: Math.min(maxWidth, Math.max(0, ...lines.map(measureText))) }
}
