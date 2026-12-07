# Tags and tagging

[Marketplace guide](README.md) → Tags and tagging

Tags connect related catalogue content across Data Domains. Use a label such as
**Personal Data**, **Customer Analytics** or **Regulatory Reporting** to find
related Data Products, Data Assets, Business Terms, Use Cases, Glossaries and
Critical Data Elements (CDEs).

Tags are shared across Marketplace. Assigning a Tag does not change ownership,
publish a record or grant access to data. A Tag's colour is a visual aid; a
Tag named GDPR or Critical Data is not itself a confidentiality classification.

## Find content through a Tag

Open **More → Tags** in the navbar to browse the read-only Tags overview at
`#tags`. It uses the same compact hero and two-column card layout as
Classifications, with a single column on narrow screens. Active Tags are loaded
in pages of 20; each card opens the existing Tag detail page. Anonymous visitors
see only Tags permitted by the existing public-discovery policy. Definition
management remains in the administrator's **Manage tags** dialog.

The shared Tags hero uses an original, text-free illustration of connected labels
to represent discovery across related catalogue content. Artwork remains decorative;
the page heading and Tag names are rendered as accessible interface text.

Tag detail content uses the same centered, capped width as Glossary detail pages
on wide screens, while continuing to fit smaller viewports.
The administrator's classification propagation banner aligns with the hero and
results inside the same page gutters.

1. Open a catalogue record and locate its **Tags** card, usually in the information column.
2. Select a Tag pill to open its detail page.
3. Use **All** for grouped previews, or choose a content-type tab for that type's results.
4. Use the available Data Domain, Source System and Owner filters to narrow the selection.
5. Select **View all** beside a group to browse that type, or select a result to open its detail page.

![Personal Data Tag detail page with grouped results, content-type tabs and filters.](screenshots/tags-detail.png)

_Tag discovery in the running demo. Counts and filter options include only
content the signed-in user can read. Clear all removes optional filters while
keeping the selected Tag._

The header counts directly tagged items. A classification banner can describe a
larger downstream footprint because confidentiality can also reach linked
Product Assets and their columns. Those downstream entities are not necessarily
directly tagged. See [Tags and classifications](#tags-and-classifications).

## Assign or remove Tags

The **Manage tags** action appears when you can change assignments on that
particular entity. Without that action, you can still read and follow its Tags.

![Tags card on a Data Product, showing clickable pills and Manage tags.](screenshots/tags-card.png)

1. Select **Manage tags** on the entity's Tags card.
2. Search the shared catalogue of existing Tags. Use the page controls for more results.
3. Select the Tags to add. Clear a checkbox or remove a selected pill to remove that assignment.
4. Review **Selected tags** and the authorization context shown in the dialog.
5. Select **Save tags**. Select **Cancel** to leave the saved assignments unchanged.

![Assign tags dialog with searchable global Tags, checked choices and selected pills.](screenshots/tags-assignment.png)

_The dialog changes the selection for this Data Product only. It does not create
Tag definitions or grant permission to tag other entities._

Removing an assignment leaves the Tag available elsewhere. Assignments are saved
together, so a failed save does not apply only part of the selection. If another
person changed the same selection, review the conflict and use **Reload tags** before
trying again; reloading replaces your unsaved selection.

Previously assigned inactive Tags remain in the selected set and can be removed,
even though they are unavailable for new assignments.

## Understand assignment permissions

| Entity or action                             | Who can maintain it                                                                                                                                   |
| -------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------- |
| Global Tag definitions                       | Administrators                                                                                                                                        |
| Business Terms, Glossaries and Data Products | Administrators and authorized governance users in the entity's Data Domain                                                                            |
| Use Cases                                    | Administrators and users permitted by the existing Use Case governance or ownership rules                                                             |
| Data Assets                                  | Administrators, authorized governance users in the Source System's Data Domain, or Data Custodians within the applicable Application Domain hierarchy |
| Domain CDEs                                  | Administrators and authorized owners, Lead Data Stewards and Data Stewards in the designation's Data Domain                                           |
| Enterprise CDEs                              | Administrators                                                                                                                                        |

Data Domain responsibilities apply to the assigned domain; they do not
automatically grant rights over child Data Domains. Application Domain custody
can extend to descendants. Being custodian of an Asset linked to a CDE does not
grant permission to tag the CDE. Retired CDEs retain their Tags but their Tag
assignments are read-only.

The server checks the actual target and current permissions when saving. See
[Roles and Responsibilities](roles-and-responsibilities.md) for the wider model.

## Manage the shared Tag catalogue

Administrators can open **Manage domains** from the profile menu, then
select **Manage tags**. The same shared catalogue is available from Application
Domain management; these are entry points to one global catalogue.

![Manage tags dialog showing global Tag definitions and administrator actions.](screenshots/tags-management.png)

Use **Create tag** to enter a name, description and optional colour. Use the
existing edit controls to update a definition. Name and description changes are
shared by every entity using that Tag.

Deactivating a Tag retains existing assignments and historical discovery while
preventing new assignments. Deactivation does not remove classifications already
propagating through its existing links.

Global deletion removes the Tag and all its assignments after confirmation. It
can also remove a classification source. To remove a label from just one record,
use that record's **Manage tags** selection instead of deleting the definition.

## Tags and classifications

A Tag can carry a separate confidentiality assignment, maintained by an
administrator through **Manage classification**. That level can propagate to
directly tagged Data Assets, CDEs and Data Products, then through their supported
downstream relationships. Tag links to Business Terms, Glossaries and Use Cases
do not create classification inheritance.

Removing a Tag assignment can therefore change effective confidentiality. The
classification result is recalculated from all remaining sources; a lower direct
label never suppresses a higher inherited level. See
[Confidentiality Classifications](classifications.md) for the complete rules and
impact-preview workflow.

## When an action does not work

| Situation                                    | What to check                                                                                                  |
| -------------------------------------------- | -------------------------------------------------------------------------------------------------------------- |
| Manage tags is absent                        | Check your responsibility for this exact entity and whether its lifecycle permits Tag changes.                 |
| A Tag is not available for a new assignment  | Check search text, result pages and whether the Tag is inactive. An administrator maintains definitions.       |
| Save reports a conflict                      | Review the message and reload the saved selection before applying your intended changes again.                 |
| A tagged item is missing from results        | Clear optional filters and check read visibility or archival state. Counts do not reveal inaccessible records. |
| Confidentiality changed after removing a Tag | Review the Classification card and its remaining inheritance sources.                                          |

For API contracts, transactions, migrations and developer tests, see the
[Tags implementation reference](tags-reference.md). For reproducible demo
assignments, see [Tag demo seeds](demo-tag-seeds.md).
