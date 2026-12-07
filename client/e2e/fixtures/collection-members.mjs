// Collection member requests return a page, while Glossary term lists return arrays.
export function businessTermsResponse(url, items) {
  if (url.searchParams.get('paged') !== 'true') return items
  const kindCounts = {}
  const statusCounts = {}
  for (const { kind, status } of items) {
    kindCounts[kind] = (kindCounts[kind] ?? 0) + 1
    statusCounts[status] = (statusCounts[status] ?? 0) + 1
  }
  return {
    items,
    total: items.length,
    kind_counts: kindCounts,
    status_counts: statusCounts,
    origin_counts: { local: items.length, imported: 0 },
    used_in_counts: { used: 0, unused: items.length },
    owners: [],
    letters: [],
  }
}
