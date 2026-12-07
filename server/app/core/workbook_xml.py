"""Preflight XML and worksheet geometry before openpyxl reads user workbooks."""

import re
from collections.abc import Iterator
from typing import IO
from xml.etree.ElementTree import Element

from defusedxml.ElementTree import iterparse
from openpyxl.utils.cell import column_index_from_string

MAX_XML_DEPTH = 64
MAX_XML_ELEMENTS = 1_000_000
MAX_WORKSHEET_COLUMNS = 64
SHEET = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
CELL_COORDINATE = re.compile(r"([A-Z]{1,3})([1-9][0-9]{0,6})")


class WorkbookXmlLimit(ValueError):
    """The file exceeds the complexity supported by Marketplace workbooks."""


class WorkbookExternalLink(ValueError):
    """An Excel part references external content."""


def bounded_xml_elements(stream: IO[bytes]) -> Iterator[Element]:
    # Enforce the same structural limits for imported and retained workbooks.
    stack: list[Element] = []
    elements = 0
    for event, node in iterparse(stream, events=("start", "end"), forbid_dtd=True):
        if event == "end":
            stack.pop()
            if stack:
                stack[-1].remove(node)
            node.clear()
            continue
        elements += 1
        stack.append(node)
        if elements > MAX_XML_ELEMENTS or len(stack) > MAX_XML_DEPTH:
            raise WorkbookXmlLimit("A workbook XML part exceeds its structure limit.")
        yield node


def validate_workbook_xml(stream: IO[bytes]) -> None:
    # Validate geometry separately so retained evidence can keep ordinary spreadsheet widths.
    cells = column = 0
    for node in bounded_xml_elements(stream):
        if node.attrib.get("TargetMode") == "External":
            raise WorkbookExternalLink("External workbook links are not supported.")
        if node.tag == SHEET + "row":
            cells = column = 0
        elif node.tag == SHEET + "c":
            # Sparse columns still expand to cells when openpyxl constructs a worksheet row.
            cells += 1
            column += 1
            coordinate = node.get("r")
            if coordinate is not None:
                match = CELL_COORDINATE.fullmatch(coordinate)
                if match is None or int(match[2]) > 1048576:
                    raise ValueError(
                        "Workbook contains an invalid worksheet cell reference."
                    )
                column = column_index_from_string(match[1])
            if max(cells, column) > MAX_WORKSHEET_COLUMNS:
                raise WorkbookXmlLimit("A worksheet row exceeds the 64-column limit.")
