# Technical Lineage

[Marketplace guide](README.md) → [Data Assets](data-assets.md) → Technical Lineage

Technical lineage shows recorded data flow between technical assets. It helps you investigate where data comes from and which other objects may depend on it. Use it when assessing a source, discussing a change or tracing a question about a [Data Product](data-products.md) back to its underlying assets.

An arrow points from the **upstream source** to the **downstream object** that uses or derives data from it. One arrow is one **hop**. A path of three hops therefore connects four successive objects.

## Open the lineage canvas

1. Open **Data assets** and find a table or column. See [finding an asset](data-assets.md#find-a-data-asset).
2. Open its detail page and select **Lineage**.
3. Choose the direction, depth and, for a table, the asset level you want to investigate.
4. Select a node to inspect its details, or follow **Open data asset** to read the full catalogue record.

All signed-in users can view the available asset lineage. The current entry point is a table or column's detail page. The product editor's Lineage section is a placeholder; it does not provide the same canvas.

## Example: follow an account identifier

The screenshot below is captured from the running application, using the existing **Customer Analytics Unity Catalog** demonstration source. The starting asset is the `account_id` column in `customer_analytics.bronze_crm.accounts` (asset 3937).

![Live technical lineage canvas for the account_id column, with Downstream direction and Depth set to 3 hops.](screenshots/technical-lineage.png)

_Screenshot at a desktop viewport of 1536 × 1024 in the light theme. Depth is set to 3 hops. The recorded example reaches two hops and shows four nodes with three connections, including a branch. Three connections across a branched graph do not constitute a three-hop path. No lineage records were added for this capture._

To open the same example in this demonstration environment, navigate to the Data Asset whose qualified name ends in `bronze_crm/accounts/account_id`, then open **Lineage** and select **Downstream** with **3 hops**. The catalogue may differ in another environment.

| Distance from the starting asset | Recorded object                         | How to read it                                                |
| -------------------------------- | --------------------------------------- | ------------------------------------------------------------- |
| **Starting asset: 0 hops**       | `bronze_crm.accounts.account_id`        | The column from which this exploration begins.                |
| **1 hop**                        | `silver_crm.accounts.account_id`        | A directly downstream column.                                 |
| **1 hop**                        | `silver_crm.accounts.source_account_id` | A second direct downstream column, forming a separate branch. |
| **2 hops**                       | `gold_marketing.dim_account.account_id` | Reached through `silver_crm.accounts.account_id`.             |

The longest recorded path in this example is:

`bronze_crm.accounts.account_id` → `silver_crm.accounts.account_id` → `gold_marketing.dim_account.account_id`

The current catalogue has no recorded three-hop path. Selecting **3 hops** sets the maximum exploration distance; it does not create another dependency or imply that one exists. The graph returned for this example is not shortened by the service limit.

## Choose the question you want to answer

| Control                     | Business use                                                                                                                                  |
| --------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------- |
| **Upstream**                | Investigate which recorded objects contribute data to the starting asset.                                                                     |
| **Downstream**              | Explore objects that may be affected by a change to the starting asset.                                                                       |
| **Upstream and downstream** | Review both origins and onward dependencies around the same starting point. This is the initial direction.                                    |
| **Depth**                   | Limit how far to follow recorded connections. The canvas offers 1 through 5 hops and initially selects 3.                                     |
| **Asset level: Tables**     | Review recorded table-to-table data flow. Available when starting from a table.                                                               |
| **Asset level: Columns**    | Trace individual fields. When starting from a table, the exploration begins with its contained columns. A column asset opens at column level. |

For example, choose Upstream when discussing the origin of an identifier and Downstream when assessing which recorded consumers may depend on it. Depth counts data-flow connections, not the number of databases, schemas or visual stage headings.

Table and column lineage are separate recorded relationships. A column connection does not automatically create a table connection. An empty table view can therefore coexist with populated column lineage.

## Read and explore the canvas

The highlighted starting asset anchors the graph. Other nodes represent technical objects, with their names and available catalogue, schema or table context. Stage headings group objects around that starting point; arrows retain the upstream-to-downstream direction even when you explore upstream.

Select a node to inspect its **Details**, including its type, available source context and distance from the starting asset. Selection changes the inspected object without changing the starting asset. Use **Open data asset** to navigate to that object's record and start another exploration if needed.

For a selected table, the details panel also offers **Columns**. These are the table's contained column assets; listing them does not assert that every column has recorded lineage.

Pan or zoom within the canvas to inspect the graph. **Expand graph** provides more space; **Exit expanded view** returns to the page. These controls change the view rather than the catalogue relationships.

### Search, refresh and export

- **Search graph** narrows the loaded view using names, types and source context. Clear the search to restore the loaded graph. It does not search the whole catalogue or increase the requested depth.
- **Refresh** reloads lineage for the current choices. For Unity Catalog table/view roots, the request first attempts a live Databricks Lineage API lookup (`/api/2.0/lineage-tracking/table-lineage`) and falls back to persisted Marketplace relationships when live evidence is unavailable. It does not start a source metadata scan.
- **Export graph** downloads the returned lineage as a JSON file containing nodes, connections and the requested exploration settings. It exports recorded graph information, rather than a screenshot or business data rows.

## Interpret gaps and limits

| What you see                      | What it means and what to do                                                                                                                                                    |
| --------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **No technical lineage recorded** | No explicit data-flow connections were returned at the selected level. Check the level and direction, then discuss coverage with the source administrator.                      |
| **No matching assets**            | The graph search excludes the available nodes. Clear or change the search.                                                                                                      |
| Fewer hops than requested         | The recorded path ends sooner in that direction. The depth setting is a maximum.                                                                                                |
| A service-limit notice            | The returned graph was shortened. It may omit dependencies; do not treat it as a complete impact assessment. Reduce depth or explore again from a more specific starting asset. |
| A loading error                   | Use **Retry** or **Refresh**. A failed request is different from a successfully loaded graph with no connections.                                                               |

The current service limits one response to 500 nodes and 1,000 connections. Searching filters what was already loaded; it cannot restore connections omitted by those limits.

Lineage reflects explicit catalogue assertions. It does not guarantee that every transformation, source or downstream consumer has been recorded. Containment, such as a schema containing a table, supplies context and is not itself data flow. Source connectors differ in what they discover; see [Source Systems](source-systems.md#understand-scan-results).

An arrow establishes that source data contributes to a target. It does not, by itself, explain the full transformation rule, prove data quality, transfer [Data Ownership](data-assets.md#review-data-ownership) or authorise a particular use. Combine lineage with the asset definition, [Business Terms](business-terms.md), the [Use Case](use-cases.md) and applicable [Data Use Contracts](data-use-contracts.md).

Return to [Data Assets](data-assets.md) or the [Marketplace guide](README.md).

## Create custom lineage

From an asset's Lineage screen, authorized users can select **Create custom lineage** to build directed relationships manually or upload, validate, resolve and review a Marketplace JSON document. Successful creation returns to this graph and reloads its relationships. See [Custom lineage](custom-lineage.md) for the versioned contract, canonical MySQL identifiers, permissions and import behavior.
