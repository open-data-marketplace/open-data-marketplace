# Synthetic AMLR demonstration

> Synthetic AMLR demonstration based on selected AMLR and RTS datapoints and
> curated international definitions. It illustrates governance, localization,
> adoption, implementation traceability and lineage capabilities. It is not a
> legal interpretation or evidence of regulatory compliance.

## Run

This is one brand-new, additive overlay, not an update to an earlier AMLR seed.
It requires the normal reference catalogue, country Data Domains, enabled Lead
Data Stewards and installed technical metamodel. No attachment, spreadsheet
reader, PDF reader, live source connection or new dependency is needed at runtime.

The [complete demo runner](../server/scripts/seed_demo.py) includes it after
Business Rules and before user activity and final vertical-linkage validation.
For an already populated **development** database:

```bash
cd server
uv run python -m scripts.seed_amlr --database-name marketplace --dry-run
uv run python -m scripts.seed_amlr --database-name marketplace --confirm
```

The acknowledgement must match configured `DB_NAME`. Production is refused.
The overlay owns one transaction, including savepoint-bound calls to the existing
reference services. Dry runs roll back all writes. Database sequences can advance
during a preview, as with other PostgreSQL seed previews.

Reruns also repair missing ownership start dates on legacy AMLR Assets whose
original seeded owner is unchanged, using the Asset creation timestamp. Valid
dates and manually changed owners are preserved. This repairs the invalid
ownership evidence that otherwise prevents both guest and member Asset detail
reads; a dry run previews the repair without retaining it.

## Portfolio and governance

[reference_amlr.py](../server/scripts/reference_amlr.py) declares 14 Objects and
40 Attributes. One public `AMLR` Collection belongs to the existing Customer
Data Domain and its Lead Data Steward. All authoritative concepts are native,
published records with immutable seed-key and source-provenance Properties.

The eight existing country Data Domains are reused. Dedicated marked
`<Country> AMLR Adoption` Collections keep this deliberately mixed-coverage
portfolio separate from the existing complete Business Models. They are owned
by their respective enabled Lead Data Stewards.

| Country | References | Local definitions | Complete | Logical only | Adoption only |
| --- | ---: | ---: | ---: | ---: | ---: |
| Belgium | 11 | 7 NL | 7 | 3 | 1 |
| Czechia | 10 | 5 CS | 7 | 2 | 1 |
| Greece | 10 | 5 EL | 5 | 2 | 3 |
| Hungary | 10 | 4 HU | 7 | 2 | 1 |
| Poland | 10 | 7 PL | 7 | 2 | 1 |
| Romania | 10 | 6 RO | 7 | 2 | 1 |
| Slovakia | 10 | 5 SK | 5 | 2 | 3 |
| Spain | 12 | 7 ES | 10 | 1 | 1 |
| **Total** | **83** | **46** | **55** | **16** | **12** |

Coverage is approximately 66% complete, 19% logical-only and 14% adoption-only.
There are 37 references without a local definition, including both Objects and
the PEP Indicator in every country. These inherit the original definition.

Every reference points directly to a native Object or Attribute of the same kind.
Local definitions belong only to the adoption record. They do not update the
original or siblings. Local semantic relationships use local reference IDs and
are published through the normal content-free context-review lifecycle.

## Source curation

The English definitions describe customer due diligence at a fictional insurer.
The 46 [localized demo definitions](../server/scripts/reference_amlr_localizations.json)
illustrate how country teams can adapt common concepts. Seeded Business Terms
record a demo provenance label or a public supervisory reference.

- The portfolio covers identity, beneficial ownership, representation, economic
  activity, funds, and beneficiaries. Examples illustrate how an insurer might
  organise these data and do not establish compliance obligations.
- The PEP Indicator covers the recorded status of politically exposed persons, their
  family members, and close associates. The FIU request indicator illustrates an
  individual contribution to an aggregate supervisory datapoint.
- The Spanish examples retain DNI/NIE, CIF, CNAE, and surname context. Belgium has
  Dutch examples, and the Belgian KBO and Czech ICO identifiers remain illustrative.

## Implementation and traceability

Eight published country Logical Models and eight synthetic `other` Source
Systems have local Data Domain governance. Sources have **no connection**.
Each model owns its published String and Boolean Logical Data Types; every
mapped Attribute references its model's type, with matching canonical physical
datatype metadata. There are 16 such model-scoped type records.
The existing Logical Model schema has no independent owner field; source
application owners and Collection owners are the local Lead Data Stewards.

The seed creates explicit mappings, never name-derived associations:

- 16 imported Objects to 16 local Logical Entities;
- 55 imported Attributes to 55 local Logical Attributes;
- 16 Logical Entities to 16 Tables;
- 39 Logical Attributes to 39 Columns;
- 16 complete Object paths and 39 complete Attribute paths.

Eight Databases and eight Schemas contain these Tables and Columns, giving
71 source Assets. Mapping types are `EXACT` within this synthetic portfolio,
not claims of regulatory equivalence. There are no direct authoritative
business-to-logical mappings.

National Identification Number, Registration Number, Business Activity Code,
PEP Indicator and Place of Birth have distinct local implementation labels.
Examples are Spain `dni_nie` / `cif` / `cnae`, Belgium `kbo_number`, Czechia
`rodne_cislo` / `ico`, and country-specific screening/birthplace fields.

All countries' Last Name and Belgium's FIU Request Indicator demonstrate
logical-only implementation. Date of Birth is adoption-only everywhere;
Greece/Slovakia also adopt unmapped address details. Spain's Source of Funds
Category is a complete, single-country adoption.

Reverse usage derives from real references: common identity Attributes have
eight adopting Collections; Registration Number has five, Post Office Box
Number three, Source of Funds Category one, and Address City zero.

The existing strict vertical-linkage gate excludes only this marked AMLR
portfolio, as its intentional partial states would otherwise contradict that
gate. Immutable AMLR seed keys and marked Collection membership are both
required. Unmarked concepts, even in an AMLR Collection, stay in the gate.
The coverage helper's default/standalone report remains unfiltered and shows
the real mixed coverage. No application behavior or schema changes.

## Reruns and validation

Native identities resolve through immutable English seed keys, not labels or
generated numeric IDs. Imported identities use Collection/source uniqueness.
Existing local definitions and published content are never refreshed from seed
defaults. Changed logical/source metadata or retired mappings explicitly stop
the overlay instead of overwriting stewardship. Unrelated records are untouched.
Reference Data Products resolve their vocabulary within the original reference
catalogue Collections, so the AMLR `Customer` does not make their reruns ambiguous.
Existing Product-to-Term assertions are preserved without resubmitting them as
new contributions when the later demo activity step has disabled a Term owner.
New assertions still use the normal authorization and review services.

Focused regression and actual caller checks:

```bash
cd server
DB_NAME=marketplace_test uv run pytest tests/scripts/test_amlr_seed.py tests/scripts/test_seed_demo.py
uv run ruff check .
uv run ruff format --check .
uv run pyright
```

Use the isolated PostgreSQL fixture, never an application database reset.
The regression checks actual stored thin rows, published context revisions,
localization, both mapping levels, containment, authorized detail/linkage and
reverse Explorer/Used-in contracts, repeat-run identity/value preservation,
human-edit preservation and mapping-retirement conflicts.

Inspect the `AMLR` Collection, a country adoption, its original/local definition
comparison and the Business linkage graph. Check Spain National Identification
Number, Belgium Registration Number and Czechia Place of Birth, then compare
the logical-only Last Name and adoption-only Date of Birth examples.
