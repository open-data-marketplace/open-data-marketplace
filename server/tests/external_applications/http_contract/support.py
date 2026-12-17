"""Check transport authorization and response schemas before domain assertions."""

from dataclasses import dataclass, field
from time import perf_counter

import httpx
from jsonschema import Draft202012Validator, FormatChecker
from jsonschema.exceptions import ValidationError


@dataclass(frozen=True)
class Credential:
    """Keep the one-time token out of failure representations."""

    application_id: int
    token_id: int
    token: str = field(repr=False)


def status(response: httpx.Response, expected: int) -> None:
    # Report the operation and validation locations without echoing credentials or request bodies.
    if response.status_code != expected:
        detail = (
            response.json().get("detail")
            if response.headers.get("content-type", "").startswith("application/json")
            else None
        )
        if isinstance(detail, list):
            detail = [(item.get("loc"), item.get("type")) for item in detail]
        credential = response.request.headers.get("authorization", "").partition(" ")[2]
        if credential:
            detail = str(detail).replace(credential, "<redacted>")
        raise AssertionError(
            f"{response.request.method} {response.request.url.path}: "
            f"HTTP {response.status_code}, expected {expected}. {detail}"
        )


def validate_json(response, contract, components):
    # Schema diagnostics identify the failed field without displaying a response that might contain private data.
    try:
        Draft202012Validator(
            {**contract, "components": components}, format_checker=FormatChecker()
        ).validate(response.json())
    except ValidationError as error:
        raise AssertionError(
            f"{response.request.method} {response.request.url.path}: "
            f"response violated {error.validator} at {list(error.absolute_path)}"
        ) from None


class ApplicationHTTP:
    """Send every application operation over HTTP with isolated credentials."""

    def __init__(
        self, client, admin, schema, credentials, read_codes, record, prefix=""
    ):
        # Administrative preparation never shares cookies with the application client.
        self.client = client
        self.admin = admin
        self.schema = schema
        self.credentials = credentials
        self.read_codes = read_codes
        self.record = record
        self.prefix = prefix
        self.checked: set[str] = set()

    def request(self, method, path, *, token=None, **options):
        # A caller receives only the explicitly selected credential.
        headers = dict(options.pop("headers", {}))
        if token is not None:
            headers["Authorization"] = f"Bearer {token}"
        return self.client.request(
            method, self.prefix + path, headers=headers, **options
        )

    def call(self, operation, *, path=None, expected=200, caller="all", **options):
        # Verify the same valid request is denied before executing a mutation with its authorized caller.
        method, template = operation.split(" ", 1)
        path = path or template
        reference = self.schema["paths"][template][method.lower()]
        required = set(reference.get("x-application-permissions", ()))
        for token, code in (
            (None, 401),
            ("invalid-test-credential", 401),
            (self.credentials["none"].token, 403),
            (self.credentials["disabled"].token, 401),
            (self.credentials["expired"].token, 401),
            (self.credentials["revoked"].token, 401),
        ):
            denied = self.request(method, path, token=token, **options)
            status(denied, code)
            contract = reference["responses"][str(code)]["content"]["application/json"][
                "schema"
            ]
            validate_json(denied, contract, self.schema["components"])
        supplied = dict(options)
        supplied["headers"] = {
            **options.get("headers", {}),
            "Authorization": "Basic not-a-bearer-credential",
        }
        status(self.client.request(method, self.prefix + path, **supplied), 401)
        if not required or not required <= self.read_codes:
            status(
                self.request(
                    method, path, token=self.credentials["read_only"].token, **options
                ),
                403,
            )
        if "json" in options:
            # Use an invalid JSON object and a valid non-object body to exercise transport validation.
            invalid = {**options.get("headers", {}), "Content-Type": "application/json"}
            for body in ("{", "[]"):
                status(
                    self.request(
                        method,
                        path,
                        token=self.credentials[caller].token,
                        headers=invalid,
                        content=body,
                    ),
                    422,
                )
            # Omit each required top-level field from an otherwise valid request.
            body_schema = reference["requestBody"]["content"]["application/json"][
                "schema"
            ]
            if schema_ref := body_schema.get("$ref"):
                body_schema = self.schema["components"]["schemas"][
                    schema_ref.rsplit("/", 1)[-1]
                ]
            for field_name in body_schema.get("required", ()):
                incomplete = {
                    key: value
                    for key, value in options["json"].items()
                    if key != field_name
                }
                response = self.request(
                    method,
                    path,
                    token=self.credentials[caller].token,
                    **{**options, "json": incomplete},
                )
                status(response, 422)
                assert any(
                    error["loc"] == ["body", field_name] and error["type"] == "missing"
                    for error in response.json()["detail"]
                ), f"{operation} omitted the validation error for {field_name}"
        for parameter in reference.get("parameters", ()):
            if parameter["in"] == "query" and parameter["name"] == "limit":
                maximum = parameter["schema"].get("maximum")
                if isinstance(maximum, (int, float)):
                    status(
                        self.request(
                            method,
                            path,
                            token=self.credentials[caller].token,
                            params={
                                **options.get("params", {}),
                                "limit": int(maximum) + 1,
                            },
                        ),
                        422,
                    )
        start = perf_counter()
        response = self.request(
            method, path, token=self.credentials[caller].token, **options
        )
        elapsed = perf_counter() - start
        status(response, expected)
        response_spec = reference["responses"][str(expected)]
        if expected == 204:
            assert response.content == b""
        else:
            content_type = response.headers["content-type"].split(";", 1)[0]
            if content_type == "application/json":
                contract = response_spec["content"][content_type]["schema"]
                # Schema checks complement independently asserted values and relationships in each workflow.
                validate_json(response, contract, self.schema["components"])
                for internal in (
                    '"token_hash":',
                    '"encrypted_password":',
                    '"password":',
                ):
                    if internal in response.text:
                        raise AssertionError(f"{operation} disclosed a private field")
            else:
                assert (
                    response_spec["content"]["application/octet-stream"]["schema"][
                        "format"
                    ]
                    == "binary"
                )
                assert response.content
        self.checked.add(operation)
        self.record(
            "application_operation", f"{operation} | {expected} | {elapsed:.6f}"
        )
        return response

    def complete(self, operations):
        # A registered workflow must execute every operation it claims to cover.
        assert self.checked == set(operations)
