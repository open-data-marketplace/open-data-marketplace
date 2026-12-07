export function anchoredPanel(
  anchor: DOMRect,
  width: number,
  height: number,
  margin: number,
  gap: number,
  preferBelow = false,
) {
  const above = Math.max(0, anchor.top - margin - gap)
  const below = Math.max(0, innerHeight - anchor.bottom - margin - gap)
  const up = preferBelow ? height > below && above > below : height <= above || above > below
  const maxHeight = up ? above : below
  const left = Math.max(margin, Math.min(anchor.left, innerWidth - width - margin))
  return {
    placement: up ? 'above' : 'below',
    style: {
      left: `${left}px`,
      top: `${up ? Math.max(margin, anchor.top - gap - Math.min(height, maxHeight)) : anchor.bottom + gap}px`,
      maxHeight: `${maxHeight}px`,
    },
    arrow: {
      left: `${Math.max(margin, Math.min(width - margin, anchor.left + anchor.width / 2 - left))}px`,
    },
  }
}
