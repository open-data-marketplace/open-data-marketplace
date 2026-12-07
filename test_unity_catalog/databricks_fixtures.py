"""Managed Delta fixture operations retain the portable simulation's journals and identity fences."""

import copy
import hashlib
import json
import os
import re
import time
from urllib.error import HTTPError
from urllib.parse import unquote
from urllib.request import Request, urlopen

import seed_unity_catalog_demo as seed
import simulate_unity_catalog as simulation


def identifier(name):
    # Every fixture identifier is quoted separately; no caller supplies executable SQL.
    return "`" + name.replace("`", "``") + "`"


def literal(value):
    # Synthetic values and descriptions use Databricks string-literal escaping.
    return "'" + str(value).replace("\\", "\\\\").replace("'", "\\'") + "'"


class DatabricksFixtureClient(simulation.Client):
    def __init__(self, workspace, warehouse_id, allowed_catalogs, timeout=30):
        # A frozen allowlist bounds all writes, including recovery of uncertain operations.
        if not re.fullmatch(r"https://[a-zA-Z0-9.-]+\.databricks\.com", workspace):
            raise ValueError("Use the configured HTTPS Databricks workspace")
        if not allowed_catalogs or not all(
            re.fullmatch(r"[a-zA-Z0-9_]+", name) for name in allowed_catalogs
        ):
            raise ValueError("An explicit fixture catalog allowlist is required")
        super().__init__(workspace + "/api/2.1/unity-catalog", timeout)
        self.workspace = workspace
        self.warehouse_id = warehouse_id
        self.allowed_catalogs = frozenset(allowed_catalogs)
        self.token = os.environ["UNITY_CATALOG_TOKEN"]

    def execute_sql(self, statement):
        # Only fixture methods call this writer; failed submissions are never blindly retried.
        def send(path, body=None):
            request = Request(
                self.workspace + path,
                data=json.dumps(body).encode() if body is not None else None,
                headers={
                    "Authorization": "Bearer " + self.token,
                    "Content-Type": "application/json",
                },
            )
            try:
                with urlopen(request, timeout=self.timeout) as response:
                    return json.load(response)
            except HTTPError as error:
                status = error.code
                error.close()
                raise RuntimeError(
                    f"Fixture statement HTTP {status}; provider body withheld"
                ) from None

        result = send(
            "/api/2.0/sql/statements",
            {
                "warehouse_id": self.warehouse_id,
                "statement": statement,
                "wait_timeout": "10s",
                "on_wait_timeout": "CONTINUE",
            },
        )
        deadline = time.monotonic() + 300
        while result["status"]["state"] in {"PENDING", "RUNNING"}:
            if time.monotonic() > deadline:
                raise RuntimeError(
                    "Fixture statement deadline; retain journal and inspect provider outcome"
                )
            time.sleep(1)
            result = send("/api/2.0/sql/statements/" + result["statement_id"])
        if result["status"]["state"] != "SUCCEEDED":
            raise RuntimeError(
                "Fixture statement failed; provider SQL and error body withheld"
            )
        return result

    def require_owned(self, name):
        # Delete and create authority never comes from a matching human-readable prefix alone.
        if name.split(".")[0] not in self.allowed_catalogs:
            raise ValueError("Fixture write outside the frozen catalog allowlist")
        return ".".join(identifier(part) for part in name.split("."))

    def request(self, method, path, body=None):
        # Catalogs and schemas use the supported REST operations; managed table writes use SQL.
        if method == "POST" and path == "/catalogs":
            name = body["name"]
            quoted = self.require_owned(name)
            self.execute_sql(
                f"CREATE CATALOG {quoted} COMMENT {literal(body.get('comment', ''))}"
            )
            return super().request(
                "PATCH", "/catalogs/" + name, {"properties": body["properties"]}
            )
        if method == "POST" and path == "/schemas":
            self.require_owned(body["catalog_name"])
        if method == "POST" and path == "/tables":
            name = ".".join(
                body[key] for key in ["catalog_name", "schema_name", "name"]
            )
            quoted = self.require_owned(name)
            columns = []
            for column in body["columns"]:
                definition = identifier(column["name"]) + " " + column["type_text"]
                if not column["nullable"]:
                    definition += " NOT NULL"
                if column.get("comment") is not None:
                    definition += " COMMENT " + literal(column["comment"])
                columns.append(definition)
            properties = {
                key: value
                for key, value in body["properties"].items()
                if key != "demo.csv.header"
            }
            options = ",".join(
                literal(key) + "=" + literal(value) for key, value in properties.items()
            )
            self.execute_sql(
                f"CREATE TABLE {quoted} ({','.join(columns)}) USING DELTA COMMENT {literal(body.get('comment', ''))} TBLPROPERTIES ({options})"
            )
            return {}
        if method == "DELETE" and path.startswith("/tables/"):
            name = unquote(path[len("/tables/") :])
            self.execute_sql("DROP TABLE " + self.require_owned(name))
            return {}
        if method != "GET" and not (method == "POST" and path == "/schemas"):
            raise ValueError(
                "Only journaled fixture table deletion and fixture creation are supported"
            )
        return super().request(method, path, body)

    def provider_id(self, kind, value):
        # Databricks omits catalog UUIDs; retain explicit creation-generation evidence instead of inventing a native ID.
        if kind == "catalogs" and not value.get("id"):
            if not isinstance(value.get("created_at"), int) or not value.get(
                "metastore_id"
            ):
                raise RuntimeError(
                    "Catalog creation identity is unavailable; refuse an unverifiable fixture"
                )
            evidence = [value["metastore_id"], value["name"], value["created_at"]]
            return (
                "dbx:catalog:generation:"
                + hashlib.sha256(json.dumps(evidence).encode()).hexdigest()
            )
        return super().provider_id(kind, value)

    def matches(self, existing, expected):
        # Managed Delta differs from local CSV; identity and complete simulation ownership metadata remain strict.
        expected = copy.deepcopy(expected)
        actual = copy.deepcopy(existing)
        if "columns" in expected:
            expected["table_type"] = "MANAGED"
            expected["data_source_format"] = "DELTA"
            expected.pop("storage_location", None)
            properties = expected.get("properties", {})
            properties.pop("demo.csv.header", None)
            if any(
                key not in properties
                and not key.startswith(
                    ("delta.", "databricks.internal.", "spark.sql.statistics.")
                )
                and key
                not in {"clusteringColumns", "clusterByAuto", "io.unitycatalog.tableId"}
                for key in actual.get("properties", {})
            ):
                return False
            actual["properties"] = {
                key: actual.get("properties", {}).get(key) for key in properties
            }
            for column in expected["columns"]:
                if column.get("type_name") == "DECIMAL":
                    column["type_precision"] = column["type_scale"] = 0
            # Databricks embeds each column comment in type_json; compare the same logical type without JSON formatting differences.
            for column in list(expected["columns"]) + list(actual.get("columns", [])):
                if isinstance(column.get("type_json"), str):
                    try:
                        native = json.loads(column["type_json"])
                    except (ValueError, TypeError):
                        return False
                    if isinstance(native, dict) and isinstance(
                        native.get("metadata"), dict
                    ):
                        if native["metadata"].get("comment") == column.get("comment"):
                            native["metadata"].pop("comment", None)
                    column["type_json"] = json.dumps(
                        native, sort_keys=True, separators=(",", ":")
                    )
            for column in actual.get("columns", []):
                if isinstance(column.get("type_text"), str):
                    column["type_text"] = column["type_text"].lower().replace(" ", "")
        return simulation.matches(actual, expected)

    def after_create(self, kind, name, payload, rows):
        # A resumed create intent must populate and verify the table even if CREATE committed before a crash.
        if kind != "tables":
            return
        quoted = self.require_owned(name)
        values = []
        for row in range(1, rows + 1):
            values.append(
                "("
                + ",".join(
                    f"CAST({literal(seed.value(column, row))} AS {column['type_text']})"
                    for column in payload["columns"]
                )
                + ")"
            )
        self.execute_sql(
            f"INSERT INTO {quoted} SELECT * FROM VALUES {','.join(values)} WHERE NOT EXISTS (SELECT 1 FROM {quoted})"
        )
        result = self.execute_sql("SELECT count(*) FROM " + quoted)
        if int(result["result"]["data_array"][0][0]) != rows:
            raise RuntimeError(
                "Managed fixture row count differs; retain journal and investigate"
            )
