"""Seed the complete demo catalogue using the application's configured database."""

import argparse
import subprocess
import sys
from pathlib import Path

from app.core.config import DATABASE_URL, application_environment
from scripts.progress import seed_stage
from scripts.seed_bootstrap import ADMIN_USERNAME, LOCAL_SOURCE_CODE

SUBJECTS = {
    "seed_reference_data": "Reference catalogue, people, vocabulary and Products",
    "seed_unity_catalog_demo": "Unity Catalog Assets, containment and Asset Tags",
    "seed_unity_catalog_demo_lineage": "Unity Catalog column lineage",
    "seed_application_domains_and_daps": "Application Domains and the enterprise Unity Catalog",
    "seed_dap_technical_assets": "Unity Catalog inventory and published delegated exclusions",
    "seed_domain_data_products": "Domain Data Products and Asset memberships",
    "seed_domain_data_product_terms": "Product-Business Term links and publications",
    "seed_domain_data_quality": "Domain quality checks, executions, results and assessments",
    "seed_domain_data_quality_history": "Dense domain quality history",
    "seed_data_quality": "Unity/PostgreSQL quality checks, executions, results and assessments",
    "seed_comments": "Business and technical Comments and revision history",
    "seed_classifications": "Confidentiality classifications",
    "seed_data_issues": "Data Issue scenarios, revisions, actions and evidence",
    "seed_data_use_contract_odcs": "ODCS Data Use Contracts and approval history",
    "seed_audit_explorer": "Synthetic Audit Explorer events",
    "seed_logical_data_models": (
        "Published logical models and explicit technical mappings"
    ),
    "seed_business_rules": "Domain Business Rules, logical applicability and existing Check mappings",
    "seed_demo_user_activity": "Demo user login dates and account status",
    "seed_business_layer": "Business Objects, Attributes and published relationships",
    "seed_amlr": "AMLR authority, country references and mixed implementation coverage",
    "seed_vertical_linkage": "Curated Business, Logical and physical vertical linkage",
}


def main() -> None:
    # Keep database selection in the normal environment configuration, never a second CLI target.
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--confirm", action="store_true", help="write all demo data")
    parser.add_argument(
        "--source-system-code",
        default=LOCAL_SOURCE_CODE,
        help="stable code for the configured PostgreSQL bootstrap source",
    )
    parser.add_argument(
        "--with-user-activity",
        action="store_true",
        help="accepted for compatibility; user activity is always included",
    )
    parser.add_argument(
        "--with-vertical-linkage",
        action="store_true",
        help="accepted for compatibility; vertical linkage is always included",
    )
    parser.add_argument(
        "--allow-partial-vertical-linkage",
        action="store_true",
        help="accepted for compatibility; the full demo validates complete linkage",
    )
    args = parser.parse_args()
    if application_environment() == "PRODUCTION":
        raise SystemExit("Demo seeds cannot run in production.")
    database = DATABASE_URL.database
    if not database or not database.strip():
        raise SystemExit("Configure a nonblank DB_NAME before seeding demo data.")
    if not args.confirm:
        raise SystemExit(
            f"Would seed configured database {database!r}. Re-run with --confirm."
        )

    # Defer consumer contracts until all catalogue and quality prerequisites exist.
    development = ["--development-database", database, "--confirm"]
    acknowledged = ["--database-name", database, "--confirm"]
    source = ["--source-system-code", args.source_system_code]
    steps = [
        ("seed_reference_data", [*development, *source, "--defer-data-use-contracts"]),
        # Later governance phases require the Customer sample to have explicitly admitted business ownership.
        ("seed_unity_catalog_demo", [*acknowledged, "--data-domain", "Customer"]),
        ("seed_unity_catalog_demo_lineage", acknowledged),
        ("seed_application_domains_and_daps", acknowledged),
        ("seed_dap_technical_assets", acknowledged),
        ("seed_domain_data_products", acknowledged),
        ("seed_domain_data_product_terms", acknowledged),
        ("seed_domain_data_quality", acknowledged),
        ("seed_domain_data_quality_history", acknowledged),
        ("seed_data_quality", [*development, *source]),
        ("seed_comments", development),
        (
            "seed_classifications",
            [*development, "--administrator-username", ADMIN_USERNAME],
        ),
        ("seed_data_issues", ["--database-name", database, "--dry-run"]),
        ("seed_data_issues", acknowledged),
        ("seed_data_use_contract_odcs", development),
        ("seed_audit_explorer", acknowledged),
        ("seed_business_layer", acknowledged),
        ("seed_logical_data_models", acknowledged),
        ("seed_business_rules", acknowledged),
        ("seed_amlr", acknowledged),
        ("seed_demo_user_activity", acknowledged),
        # Validate complete Business, Logical and physical chains in every demo Data Domain.
        ("seed_vertical_linkage", acknowledged),
    ]

    # Each existing CLI owns its transactions; preserve its output and stop before dependent writes fail.
    print(f"Seeding configured demo database {database!r}.", flush=True)
    for index, (module, arguments) in enumerate(steps, start=1):
        subject = SUBJECTS[module]
        if "--dry-run" in arguments:
            subject += " (dry-run)"
        label = f"[{index}/{len(steps)}] {subject}"
        try:
            with seed_stage(label):
                print(f"Running scripts.{module} {' '.join(arguments)}", flush=True)
                subprocess.run(
                    [sys.executable, "-u", "-m", f"scripts.{module}", *arguments],
                    cwd=Path(__file__).resolve().parents[1],
                    check=True,
                )
        except subprocess.CalledProcessError as error:
            raise SystemExit(
                f"Demo seed stopped: scripts.{module} exited with status {error.returncode}. "
                "Later phases were not run. Resolve the error and rerun; completed data is preserved."
            ) from None
    print("Complete demo seed finished successfully.", flush=True)


if __name__ == "__main__":
    main()
