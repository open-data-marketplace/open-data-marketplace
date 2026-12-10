// Capitalize the display label without changing the lowercase registry identity.
export function tagDisplayName(name: string): string {
  return name.replace(/^./u, (initial) => initial.toUpperCase())
}
