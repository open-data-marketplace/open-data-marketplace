"""MariaDB's qualified locators remain distinct from MySQL registrations."""

from typing import ClassVar

from app.connectors.mysql.mapping import MySQLSyncPolicy


class MariaDBSyncPolicy(MySQLSyncPolicy):
    # Databases and schemas are synonymous, so the compatible policy retains the database/table/column hierarchy.
    scheme: ClassVar[str] = "mariadb"
    connector_code: ClassVar[str] = "mariadb"

    @property
    def managed_field_ownership(self) -> bool:
        # Provider comments can refresh while steward descriptions and explicit governance remain protected.
        return True

    @property
    def strict_provider_identity(self) -> bool:
        # Locator identities cannot establish rename continuity and must never silently adopt manual assets by name.
        return True
