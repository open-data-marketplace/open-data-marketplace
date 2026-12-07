# Technical Catalogue Configuration

[Marketplace guide](README.md) → Technical Catalogue Configuration

Technical metadata configuration defines how the marketplace describes technical objects. Administrators use **Metadata Configuration** in the profile menu to manage Source Systems, Asset Types, Relationship Types and Attribute Definitions. These settings support consistent cataloguing; changing them does not change the schema of an external database.

[Source Systems](source-systems.md) covers platform connections and discovery. This guide explains the remaining three configuration areas. Consumers can use [Data Assets](data-assets.md) without maintaining these definitions.

## Understand the configuration model

| Configuration        | Question it answers                                               | Example                                                |
| -------------------- | ----------------------------------------------------------------- | ------------------------------------------------------ |
| Asset Type           | What kind of technical object is this?                            | Table or Column.                                       |
| Relationship Type    | What does a directed connection between Assets mean?              | A table `contains` a column.                           |
| Attribute Definition | What additional typed information can an Asset of this type hold? | A description of a column's technical characteristics. |

Technical Relationship Types are separate from the glossary-local types used between Business Terms. A term relationship describes business meaning; an Asset relationship describes technical structure or a recorded technical dependency. See [Business Glossaries](glossaries.md#understand-relationship-types).

## Manage Asset Types

Open **Metadata Configuration → Asset Types**. Search and filter the list, inspect usage and status, and open the create or edit form.

Provide a clear **Name**, stable **Code**, optional description, icon, sort order and active status. A code starts with a lowercase letter and uses lowercase letters, digits or underscores. It cannot change after creation. Prefer a reusable kind of object rather than a particular source or table name.

Review existing types before adding another one. Creating a second type with a similar name can fragment discovery and relationship constraints. A type with an existing code cannot be created again.

Deactivation preserves existing Assets; it is not deletion of those Assets. System-default Asset Types cannot be deactivated. Review connector dependencies before changing shared definitions because discovery uses supported type codes and mappings.

## Manage technical Relationship Types

Open **Metadata Configuration → Relationship Types**. Create or edit the name, stable code, description, self-relationship setting, active status and allowed source/target type combinations.

Use a code describing the meaning of the connection, such as `contains`. Represent permitted type combinations separately: for example, Table → Column. Reversing that pair changes the permitted direction.

The combination list constrains the types of Assets that may be connected. With no combinations configured, the service does not impose a type-pair restriction. Do not interpret an empty list as forbidding all connections.

Existing relationships constrain later changes. The application rejects a constraint change that would invalidate stored relationships, and the self-relationship setting cannot change while relationships use that type. System-default relationship types cannot be deactivated. Deactivating another type keeps its existing relationships.

Two built-in meanings have particular consequences:

- `contains` supports structural navigation and inherited Asset ownership.
- `data_flow` represents upstream-to-downstream dependencies used by [Technical Lineage](technical-lineage.md).

Adding a definition does not create any Asset relationships or infer lineage. Recorded connections must come from a supported discovery or maintenance workflow.

## Define Asset attributes

Open **Metadata Configuration → Attribute Definitions**. Search or filter by Asset Type, data type and active status. Choose the relevant Asset Type when creating a definition.

| Setting              | Business or functional meaning                                          |
| -------------------- | ----------------------------------------------------------------------- |
| Name and description | Explain the information the attribute records.                          |
| Code                 | Identify the definition consistently within its Asset Type.             |
| Data type            | Choose string, text, integer, decimal, boolean, date, datetime or JSON. |
| Required             | Identify information expected for Assets of this type.                  |
| Multiple values      | Allow a collection of values rather than one value.                     |
| Default              | Supply a value when a new Asset of that type is created.                |
| Sort order           | Control the presentation order.                                         |
| Active               | Make the definition available for current use.                          |

Defaults must match the selected data type. Multiple-value defaults use a JSON array. Decimal values can be entered as text to preserve precision. Date-time defaults use ISO 8601; an explicit offset is normalised to UTC, and a value without an offset is treated as UTC.

A default applies on Asset creation; it does not fill or replace values on existing Assets. Making an attribute Required does not manufacture missing values. Read responses can report missing required attributes, so plan how existing records will be completed.

Once a definition has stored values, its data type and multiple-value setting cannot change. Its code and Asset Type are stable. Deactivate an obsolete definition rather than attempting to rewrite its stored meaning. Existing attribute values are retained when a definition is deactivated.

Each stored value is constrained to an Asset and definition from the same Asset Type, and its populated storage column must match the definition's data type. These database rules also protect values written outside the Marketplace attribute-management workflow.

## Review changes in context

After saving a configuration change, inspect its listing and relevant Asset details. Check that names, available choices and relationship direction express the intended meaning. Changes to metadata configuration do not scan a source, publish a Business Term, grant data access or reassign an owner.

For implementation-level rules, see [Asset Type and Asset services](../server/app/assets/service.py), [relationship rules](../server/app/assets/relationship_service.py) and [attribute rules](../server/app/assets/attribute_service.py). Use [User Administration](user-administration.md) to arrange the administrator access required for this work.
