# User overview pagination

The administrator user overview (`#users`) now requests one page from `GET /admin/users` instead of downloading the workforce and filtering/slicing it in the browser. The existing table, pagination controls, disabled-user highlighting, editor and deletion dialog remain in use.

## API contract

`GET /admin/users` requires an enabled administrator session and returns:

```json
{
  "items": [],
  "total": 0,
  "catalogue_total": 0,
  "offset": 0,
  "limit": 25
}
```

- `offset`: nonnegative, default 0.
- `limit`: 1–100, default 25. The overview always requests 25.
- `search`: at most 255 characters, matched as literal text against usernames, names, emails, platform roles/labels and assigned or owned domain names.
- `role`: optional `guest` or `admin`.
- `domain_id`: optional positive domain ID; includes functional owners and domain responsibility holders.

Filters run before counting and pagination. Rows use stable user-ID ordering. `EXISTS` membership filters avoid duplicated rows/counts when a user has several responsibilities. Disabled accounts remain included. `total` counts all filtered matches, while `catalogue_total` counts all directory records; an unfiltered request reuses its matching count. User responsibilities load only for the selected page.

Search is debounced by 250 ms, limited to the API's accepted length, and resets to page one. Outstanding requests are aborted and stale responses ignored. Page navigation restores keyboard focus to the selected page button after loading. Role choices remain available when absent from the current page. Domains load once for the overview, rather than once per page. Successful deletion reloads counts and fills the current page; if it is now past the last page, the preceding available page is requested. Editing under active filters refreshes the server result so changed roles or responsibilities cannot leave a mismatched row behind.

The response changed from an array to the page envelope above. The client response type is generated from FastAPI OpenAPI with `npm run generate:managed-user-page`. No database migration is required.

## Scope and capacity

All remaining ownership forms now use `GET /users/search` through a shared server-search dropdown. Display pages use `GET /users/identities?ids=...`, with at most 100 explicit IDs per request and no responsibility relationships. Existing disabled owners remain visible, independently of the 20 enabled search results. Client lookups deduplicate referenced IDs and batch larger overview selections sequentially. The legacy authenticated `GET /users` array endpoint is also bounded (`offset=0`, `limit=25`, maximum 100); application screens no longer consume it. Administrative pagination retains the existing count-and-page contract.

The page-size limit is a request bound, not a production-capacity claim. Regression tests use 61 browser-fixture users and 64 isolated MySQL users to verify page boundaries and filters. These are not workforce/catalogue load tests. Search/discovery throughput, concurrent scans, generation capacity, and real deployment latency still need representative load testing.
