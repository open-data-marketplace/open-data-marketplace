"""Platform roles shared by account persistence, API inputs and authorization."""

from typing import Literal, get_args

PlatformRole = Literal["guest", "admin", "central_data_steward"]

# Keep role validation and presentation aligned with the roles stored on accounts.
PLATFORM_ROLE_VALUES: tuple[PlatformRole, ...] = get_args(PlatformRole)
PLATFORM_ROLE_LABELS: dict[PlatformRole, str] = {
    "guest": "Guest",
    "central_data_steward": "Central Data Steward",
    "admin": "Administrator",
}
ADMIN_ROLES: tuple[PlatformRole, ...] = ("admin",)
MATURITY_ROLES: tuple[PlatformRole, ...] = ("admin", "central_data_steward")
