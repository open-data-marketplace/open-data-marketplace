# Publish and revise a Data Product

Publication gives consumers a versioned declaration of the outputs a Data
Product exposes. Each published release preserves its ODPS YAML and the checks
recorded at publication time. A [Data Use Contract](data-use-contracts.md)
governs a Use Case's access to the Product.

![Data Product detail with its owner, current version and publication actions](screenshots/data-product-detail-1440.png)

## Create an independent Data Product

1. Open **Data products** and choose **Create data product**. Keep **New
   independent data product** selected.
2. Enter the name and purpose, choose the Data Domain and name the accountable
   owner. Creating or editing a Product requires the appropriate authority in
   its Data Domain. The owner acknowledges ownership before publication.
3. Use **Add data assets** to select explicit outputs. Catalogue discovery
   explains why an already allocated Asset is unavailable. Selections take
   effect when creation succeeds.
4. Save the working Product in Ideation, Design or Build, or select **Published**
   when the outputs and ownership acknowledgement are ready. A working Product
   can be saved without outputs. A successful first publication stores the
   declaration and release together with the Published status.

## Detail and history

Open **Releases** to browse the versions published for this major entry. Select
a version and choose **View contract** to read, copy or download its stored ODPS
declaration. Use **Changes** to [compare its YAML](contract-yaml-changes.md) with
an earlier release. An older selection affects the viewer only. Working
Products have no release to view. Contained and Retired Products retain their
authorized release history.

Creation channel, release publisher and nominated owner describe different
responsibilities. Pipeline details appear when the publisher supplies them.
Recorded checks describe the declaration at publication time. An absent check
is unknown. Use current Asset and source information to assess present-day
availability and schema.

## Governed changes

Choose **Update data product** from the detail page's actions menu. For a managed
release, validate the proposal, review the output and compatibility preview,
then confirm publication. Editing the proposal requires fresh validation.
Other pending stewardship edits should be reviewed and saved separately when
using the explicit release action.

| Desired change | Release path |
| --- | --- |
| Change supported release metadata | Publish a patch in the same major. |
| Add compatible outputs | Publish a minor in the same major. |
| Remove an existing output or make a breaking change | Prepare a separate major entry. |
| Transfer ownership | An administrator nominates an owner, the nominee acknowledges in **My tasks**, and an authorized publisher releases the transfer as a minor. |

Published can move to Contained or Retired. Contained can move to Retired.
Retired is terminal. Certification remains a separate governance decision.

## Protected published memberships

After first publication, every existing Asset membership is retained on that
major entry, including after containment or retirement. Consumers and their
Data Use Contracts may depend on those outputs. The Asset manager keeps the
removal control visible and disabled with a persistent explanation. Working
Products can still remove links before first publication.

To add outputs to a published Product, open **Add data assets**, find tables,
review the selection and provide a motivation. Review and publish the resulting
minor proposal to apply the additions. Existing non-table memberships remain
supported on the entry where they were linked. A new major can choose its own
subset. An Asset can be shared inside its Data Product Family and cannot be
allocated to a different family simultaneously.

## Standard creation with a predecessor

Choose **New major version of an existing data product** in the standard create
form, or start from **Create new major version** on an eligible Product. Search
by Product or domain and check the environment and published version before
selecting the predecessor. Marketplace derives the family and the immediate
next major. A predecessor at 1.3.2 produces a 2.0.0 proposal.

The proposal inherits the domain, owner, type and update frequency. Review the
editable name, purpose and explicit outputs. Creation opens a new Build entry
with a proposed version. The owner acknowledges ownership again, then an
authorized publisher validates and publishes the first release. The predecessor
keeps its own URL, memberships, release history and consumer agreements. Each
major has its own approvals and certification. If an immediate successor already
exists, open that proposal or select an eligible later predecessor.

## API surfaces

Human form adapters are `POST /data-products/ui-creations` and
`PUT /data-products/{id}/ui-updates`. Updates require the quoted `last_updated`
value in `If-Match` at its original precision. Refresh and review your changes
if the server rejects an outdated value.

Programmatic creation uses `POST /data-products`. Without a predecessor it
requires successful publication. An explicit `predecessor_id` identifies the
previous major's Product entry and creates a Build proposal. Marketplace
controls lifecycle status for programmatic writes.

| Operation | Endpoint |
| --- | --- |
| Read publication context | `GET /data-products/{id}/publication-detail` |
| Read Asset memberships | `GET /data-products/{id}/asset-memberships` |
| List release history | `GET /data-products/{id}/release-summaries` |
| Read a stored release declaration | `GET /data-products/{id}/releases/{version}/yaml` |
| Validate or apply a human release proposal | `POST /data-products/{id}/ui-publications/validate` or `POST /data-products/{id}/ui-publications` |
| List eligible predecessors | `GET /data-products/predecessor-choices` |
| Create a major proposal from its predecessor | `POST /data-products/{id}/ui-major-proposals` |

For declaration validation, publication and unpublished drafts, see the
[programmatic publication walkthrough](try-programmatic-publication.md) and
[Application publication API](application-data-product-api.md).
[External Applications](external-applications.md) publish through their
registered exact-domain identity with separate release attribution.
