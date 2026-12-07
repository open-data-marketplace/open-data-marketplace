"""Explicit deployment-time provisioning; runtime connectors only LOAD signed extensions."""

import duckdb


def main() -> None:
    # Provision under the same OS user and platform as the API/worker, or package this signed cache offline.
    with duckdb.connect(":memory:") as connection:
        connection.execute("INSTALL httpfs")
        connection.execute("INSTALL quack")


if __name__ == "__main__":
    main()
