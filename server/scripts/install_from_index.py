"""Install public-lockfile versions through an explicitly chosen package mirror.

Run with an existing Python 3.12+ interpreter, before installing dependencies.
Credentials can come from environment variables, a Linux keyring, or hidden prompts.
"""

import argparse
import getpass
import os
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

PROJECT = Path(__file__).resolve().parents[1]
KEYRING_SERVICE = "marketplace-package-index"


def _read_keyring_password(username: str, keyring_command: str) -> str:
    """Read the package index token from the user's OS credential store."""
    try:
        result = subprocess.run(
            [keyring_command, "get", KEYRING_SERVICE, username],
            check=False,
            capture_output=True,
            text=True,
        )
    except OSError as error:
        raise ValueError(
            "The keyring command is unavailable. Install/configure Linux Secret "
            "Service support, or omit --keyring-username to enter a token once."
        ) from error
    if result.returncode != 0 or not result.stdout.strip():
        raise ValueError(
            "No package index token was found in the Linux keyring for that username. "
            "Store it with `keyring set marketplace-package-index <username>`."
        )
    return result.stdout.rstrip("\r\n")


def install(
    index_url: str,
    *,
    keyring_username: str | None = None,
    keyring_command: str = "keyring",
) -> None:
    """Keep shared dependency files unchanged while installing verified mirror wheels."""
    index = urlsplit(index_url)
    if (
        index.scheme != "https"
        or not index.hostname
        or index.username is not None
        or index.password is not None
        or index.query
        or index.fragment
    ):
        raise ValueError(
            "Use an HTTPS index URL without credentials, query or fragment."
        )
    uv = shutil.which("uv")
    if uv is None:
        raise ValueError(
            "Install uv first and make sure it is available in this terminal."
        )
    # This bootstrap can be invoked before the project's Python version is selected.
    if sys.version_info < (3, 12):  # noqa: UP036
        raise ValueError("Run this script with an installed Python 3.12 or newer.")

    # Credentials stay in memory and are passed only to the mirror installation.
    username = os.environ.get("UV_INDEX_CORPORATE_USERNAME", "")
    password = os.environ.get("UV_INDEX_CORPORATE_PASSWORD", "")
    if not password and keyring_username:
        username = keyring_username
        password = _read_keyring_password(username, keyring_command)
    if not username or not password:
        if not sys.stdin.isatty():
            raise ValueError(
                "Set UV_INDEX_CORPORATE_USERNAME and UV_INDEX_CORPORATE_PASSWORD "
                "in CI secrets, use --keyring-username with a saved token, or run "
                "interactively to enter your ID and token."
            )
        username = username or input("Package index username: ").strip()
        password = password or getpass.getpass("package index access token (hidden): ")
    if not username or not password:
        raise ValueError("A package index username and access token are required.")

    # Ignore registry overrides during export; offline locked export cannot rewrite
    # the shared lockfile or contact public package servers.
    environment = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith("UV_INDEX")
        and key not in {"UV_DEFAULT_INDEX", "UV_EXTRA_INDEX_URL", "UV_FIND_LINKS"}
    }
    with TemporaryDirectory(prefix="marketplace-dependencies-") as temporary:
        requirements = Path(temporary) / "requirements.txt"
        subprocess.run(
            [
                uv,
                "export",
                "--locked",
                "--offline",
                "--no-config",
                "--python",
                sys.executable,
                "--no-python-downloads",
                "--default-index",
                "https://pypi.org/simple",
                "--no-emit-project",
                "--no-header",
                "--output-file",
                str(requirements),
            ],
            cwd=PROJECT,
            env=environment,
            check=True,
            stdout=subprocess.DEVNULL,
        )
        python = (
            PROJECT
            / ".venv"
            / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        )
        if not python.exists():
            subprocess.run(
                [
                    uv,
                    "venv",
                    "--no-config",
                    "--no-python-downloads",
                    "--python",
                    sys.executable,
                    str(PROJECT / ".venv"),
                ],
                cwd=PROJECT,
                env=environment,
                check=True,
            )

        # A single mirror supplies wheels matching the lock's hashes. Source builds
        # are excluded because their build dependencies are not pinned by this lock.
        environment["UV_INDEX_CORPORATE_USERNAME"] = username
        environment["UV_INDEX_CORPORATE_PASSWORD"] = password
        subprocess.run(
            [
                uv,
                "pip",
                "sync",
                "--no-config",
                "--python",
                str(python),
                "--default-index",
                f"corporate={index_url}",
                "--require-hashes",
                "--only-binary",
                ":all:",
                str(requirements),
            ],
            cwd=PROJECT,
            env=environment,
            check=True,
        )
    print("Dependencies installed. Use uv run --no-sync for server commands.")


def main() -> None:
    """Make mirror installation an explicit developer choice, never an automatic step."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index-url", required=True, help="HTTPS mirror /simple URL")
    parser.add_argument(
        "--keyring-username",
        help=(
            "Read the saved package index token from the Linux keyring for this "
            "username instead of prompting."
        ),
    )
    arguments = parser.parse_args()
    try:
        install(
            arguments.index_url,
            keyring_username=arguments.keyring_username,
        )
    except ValueError as error:
        parser.exit(1, f"{error}\n")
    except subprocess.CalledProcessError as error:
        parser.exit(
            error.returncode, "Installation failed; check the uv error above.\n"
        )


if __name__ == "__main__":
    main()
