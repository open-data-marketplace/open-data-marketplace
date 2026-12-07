from collections import Counter
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from scripts import seed_reference_data as fixtures
from scripts.reference_amlr import CONCEPTS, LOCALIZATIONS
from scripts.reference_catalog import ASSOCIATIONS, CATALOG, COUNTRIES, HIERARCHIES
from scripts.reference_use_cases import USE_CASES


@pytest.fixture(autouse=True)
def isolate_product_scans(monkeypatch: pytest.MonkeyPatch) -> None:
    from scripts.seed_classifications import ClassificationSeedResult
    from scripts.seed_critical_data_elements import CDESeedResult
    from scripts.seed_data_products import ProductSeedResult

    # Bootstrap services have their own real-MySQL workflow coverage; these tests isolate reference reporting.
    monkeypatch.setattr(fixtures, "require_current_revision", MagicMock())
    monkeypatch.setattr(fixtures, "bootstrap_administrator", MagicMock(return_value=1))
    monkeypatch.setattr(fixtures, "bootstrap_source", MagicMock(return_value=1))
    monkeypatch.setattr(fixtures, "scan_local_source", MagicMock(return_value=1))
    monkeypatch.setattr(
        "scripts.seed_data_use_contract_odcs.run_seed",
        MagicMock(return_value={"contracts": 15}),
    )
    monkeypatch.setattr(fixtures, "seed_cdes", MagicMock(return_value=CDESeedResult()))
    # CLI tests isolate the final privileged phase; MySQL tests run its real source-based decisions.
    monkeypatch.setattr(
        "scripts.seed_classifications.seed_classifications",
        MagicMock(return_value=ClassificationSeedResult()),
    )

    monkeypatch.setattr(
        fixtures,
        "run_data_product_phase",
        MagicMock(return_value=ProductSeedResult(0, 0, 0, 0, (), (), 1)),
    )


def test_public_demo_data_uses_insurance_examples_and_generic_provenance() -> None:
    # Keep representative insurance vocabulary and localized examples useful in a fresh seed.
    customer = next(
        definition
        for glossary in CATALOG["customer"]
        for name, definition in glossary.terms
        if name == "Customer"
    )
    assert "insurance product" in customer
    assert "CNAE" in LOCALIZATIONS["es"]["business_activity_code"]["definition"]
    assert (
        CONCEPTS["last_name"].source
        == "Curated insurance AMLR demo definitions: Last Name"
    )


def test_use_case_definitions_preserve_supplied_types_and_valid_catalog_references() -> (
    None
):
    assert set(USE_CASES) == set(CATALOG)
    definitions = [definition for items in USE_CASES.values() for definition in items]
    assert (
        len(definitions)
        == len({item.name for item in definitions})
        == 4 * len(fixtures.DOMAINS)
    )
    assert Counter(item.type for item in definitions) == {
        "offensive": 23 + 2 * len(COUNTRIES),
        "defensive": 17 + 2 * len(COUNTRIES),
    }
    assert sum(len(item.terms) for item in definitions) == 199 + 16 * len(COUNTRIES)
    for key, items in USE_CASES.items():
        assert len(items) == 4
        terms = {name for glossary in CATALOG[key] for name, _ in glossary.terms}
        for item in items:
            assert item.description and item.business_objective and item.expected_value
            assert len(item.terms) == len(set(item.terms)) >= 4
            assert set(item.terms) <= terms


def test_catalog_definitions_meet_required_counts_and_graph_thresholds() -> None:
    assert set(CATALOG) == {definition.key for definition in fixtures.DOMAINS}
    assert [len(glossaries) for glossaries in CATALOG.values()] == [
        3,
        3,
        2,
        3,
        2,
        3,
        2,
        3,
        2,
        2,
    ] + [2] * len(COUNTRIES)
    assert sum(len(glossaries) for glossaries in CATALOG.values()) == 25 + 2 * len(
        COUNTRIES
    )
    for key, glossaries in CATALOG.items():
        terms = {
            name: glossary.name
            for glossary in glossaries
            for name, definition in glossary.terms
            if definition.strip()
        }
        assert len(terms) == sum(len(glossary.terms) for glossary in glossaries) == 20
        assert all(
            glossary.terms and glossary.description.strip() for glossary in glossaries
        )
        assert len(HIERARCHIES[key]) >= 5
        assert len(ASSOCIATIONS[key]) >= 10
        candidates = (
            *HIERARCHIES[key],
            *((s, "related_to", t) for s, t in ASSOCIATIONS[key]),
        )
        assert len(candidates) == len(set(candidates)) >= 15
        assert sum(terms[s] != terms[t] for s, _, t in candidates) >= 2
        assert all(s != t for s, _, t in candidates)
        assert {
            name for source, _, target in candidates for name in (source, target)
        } == set(terms)
        # Associative inverses are represented by labels, not a second row.
        assert len({frozenset(pair) for pair in ASSOCIATIONS[key]}) == len(
            ASSOCIATIONS[key]
        )


def test_main_reports_unsupported_relationship_candidates(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(
        fixtures,
        "engine",
        SimpleNamespace(url=SimpleNamespace(database="marketplace_dev")),
    )
    monkeypatch.setattr(
        "sys.argv",
        [
            "seed_reference_data",
            "--development-database",
            "marketplace_dev",
            "--confirm",
        ],
    )
    monkeypatch.setattr(fixtures, "SessionLocal", MagicMock())
    message = "customer: Customer [is_a] Party: Starter Kit type is retired"
    monkeypatch.setattr(
        fixtures,
        "seed",
        MagicMock(return_value=fixtures.SeedResult(unsupported_candidates=(message,))),
    )
    fixtures.main()
    output = capsys.readouterr().out
    assert "Unsupported relationship candidates: 1." in output
    assert f"Skipped: {message}" in output


def test_usernames_use_unique_firstname_lastname_email_prefixes() -> None:
    handles = [
        fixtures.username(definition, position)
        for definition in fixtures.DOMAINS
        for position in range(len(definition.people))
    ]
    assert len(handles) == len(set(handles)) == 6 * len(fixtures.DOMAINS)
    assert fixtures.username(fixtures.DOMAINS[0], 0) == "emma.vandijk"
    international = next(d for d in fixtures.DOMAINS if d.key == "int")
    assert fixtures.username(international, 0) == "leonie.vanbeek"
    assert fixtures.username(international, 1) == "stijn.kuiper"
    for definition in fixtures.DOMAINS:
        for position, person in enumerate(definition.people):
            assert (
                fixtures.username(definition, position)
                == fixtures.email(*person).split("@", 1)[0]
            )


def test_country_definitions_keep_parentage_and_unicode_personas_explicit() -> None:
    # Fresh seeds own the hierarchy; countries do not depend on a reconciliation phase.
    by_key = {domain.key: domain for domain in fixtures.DOMAINS}
    assert len(by_key) == len(fixtures.DOMAINS) == 18
    assert {d.key for d in fixtures.DOMAINS if d.parent_key} == {
        "be",
        "cz",
        "gr",
        "hu",
        "pl",
        "ro",
        "sk",
        "es",
    }
    assert by_key["int"].name == "International" and by_key["int"].parent_key is None
    addresses = []
    for country in COUNTRIES:
        definition = by_key[country.key]
        assert definition.name == country.name and definition.parent_key == "int"
        assert len(definition.people) == 6
        assert len(CATALOG[country.key]) == 2
        addresses.extend(fixtures.email(*person) for person in definition.people)
    assert len(addresses) == len(set(addresses)) == 48
    assert all(address.isascii() for address in addresses)
    assert by_key["cz"].people[0] == ("Tereza", "Nováková")
    assert fixtures.email("Michał", "Wójcik") == "michal.wojcik@example.test"


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        (["--development-database", "another_dev", "--confirm"], "does not match"),
        (["--development-database", "marketplace_dev"], "Re-run with --confirm"),
    ],
)
def test_main_requires_matching_database_and_confirmation(
    monkeypatch: pytest.MonkeyPatch,
    arguments: list[str],
    message: str,
) -> None:
    monkeypatch.setattr(
        fixtures,
        "engine",
        SimpleNamespace(url=SimpleNamespace(database="marketplace_dev")),
    )
    monkeypatch.setattr("sys.argv", ["seed_reference_data", *arguments])
    session_factory = MagicMock()
    monkeypatch.setattr(fixtures, "SessionLocal", session_factory)
    with pytest.raises(SystemExit, match=message):
        fixtures.main()
    session_factory.assert_not_called()


def test_main_runs_seed_only_after_explicit_confirmation(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(
        fixtures,
        "engine",
        SimpleNamespace(url=SimpleNamespace(database="marketplace_dev")),
    )
    monkeypatch.setattr(
        "sys.argv",
        [
            "seed_reference_data",
            "--development-database",
            "marketplace_dev",
            "--confirm",
        ],
    )
    session_factory = MagicMock()
    monkeypatch.setattr(fixtures, "SessionLocal", session_factory)
    seeder = MagicMock(return_value=fixtures.SeedResult(10, 60, 50))
    monkeypatch.setattr(fixtures, "seed", seeder)
    fixtures.main()
    seeder.assert_called_once_with(session_factory.return_value.__enter__.return_value)
    output = capsys.readouterr().out
    assert "Created 10 domains, 60 users and 50 stewardship assignments" in output
    subjects = [
        "Database migration verification",
        "Administrator account",
        "PostgreSQL Source System and encrypted connection",
        "PostgreSQL metadata discovery",
        "Users, Data Domains, Glossaries, Business Terms and Use Cases",
        "Critical Data Elements and CDE Tags",
        "Data Products, memberships, Tags and business Comments",
        "Confidentiality classifications",
        "ODCS Data Use Contracts and approvals",
    ]
    previous_end = -1
    for subject in subjects:
        start = output.index(f"START Reference / {subject}")
        end = output.index(f"DONE Reference / {subject}")
        assert previous_end < start < end
        previous_end = end


def test_cde_phase_follows_vocabulary_and_bootstrap_discovery(monkeypatch):
    # The complete workflow discovers first, then resolves CDEs before Product allocation.
    from scripts.seed_critical_data_elements import CDESeedResult
    from scripts.seed_data_products import ProductSeedResult

    order = []
    monkeypatch.setattr(
        fixtures, "scan_local_source", lambda *_: order.append("bootstrap_scan") or 1
    )
    monkeypatch.setattr(
        fixtures, "engine", SimpleNamespace(url=SimpleNamespace(database="demo"))
    )
    monkeypatch.setattr(
        "sys.argv",
        [
            "seed_reference_data",
            "--development-database",
            "demo",
            "--confirm",
            "--cde-administrator-username",
            "operator-admin",
        ],
    )
    factory = MagicMock()
    monkeypatch.setattr(fixtures, "SessionLocal", factory)

    def vocabulary(_db):
        # The reference catalogue must be committed before CDE natural-key resolution.
        order.append("vocabulary")
        return fixtures.SeedResult()

    def cdes(_db, administrator):
        # Enterprise authority is explicit configuration, never a discovered or promoted domain user.
        assert administrator == "operator-admin"
        order.append("cdes")
        return CDESeedResult(48)

    def products(_code, *, scan_run_id, require_odcs_outputs):
        # Product allocation reuses the successful bootstrap discovery rather than launching another scan.
        assert scan_run_id == 1
        assert require_odcs_outputs is True
        order.append("products")
        return ProductSeedResult(0, 0, 0, 0, (), (), 1)

    monkeypatch.setattr(fixtures, "seed", vocabulary)
    monkeypatch.setattr(fixtures, "seed_cdes", cdes)
    monkeypatch.setattr(fixtures, "run_data_product_phase", products)

    def classifications(_db, administrator):
        # Direct confidentiality decisions run only after entity and Tag phases, with explicit global authority.
        from scripts.seed_classifications import ClassificationSeedResult

        assert administrator == "operator-admin"
        order.append("classifications")
        return ClassificationSeedResult()

    monkeypatch.setattr(
        "scripts.seed_classifications.seed_classifications", classifications
    )
    fixtures.main()
    assert order == [
        "bootstrap_scan",
        "vocabulary",
        "cdes",
        "products",
        "classifications",
    ]


def test_main_rejects_production_before_reference_writes(monkeypatch):
    # The orchestration guard runs before vocabulary writes, not merely when the later CDE phase starts.
    monkeypatch.setattr(fixtures, "application_environment", lambda: "PRODUCTION")
    monkeypatch.setattr(
        "sys.argv",
        ["seed_reference_data", "--development-database", "demo", "--confirm"],
    )
    factory = MagicMock()
    monkeypatch.setattr(fixtures, "SessionLocal", factory)
    with pytest.raises(SystemExit, match="production"):
        fixtures.main()
    factory.assert_not_called()


def test_use_case_strategy_is_business_specific_and_uses_controlled_drivers():
    # Demo priorities cover every domain without turning missing assessment into a low rating.
    from app.use_cases.strategic_schemas import StrategicFields

    cases = [case for definitions in USE_CASES.values() for case in definitions]
    assessed = [case for case in cases if case.strategic_importance is not None]
    assert len(assessed) == len(cases) - 2
    assert {case.name for case in cases if case.strategic_importance is None} == {
        "Reinsurance Scenario Analysis",
        "Cross-Border Customer Insights",
    }
    assert {case.strategic_importance for case in assessed} == {
        "critical",
        "high",
        "medium",
        "low",
    }
    assert len({driver for case in assessed for driver in case.strategic_drivers}) == 7
    for case in cases:
        # The ordinary authoring contract checks seed suggestions, including justification and unique drivers.
        strategy = StrategicFields(
            strategic_importance=case.strategic_importance,
            strategic_drivers=list(case.strategic_drivers),
            strategic_justification=case.strategic_justification,
        )
        if case.strategic_importance is not None:
            assert strategy.strategic_drivers
            assert (
                strategy.strategic_justification
                and len(strategy.strategic_justification.split()) >= 25
            )
        else:
            assert (
                not strategy.strategic_drivers
                and strategy.strategic_justification is None
            )
