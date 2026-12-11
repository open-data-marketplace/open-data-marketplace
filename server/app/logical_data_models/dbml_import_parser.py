"""Parse a bounded logical DBML subset without executing SQL or fetching sources.

Unsupported structural constructs fail explicitly. Physical settings that have no
logical equivalent are reported as warnings rather than silently imported.
"""

import re
from dataclasses import dataclass, field

from fastapi import HTTPException

# Reject excess logical Attributes during parsing, before duplicate detection or relationship resolution.
MAX_IMPORT_COLUMNS = 10000


@dataclass
class Column:
    name: str
    data_type: str
    definition: str | None = None
    primary: bool = False
    mandatory: bool = False
    foreign: bool = False


@dataclass
class Entity:
    name: str
    definition: str | None = None
    columns: list[Column] = field(default_factory=list)


@dataclass
class Reference:
    name: str
    source: str
    source_columns: list[str]
    target: str
    target_columns: list[str]
    operator: str


@dataclass
class Document:
    entities: dict[str, Entity] = field(default_factory=dict)
    references: list[Reference] = field(default_factory=list)
    enums: dict[str, list[str]] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


# Keep line breaks for column boundaries and source locations in validation errors.
_TOKEN = re.compile(
    r"(?P<space>[^\S\n]+)|(?P<comment>//[^\n]*|/\*[\s\S]*?\*/)"
    r"|(?P<string>'''[\s\S]*?'''|'(?:\\.|[^'\\])*'|\"(?:\\.|[^\"\\])*\")"
    r"|(?P<word>[\w$]+)|(?P<symbol><>|[{}\[\]():,.<>\-+;\n])"
    r"|(?P<expression>`(?:\\.|[^`\\])*`)",
    re.UNICODE,
)


class Parser:
    def __init__(self, content: str):
        # Bound token count before building a plan; imported text is never executed.
        self.tokens: list[tuple[str, str, int]] = []
        self.index = 0
        position = 0
        line = 1
        for match in _TOKEN.finditer(content):
            if match.start() != position:
                self.fail(
                    "Unsupported character or unterminated string.",
                    content[:position].count("\n") + 1,
                )
            position = match.end()
            token_line = line
            line += match.group().count("\n")
            kind = match.lastgroup or ""
            if kind not in ("space", "comment"):
                self.tokens.append((match.group(), kind, token_line))
            if len(self.tokens) > 100000:
                self.fail("The file contains too many DBML elements.")
        if position != len(content):
            self.fail(
                "Unsupported character or unterminated string.",
                content[:position].count("\n") + 1,
            )
        self.index = 0
        self.document = Document()
        self.aliases: dict[str, str] = {}
        self.column_count = 0

    def fail(self, message: str, line: int | None = None):
        # Validation names the source line without exposing server exception details.
        if line is None:
            line = (
                self.tokens[min(self.index, len(self.tokens) - 1)][2]
                if self.tokens
                else 1
            )
        raise HTTPException(422, f"DBML line {line}: {message}")

    def peek(self) -> str:
        # An empty sentinel makes truncated documents fail at their expected delimiter.
        return self.tokens[self.index][0] if self.index < len(self.tokens) else ""

    def take(self, expected: str | None = None) -> str:
        # Keywords are case insensitive, while quoted business names retain their spelling.
        value = self.peek()
        if not value or (expected is not None and value.lower() != expected.lower()):
            self.fail(f"Expected {expected or 'a value'}.")
        self.index += 1
        return value

    def lines(self):
        # Newlines and semicolons separate declarations outside settings.
        while self.peek() in ("\n", ";"):
            self.index += 1

    def name(self) -> str:
        # Logical codes must fit the existing database contracts, including schema qualification.
        token = self.take()
        if not (token.startswith('"') or re.fullmatch(r"[\w$]+", token)):
            self.fail("Expected an identifier or a double-quoted name.")
        value = self.unquote(token)
        if not value or len(value) > 100:
            self.fail("Names must contain 1–100 characters.")
        return value

    @staticmethod
    def unquote(value: str) -> str:
        # DBML notes and quoted names preserve their text, including escaped quote characters.
        if value.startswith("'''"):
            return value[3:-3]
        if value.startswith(("'", '"')):
            return re.sub(r"\\(.)", r"\1", value[1:-1])
        return value

    def qualified(self) -> str:
        # A schema prefix is part of the Entity identity; identical table names may coexist.
        parts = [self.name()]
        while self.peek() == ".":
            self.take()
            parts.append(self.name())
        name = ".".join(parts)
        if len(name) > 100:
            self.fail("Qualified names must fit 100 characters.")
        return name

    def settings(self) -> list[list[str]]:
        # Split settings only at their outer commas; numeric type parameters and composites remain intact.
        self.take("[")
        groups: list[list[str]] = [[]]
        depth = 0
        while self.peek() and not (self.peek() == "]" and depth == 0):
            value = self.take()
            if value in ("(", "["):
                depth += 1
            elif value in (")", "]"):
                depth -= 1
            if value == "," and depth == 0:
                groups.append([])
            elif value != "\n":
                groups[-1].append(value)
        self.take("]")
        return [group for group in groups if group]

    def note(self) -> str:
        # Notes can use inline text or the DBML block form.
        if self.peek() == ":":
            self.take()
            return self.unquote(self.take())
        self.take("{")
        self.lines()
        text = self.unquote(self.take())
        self.lines()
        self.take("}")
        return text

    def endpoint(self) -> tuple[str, list[str]]:
        # Composite references retain their declared Attribute order.
        parts = [self.name()]
        while self.peek() == ".":
            self.take()
            if self.peek() == "(":
                self.take()
                columns = [self.name()]
                while self.peek() == ",":
                    self.take()
                    columns.append(self.name())
                self.take(")")
                return ".".join(parts), columns
            parts.append(self.name())
        if len(parts) < 2:
            self.fail("References must name a Table and column.")
        return ".".join(parts[:-1]), [parts[-1]]

    def reference(self):
        # Both named and unnamed short/block references resolve after all Tables are read.
        self.take("ref")
        name = ""
        if self.peek() not in (":", "{"):
            name = self.name()
        delimiter = self.take()
        if delimiter not in ("{", ":"):
            self.fail("Expected ':' or '{' after a Ref name.")
        block = delimiter == "{"
        self.lines()
        source, source_columns = self.endpoint()
        operator = self.take()
        if operator not in (">", "<", "-", "<>"):
            self.fail("Expected a relationship operator: >, <, - or <>.")
        target, target_columns = self.endpoint()
        if self.peek() == "[":
            self.settings()
            self.document.warnings.append(
                "Physical relationship settings are not imported."
            )
        if block:
            self.lines()
            self.take("}")
        self.document.references.append(
            Reference(name, source, source_columns, target, target_columns, operator)
        )

    def table(self):
        # Tables become Logical Entities; columns become their Logical Attributes.
        self.take("table")
        name = self.qualified()
        if name.casefold() in {key.casefold() for key in self.document.entities}:
            self.fail(f"Duplicate Table identity: {name}.")
        if self.peek().lower() == "as":
            self.take()
            alias = self.name()
            if alias in self.aliases:
                self.fail(f"Duplicate Table alias: {alias}.")
            self.aliases[alias] = name
        entity = Entity(name)
        if self.peek() == "[":
            for setting in self.settings():
                if setting[0].lower() == "note" and len(setting) == 3:
                    entity.definition = self.unquote(setting[2])
                else:
                    self.document.warnings.append(
                        f"{name}: visual Table settings are not imported."
                    )
        self.lines()
        self.take("{")
        self.lines()
        column_names: set[str] = set()
        while self.peek() and self.peek() != "}":
            if self.peek().lower() == "note":
                self.take()
                entity.definition = self.note()
            elif self.peek().lower() == "indexes":
                self.indexes(entity)
            else:
                column = Column(self.name(), self.qualified())
                # Check duplicates once per name and reject excess columns before parsing their remaining settings.
                normalized = column.name.casefold()
                if normalized in column_names:
                    self.fail(f"Duplicate column: {name}.{column.name}.")
                column_names.add(normalized)
                self.column_count += 1
                if self.column_count > MAX_IMPORT_COLUMNS:
                    self.fail("Import at most 10,000 columns and 2,000 relationships.")
                if self.peek() == "(":
                    self.take()
                    parameters = [self.take()]
                    while self.peek() == ",":
                        self.take()
                        parameters.append(self.take())
                    self.take(")")
                    if not all(p.isdigit() for p in parameters) or len(parameters) > 2:
                        self.fail(
                            "Only numeric length or precision/scale type parameters are supported."
                        )
                    column.data_type += "(" + ",".join(parameters) + ")"
                if self.peek() == "[":
                    for setting in self.settings():
                        key = " ".join(setting).lower()
                        if key in ("pk", "primary key"):
                            column.primary = True
                            column.mandatory = True
                        elif key == "not null":
                            column.mandatory = True
                        elif key == "null":
                            pass
                        elif setting[0].lower() == "note" and len(setting) == 3:
                            column.definition = self.unquote(setting[2])
                        elif setting[0].lower() == "ref" and len(setting) >= 5:
                            # Reuse the reference grammar to validate inline endpoints too.
                            endpoint_text = "".join(setting[3:])
                            nested = Parser(
                                f'Ref: "{name}"."{column.name}" {setting[2]} {endpoint_text}'
                            )
                            nested.reference()
                            self.document.references.extend(nested.document.references)
                        else:
                            self.document.warnings.append(
                                f"{name}.{column.name}: setting '{setting[0]}' has no imported logical equivalent."
                            )
                entity.columns.append(column)
            if self.peek() not in ("\n", ";", "}"):
                self.fail("Expected a new line after the column or note.")
            self.lines()
        self.take("}")
        if not entity.columns:
            self.fail(f"Table {name} needs at least one column.")
        self.document.entities[name] = entity

    def indexes(self, entity: Entity):
        # Composite primary indexes set identifier flags; physical indexes remain a visible limitation.
        self.take("indexes")
        self.lines()
        self.take("{")
        self.lines()
        while self.peek() and self.peek() != "}":
            columns: list[str] = []
            composite = self.peek() == "("
            if composite:
                self.take()
            columns.append(self.name())
            while self.peek() == ",":
                self.take()
                columns.append(self.name())
            if composite:
                self.take(")")
            settings = self.settings() if self.peek() == "[" else []
            if any(" ".join(s).lower() in ("pk", "primary key") for s in settings):
                for name in columns:
                    column = next((c for c in entity.columns if c.name == name), None)
                    if column is None:
                        self.fail(f"Primary index references unknown column {name}.")
                    column.primary = column.mandatory = True
            else:
                self.document.warnings.append(
                    f"{entity.name}: physical indexes are not imported."
                )
            self.lines()
        self.take("}")

    def parse(self) -> Document:
        # Reject unknown structural syntax instead of approving a partial logical structure.
        self.lines()
        while self.peek():
            keyword = self.peek().lower()
            if keyword == "table":
                self.table()
            elif keyword == "ref":
                self.reference()
            elif keyword == "enum":
                self.take()
                name = self.qualified()
                self.lines()
                self.take("{")
                self.lines()
                values: list[str] = []
                while self.peek() and self.peek() != "}":
                    values.append(self.unquote(self.take()))
                    if self.peek() == "[":
                        self.settings()
                        self.document.warnings.append(
                            f"{name}: Enum value notes are not imported."
                        )
                    self.lines()
                self.take("}")
                if name in self.document.enums or not values:
                    self.fail("Enums must be non-empty and uniquely named.")
                self.document.enums[name] = values
            elif keyword == "project":
                self.take()
                self.name()
                self.take("{")
                while self.peek() and self.peek() != "}":
                    self.take()
                self.take("}")
                self.document.warnings.append(
                    "Project metadata is ignored; the form supplies model details."
                )
            else:
                self.fail(
                    f"Unsupported construct '{self.peek()}'. Remove it or convert it to Tables, Enums and Refs."
                )
            self.lines()
        if not self.document.entities or len(self.document.entities) > 500:
            self.fail("Import between 1 and 500 Tables.")
        if (
            sum(len(e.columns) for e in self.document.entities.values())
            > MAX_IMPORT_COLUMNS
            or len(self.document.references) > 2000
        ):
            self.fail("Import at most 10,000 columns and 2,000 relationships.")
        # Retain per-definition import budgets alongside the file/entity limits; PostgreSQL storage is not the bound.
        for entity in self.document.entities.values():
            definitions = [
                entity.definition,
                *(column.definition for column in entity.columns),
            ]
            if any(
                text is not None and len(text.encode("utf-8")) > 60000
                for text in definitions
            ):
                self.fail("Entity and Attribute definitions must fit 60 KB each.")
            if any(len(column.data_type) > 255 for column in entity.columns):
                self.fail("Attribute data type declarations must fit 255 characters.")
        self.resolve()
        self.document.warnings = list(dict.fromkeys(self.document.warnings))
        return self.document

    def resolve(self):
        # Resolve aliases and require every reference endpoint to belong to the uploaded model.
        reference_names: set[str] = set()
        for ref in self.document.references:
            ref.source = self.aliases.get(ref.source, ref.source)
            ref.target = self.aliases.get(ref.target, ref.target)
            for side in ("source", "target"):
                name: str = getattr(ref, side)
                entity = self.document.entities.get(name) or self.document.entities.get(
                    "public." + name
                )
                if entity is None:
                    self.fail(f"Reference uses an unknown Table: {name}.")
                setattr(ref, side, entity.name)
                columns: list[str] = getattr(ref, side + "_columns")
                if len(set(columns)) != len(columns) or any(
                    c not in {a.name for a in entity.columns} for c in columns
                ):
                    self.fail(f"Reference uses unknown or repeated columns in {name}.")
            if len(ref.source_columns) != len(ref.target_columns):
                self.fail(
                    "Composite reference endpoints must have the same number of columns."
                )
            if not ref.name:
                from hashlib import sha256

                key = repr(
                    (
                        ref.source,
                        ref.source_columns,
                        ref.operator,
                        ref.target,
                        ref.target_columns,
                    )
                )
                ref.name = "ref_" + sha256(key.encode()).hexdigest()[:24]
            if ref.name.casefold() in reference_names:
                self.fail(f"Duplicate relationship identity: {ref.name}.")
            reference_names.add(ref.name.casefold())
            if ref.operator != "<>":
                entity = self.document.entities[
                    ref.target if ref.operator == "<" else ref.source
                ]
                names = (
                    ref.target_columns if ref.operator == "<" else ref.source_columns
                )
                for column in entity.columns:
                    if column.name in names:
                        column.foreign = True
        if self.document.references:
            self.document.warnings.append(
                "DBML multiplicity and column nullability determine cardinalities. Logical annotations in comments are not imported."
            )


def parse_dbml(content: str) -> Document:
    # UTF-8 BOMs from desktop editors are accepted without becoming business names.
    return Parser(content.lstrip("\ufeff")).parse()
