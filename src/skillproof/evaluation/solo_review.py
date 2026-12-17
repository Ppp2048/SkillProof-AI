"""Local, label-only completion and machine-comparison workflow for Phase III-G.

This module deliberately reads saved machine assessments only after all 380
human labels have been checked. It does not infer, repair, or adjudicate labels.
"""

from __future__ import annotations

import csv
import html
import json
import posixpath
import re
import time
import zipfile
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Iterable
from xml.etree import ElementTree as ET


LABELS = (
    "mention_only",
    "supported",
    "strongly_demonstrated",
    "abstain_insufficient_evidence",
)
EXPECTED_CASE_COUNT = 380
REVIEW_HEADERS = (
    "case_id",
    "skill_claim",
    "candidate_evidence",
    "human_label",
    "review_completed",
    "reviewed_at_local",
)
NS = {
    "main": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
    "rel": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "pkgrel": "http://schemas.openxmlformats.org/package/2006/relationships",
}


def write_solo_review_workbook(path: Path, cases: list[dict[str, str]]) -> Path:
    """Create the local XLSX using a minimal OOXML package (stdlib only).

    The normal artifact exporter is preferred for spreadsheet work. In this
    Windows environment it fails before export, and Excel COM is denied, so
    this deliberately small writer emits only the features used by this form.
    """
    path = Path(path)
    if len(cases) != EXPECTED_CASE_COUNT:
        raise SoloReviewError(f"Workbook creation requires exactly {EXPECTED_CASE_COUNT} cases")
    ids = [case.get("case_id", "") for case in cases]
    if any(not pair_id for pair_id in ids) or len(set(ids)) != EXPECTED_CASE_COUNT:
        raise SoloReviewError("Workbook creation requires 380 nonempty unique case IDs")
    for case in cases:
        if not case.get("skill_claim") or not case.get("candidate_evidence"):
            raise SoloReviewError(f"Missing claim or evidence for {case.get('case_id', '<unknown>')}")
        if len(case["candidate_evidence"]) > 32767:
            raise SoloReviewError(f"Evidence exceeds Excel's cell text limit for {case['case_id']}")
    if path.exists():
        raise FileExistsError(f"Refusing to overwrite existing workbook: {path}")

    instruction_rows = [
        ("Task", "Read the full candidate_evidence cell and select one human_label for the claimed skill. The label describes evidence in supplied text, not verified real-world proficiency."),
        ("mention_only", "The claim is interpretable, but the supplied context gives no meaningful, attributable application."),
        ("supported", "The text connects the skill to a concrete task or responsibility, with limited contribution, method, or outcome detail."),
        ("strongly_demonstrated", "The text connects a specific candidate contribution to substantive application detail and a relevant outcome or a second distinct substantive application."),
        ("abstain_insufficient_evidence", "Ambiguity, conflicting accounts, unclear attribution, or unusable context prevents a dependable textual assessment. Lack of application alone is normally mention_only."),
        ("Review fields", "Only human_label is an input. review_completed and reviewed_at_local are formula-driven. Keep them intact, use desktop Excel, and save after edits."),
        ("Evidence", "The evidence cell preserves the complete supplied context with source-path and role tags. If wrapped text is clipped, select the cell and read the formula bar or expand the row."),
        ("Independence", "Machine assessments are not included in this workbook. Do not inspect them before all 380 human labels have been saved."),
        ("After review", "Start the local watcher before review. It validates IDs, unchanged context, labels, and formulas; it compares to both saved machine reviewers only after all 380 labels are valid."),
        ("Interpretation", "This is a single-human, label-only exercise. It is not independent inter-rater reliability, multi-reviewer adjudication, or human ground truth."),
    ]

    shared: list[str] = []
    shared_index: dict[str, int] = {}
    total_shared_cells = 0

    def add_shared(value: str) -> int:
        nonlocal total_shared_cells
        total_shared_cells += 1
        if value not in shared_index:
            shared_index[value] = len(shared)
            shared.append(value)
        return shared_index[value]

    def cell(ref: str, value: str, style: int = 0) -> str:
        index = add_shared(value)
        style_attr = f' s="{style}"' if style else ""
        return f'<c r="{ref}" t="s"{style_attr}><v>{index}</v></c>'

    def row_xml(row_number: int, cells: list[str], height: int | None = None) -> str:
        ht = f' ht="{height}" customHeight="1"' if height is not None else ""
        return f'<row r="{row_number}"{ht}>' + "".join(cells) + "</row>"

    review_rows = [row_xml(2, [cell("B2", "SkillProof-AI | Phase III-G Solo Human Review", 1)], 30)]
    review_rows.append(row_xml(3, [cell("B3", "One reviewer | 380 candidate-skill cases | rubric phase2.1", 2)], 22))
    review_rows.append(row_xml(5, [cell(f"{col}5", header, 3) for col, header in zip("BCDEFG", REVIEW_HEADERS)], 28))
    for row_number, case in enumerate(cases, start=6):
        cells = [
            cell(f"B{row_number}", case["case_id"], 4),
            cell(f"C{row_number}", case["skill_claim"], 4),
            cell(f"D{row_number}", case["candidate_evidence"], 5),
            f'<c r="E{row_number}" s="6"/>',
            f'<c r="F{row_number}" s="7" t="str"><f>IF(E{row_number}=\"\",\"Pending\",\"Complete\")</f><v>Pending</v></c>',
            f'<c r="G{row_number}" s="8"><f>IF(E{row_number}=\"\",\"\",IF(G{row_number}=\"\",NOW(),G{row_number}))</f><v></v></c>',
        ]
        review_rows.append(row_xml(row_number, cells, 90))

    instruction_content = [
        row_xml(2, [cell("B2", "How to complete this review", 1)], 30),
        row_xml(3, [cell("B3", "Use the Review tab; complete exactly one dropdown label for every case.", 2)], 28),
        row_xml(5, [cell("B5", "Topic", 3), cell("C5", "Instruction", 3)], 25),
    ]
    for row_number, (topic, description) in enumerate(instruction_rows, start=6):
        height = min(110, max(38, 18 + 14 * ((len(description) + 106) // 107)))
        instruction_content.append(row_xml(row_number, [cell(f"B{row_number}", topic, 9), cell(f"C{row_number}", description, 10)], height))

    def sheet_xml(rows_xml: list[str], dimension: str, *, review: bool) -> str:
        if review:
            cols = '<cols><col min="1" max="1" width="3" customWidth="1"/><col min="2" max="2" width="31" customWidth="1"/><col min="3" max="3" width="25" customWidth="1"/><col min="4" max="4" width="96" customWidth="1"/><col min="5" max="5" width="34" customWidth="1"/><col min="6" max="6" width="22" customWidth="1"/><col min="7" max="7" width="22" customWidth="1"/><col min="8" max="8" width="3" customWidth="1"/></cols>'
            view = '<sheetViews><sheetView showGridLines="0" workbookViewId="0"><pane xSplit="1" ySplit="5" topLeftCell="B6" activePane="bottomRight" state="frozen"/><selection pane="bottomRight" activeCell="E6" sqref="E6"/></sheetView></sheetViews>'
            extra = ('<autoFilter ref="B5:G385"/>'
                     '<dataValidations count="1"><dataValidation type="list" allowBlank="1" showInputMessage="1" showErrorMessage="1" errorStyle="stop" promptTitle="Choose one label" prompt="Select one rubric label." errorTitle="Invalid label" error="Choose a value from the dropdown." sqref="E6:E385"><formula1>"mention_only,supported,strongly_demonstrated,abstain_insufficient_evidence"</formula1></dataValidation></dataValidations>')
            merges = '<mergeCells count="2"><mergeCell ref="B2:G2"/><mergeCell ref="B3:G3"/></mergeCells>'
        else:
            cols = '<cols><col min="1" max="1" width="3" customWidth="1"/><col min="2" max="2" width="30" customWidth="1"/><col min="3" max="3" width="112" customWidth="1"/><col min="4" max="7" width="3" customWidth="1"/></cols>'
            view = '<sheetViews><sheetView showGridLines="0" workbookViewId="0"><pane ySplit="5" topLeftCell="A6" activePane="bottomLeft" state="frozen"/><selection pane="bottomLeft" activeCell="B6" sqref="B6"/></sheetView></sheetViews>'
            extra = ""
            merges = '<mergeCells count="2"><mergeCell ref="B2:C2"/><mergeCell ref="B3:C3"/></mergeCells>'
        return (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                f'<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                f'<dimension ref="{dimension}"/>{view}<sheetFormatPr defaultRowHeight="15"/>{cols}'
                f'<sheetData>{"".join(rows_xml)}</sheetData>'
                f'{extra.split("<dataValidations", 1)[0] if review else ""}{merges}'
                f'{("<dataValidations" + extra.split("<dataValidations", 1)[1]) if review else ""}'
                f'<pageMargins left="0.3" right="0.3" top="0.5" bottom="0.5" header="0.2" footer="0.2"/>'
                f'</worksheet>')

    review_xml = sheet_xml(review_rows, "A1:H385", review=True)
    instructions_xml = sheet_xml(instruction_content, "A1:C15", review=False)
    shared_xml = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                  f'<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" count="{total_shared_cells}" uniqueCount="{len(shared)}">'
                  + "".join(f'<si><t xml:space="preserve">{html.escape(value, quote=False)}</t></si>' for value in shared)
                  + '</sst>')
    styles_xml = '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
<numFmts count="1"><numFmt numFmtId="164" formatCode="yyyy-mm-dd hh:mm:ss"/></numFmts>
<fonts count="5"><font><sz val="10"/><name val="Calibri"/><family val="2"/></font><font><b/><sz val="15"/><color rgb="FFFFFFFF"/><name val="Calibri"/><family val="2"/></font><font><sz val="10"/><color rgb="FF42586A"/><name val="Calibri"/><family val="2"/></font><font><b/><sz val="10"/><color rgb="FFFFFFFF"/><name val="Calibri"/><family val="2"/></font><font><b/><sz val="10"/><color rgb="FF243447"/><name val="Calibri"/><family val="2"/></font></fonts>
<fills count="6"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill><fill><patternFill patternType="solid"><fgColor rgb="FF1F3448"/><bgColor indexed="64"/></patternFill></fill><fill><patternFill patternType="solid"><fgColor rgb="FFEAF0F4"/><bgColor indexed="64"/></patternFill></fill><fill><patternFill patternType="solid"><fgColor rgb="FF35566F"/><bgColor indexed="64"/></patternFill></fill><fill><patternFill patternType="solid"><fgColor rgb="FFFFF5D9"/><bgColor indexed="64"/></patternFill></fill></fills>
<borders count="2"><border><left/><right/><top/><bottom/><diagonal/></border><border><left style="hair"><color rgb="FFD9E1E7"/></left><right style="hair"><color rgb="FFD9E1E7"/></right><top style="hair"><color rgb="FFD9E1E7"/></top><bottom style="thin"><color rgb="FFC7D3DC"/></bottom><diagonal/></border></borders>
<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
<cellXfs count="11"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/><xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyAlignment="1"><alignment vertical="center"/></xf><xf numFmtId="0" fontId="2" fillId="3" borderId="0" xfId="0" applyAlignment="1"><alignment vertical="center" wrapText="1"/></xf><xf numFmtId="0" fontId="3" fillId="4" borderId="1" xfId="0" applyAlignment="1"><alignment vertical="center" wrapText="1"/></xf><xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyAlignment="1"><alignment vertical="top" wrapText="1"/></xf><xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyAlignment="1"><alignment vertical="top" wrapText="1"/></xf><xf numFmtId="0" fontId="4" fillId="5" borderId="1" xfId="0" applyAlignment="1"><alignment horizontal="center" vertical="center"/></xf><xf numFmtId="0" fontId="2" fillId="3" borderId="1" xfId="0" applyAlignment="1"><alignment horizontal="center" vertical="center"/></xf><xf numFmtId="164" fontId="2" fillId="3" borderId="1" xfId="0" applyNumberFormat="1" applyAlignment="1"><alignment horizontal="center" vertical="center"/></xf><xf numFmtId="0" fontId="4" fillId="0" borderId="1" xfId="0" applyAlignment="1"><alignment vertical="top" wrapText="1"/></xf><xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyAlignment="1"><alignment vertical="top" wrapText="1"/></xf></cellXfs>
<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>
</styleSheet>'''
    workbook_xml = '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><bookViews><workbookView xWindow="0" yWindow="0" windowWidth="24000" windowHeight="12000" activeTab="0"/></bookViews><sheets><sheet name="Review" sheetId="1" r:id="rId1"/><sheet name="Instructions" sheetId="2" r:id="rId2"/></sheets><calcPr calcId="191029" calcMode="auto" fullCalcOnLoad="1" forceFullCalc="1" iterate="1" iterateCount="100" iterateDelta="0.001"/></workbook>'''
    workbook_rels = '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/><Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet2.xml"/><Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/><Relationship Id="rId4" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/sharedStrings" Target="sharedStrings.xml"/></Relationships>'''
    root_rels = '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/><Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/><Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/extended-properties" Target="docProps/app.xml"/></Relationships>'''
    content_types = '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/><Override PartName="/xl/worksheets/sheet2.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/><Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/><Override PartName="/xl/sharedStrings.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/><Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/><Override PartName="/docProps/app.xml" ContentType="application/vnd.openxmlformats-officedocument.extended-properties+xml"/></Types>'''
    core_props = '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"><dc:title>SkillProof-AI Phase III-G Solo Human Review</dc:title><dc:creator>SkillProof-AI</dc:creator><cp:lastModifiedBy>SkillProof-AI</cp:lastModifiedBy><dc:description>Local, label-only human review workbook.</dc:description></cp:coreProperties>'''
    app_props = '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties" xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes"><Application>Microsoft Excel</Application><TitlesOfParts><vt:vector size="2" baseType="lpstr"><vt:lpstr>Review</vt:lpstr><vt:lpstr>Instructions</vt:lpstr></vt:vector></TitlesOfParts></Properties>'''

    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, mode="x", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", content_types)
        archive.writestr("_rels/.rels", root_rels)
        archive.writestr("docProps/core.xml", core_props)
        archive.writestr("docProps/app.xml", app_props)
        archive.writestr("xl/workbook.xml", workbook_xml)
        archive.writestr("xl/_rels/workbook.xml.rels", workbook_rels)
        archive.writestr("xl/styles.xml", styles_xml)
        archive.writestr("xl/sharedStrings.xml", shared_xml)
        archive.writestr("xl/worksheets/sheet1.xml", review_xml)
        archive.writestr("xl/worksheets/sheet2.xml", instructions_xml)
    return path


class SoloReviewError(ValueError):
    """Input or output failed a strict Phase III-G solo-review check."""


def load_expected_cases(repository: Path) -> list[dict[str, str]]:
    """Read the frozen Phase III-G human packet identities and immutable context."""
    repository = Path(repository)
    plan_path = repository / "data/annotation/phase3g/batches-v1/plan.json"
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    batches = plan.get("batches")
    if not isinstance(batches, list) or len(batches) != 10:
        raise SoloReviewError("The frozen Phase III-G plan must contain exactly 10 batches")

    expected: list[dict[str, str]] = []
    seen: set[str] = set()
    for batch in batches:
        batch_id = batch["batch_id"]
        base = repository / "data/annotation/phase3g/batches-v1" / batch_id
        files: dict[str, dict[str, dict[str, str]]] = {}
        for reviewer in ("reviewer_a", "reviewer_b"):
            path = base / reviewer / "human_review.csv"
            with path.open("r", encoding="utf-8-sig", newline="") as stream:
                rows = list(csv.DictReader(stream))
            by_id: dict[str, dict[str, str]] = {}
            for row in rows:
                pair_id = row.get("pair_id", "")
                if not pair_id or pair_id in by_id:
                    raise SoloReviewError(f"Missing or duplicate pair_id in {path}")
                by_id[pair_id] = row
            files[reviewer] = by_id

        declared_ids = batch.get("pair_ids", [])
        a_ids = list(files["reviewer_a"])
        b_ids = list(files["reviewer_b"])
        if a_ids != declared_ids or b_ids != declared_ids:
            raise SoloReviewError(f"Assignment rows do not match the frozen plan for {batch_id}")
        for pair_id in declared_ids:
            if pair_id in seen:
                raise SoloReviewError(f"Duplicate pair_id across frozen assignments: {pair_id}")
            left = files["reviewer_a"][pair_id]
            right = files["reviewer_b"][pair_id]
            if left.get("claimed_skill") != right.get("claimed_skill") or left.get("source_text") != right.get("source_text"):
                raise SoloReviewError(f"Reviewer packets differ in immutable context for {pair_id}")
            if not left.get("claimed_skill") or not left.get("source_text"):
                raise SoloReviewError(f"Claim or evidence is empty for {pair_id}")
            seen.add(pair_id)
            expected.append({
                "case_id": pair_id,
                "skill_claim": left["claimed_skill"],
                "candidate_evidence": left["source_text"],
            })
    if len(expected) != EXPECTED_CASE_COUNT:
        raise SoloReviewError(f"Expected {EXPECTED_CASE_COUNT} assigned pairs, found {len(expected)}")
    return expected


def _column_number(address: str) -> int:
    letters = re.match(r"([A-Z]+)", address.upper())
    if not letters:
        raise SoloReviewError(f"Invalid spreadsheet cell reference: {address}")
    value = 0
    for character in letters.group(1):
        value = value * 26 + ord(character) - ord("A") + 1
    return value


def _cell_row(address: str) -> int:
    match = re.fullmatch(r"[A-Z]+(\d+)", address.upper())
    if match is None:
        raise SoloReviewError(f"Invalid spreadsheet cell reference: {address}")
    return int(match.group(1))


def _translate_shared_formula_rows(formula: str, base_row: int, target_row: int) -> str:
    """Translate relative A1 row references in an Excel shared formula."""
    delta = target_row - base_row
    if not delta:
        return formula
    reference = re.compile(r"(?<![A-Z0-9_])([A-Z]{1,3})(\$?)(\d+)(?![A-Z0-9_])", re.IGNORECASE)

    def shift(match: re.Match[str]) -> str:
        row = int(match.group(3))
        if match.group(2) == "$":
            return match.group(0)
        return f"{match.group(1)}{match.group(2)}{row + delta}"

    return reference.sub(shift, formula)


def _shared_strings(archive: zipfile.ZipFile) -> list[str]:
    try:
        root = ET.fromstring(archive.read("xl/sharedStrings.xml"))
    except KeyError:
        return []
    return [
        "".join(node.text or "" for node in item.findall(".//main:t", NS))
        for item in root.findall("main:si", NS)
    ]


def _review_sheet_path(archive: zipfile.ZipFile) -> str:
    workbook = ET.fromstring(archive.read("xl/workbook.xml"))
    relationships = ET.fromstring(archive.read("xl/_rels/workbook.xml.rels"))
    targets = {item.attrib["Id"]: item.attrib["Target"] for item in relationships.findall("pkgrel:Relationship", NS)}
    for sheet in workbook.findall("main:sheets/main:sheet", NS):
        if sheet.attrib.get("name") == "Review":
            relationship_id = sheet.attrib[f"{{{NS['rel']}}}id"]
            target = targets[relationship_id]
            return target.lstrip("/") if target.startswith("/") else posixpath.normpath(posixpath.join("xl", target))
    raise SoloReviewError("Workbook has no Review sheet")


def _cell_payload(cell: ET.Element, strings: list[str]) -> tuple[Any, str | None, str | None]:
    cell_type = cell.attrib.get("t")
    formula_node = cell.find("main:f", NS)
    value_node = cell.find("main:v", NS)
    formula = formula_node.text if formula_node is not None else None
    value: Any = value_node.text if value_node is not None else None
    if cell_type == "s" and value is not None:
        value = strings[int(value)]
    elif cell_type == "inlineStr":
        inline = cell.find("main:is", NS)
        value = "" if inline is None else "".join(node.text or "" for node in inline.findall(".//main:t", NS))
    elif cell_type == "b" and value is not None:
        value = value == "1"
    return value, formula, cell_type


def read_review_workbook(path: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Read the Review sheet using only Python's standard-library OOXML support."""
    path = Path(path)
    try:
        with zipfile.ZipFile(path, "r") as archive:
            strings = _shared_strings(archive)
            root = ET.fromstring(archive.read(_review_sheet_path(archive)))
    except (OSError, zipfile.BadZipFile, KeyError, ET.ParseError) as exc:
        raise SoloReviewError(f"Unable to read saved workbook: {exc}") from exc

    sheet_data = root.find("main:sheetData", NS)
    if sheet_data is None:
        raise SoloReviewError("Review sheet has no worksheet data")
    physical_rows: dict[int, dict[str, tuple[Any, str | None, str | None]]] = {}
    shared_formula_masters: dict[str, tuple[str, str, str | None]] = {}
    shared_formula_followers: list[tuple[str, str, str | None]] = []
    for row in sheet_data.findall("main:row", NS):
        for cell in row.findall("main:c", NS):
            reference = cell.attrib.get("r", "")
            row_match = re.search(r"(\d+)$", reference)
            if not row_match:
                continue
            row_number = int(row_match.group(1))
            physical_rows.setdefault(row_number, {})[reference] = _cell_payload(cell, strings)
            formula_node = cell.find("main:f", NS)
            if formula_node is not None and formula_node.attrib.get("t") == "shared":
                shared_index = formula_node.attrib.get("si")
                if shared_index is None:
                    raise SoloReviewError(f"Shared formula has no index at {reference}")
                if formula_node.text:
                    if shared_index in shared_formula_masters:
                        raise SoloReviewError(f"Duplicate shared-formula master {shared_index}")
                    shared_formula_masters[shared_index] = (
                        reference,
                        formula_node.text,
                        formula_node.attrib.get("ref"),
                    )
                else:
                    shared_formula_followers.append((reference, shared_index, formula_node.attrib.get("ref")))

    for reference, shared_index, follower_range in shared_formula_followers:
        master = shared_formula_masters.get(shared_index)
        if master is None:
            raise SoloReviewError(f"Shared formula at {reference} has no matching master")
        base_reference, base_formula, master_range = master
        base_column = re.match(r"[A-Z]+", base_reference.upper())
        target_column = re.match(r"[A-Z]+", reference.upper())
        if base_column is None or target_column is None or base_column.group() != target_column.group():
            raise SoloReviewError(f"Unsupported shared-formula column translation at {reference}")
        if follower_range is not None or master_range is None:
            raise SoloReviewError(f"Invalid shared-formula range metadata at {reference}")
        formula = _translate_shared_formula_rows(base_formula, _cell_row(base_reference), _cell_row(reference))
        row_number = _cell_row(reference)
        value, _, cell_type = physical_rows[row_number][reference]
        physical_rows[row_number][reference] = (value, formula, cell_type)

    def decoded_row(row_num: int) -> dict[int, tuple[Any, str | None, str | None]]:
        result = {}
        for ref, payload in physical_rows.get(row_num, {}).items():
            result[_column_number(ref)] = payload
        return result

    header_row = decoded_row(5)
    header_by_col = {column: (payload[0] or "") for column, payload in header_row.items()}
    actual_headers = tuple(header_by_col.get(index, "") for index in range(2, 8))
    if actual_headers != REVIEW_HEADERS:
        raise SoloReviewError(f"Unexpected Review headers: {actual_headers!r}")

    records: list[dict[str, Any]] = []
    formulas: dict[str, str | None] = {}
    for row_num in sorted(number for number in physical_rows if number >= 6):
        row = decoded_row(row_num)
        record = {name: row.get(index, (None, None, None))[0] for index, name in enumerate(REVIEW_HEADERS, start=2)}
        formulas[str(record.get("case_id") or f"<blank-row-{row_num}>")] = {
            "review_completed": row.get(6, (None, None, None))[1],
            "reviewed_at_local": row.get(7, (None, None, None))[1],
        }
        if any(value not in (None, "") for value in record.values()):
            record["_row_number"] = row_num
            records.append(record)
    return records, {"formulas": formulas, "headers": actual_headers}


def _normalize_formula(formula: str | None) -> str:
    return re.sub(r"\s+", "", formula or "").lstrip("=").upper()


def inspect_human_submission(
    records: list[dict[str, Any]],
    metadata: dict[str, Any],
    expected: list[dict[str, str]],
) -> dict[str, Any]:
    expected_by_id = {row["case_id"]: row for row in expected}
    actual_ids = [str(row.get("case_id") or "").strip() for row in records]
    counts = Counter(actual_ids)
    duplicates = sorted(pair_id for pair_id, count in counts.items() if pair_id and count > 1)
    unknown = sorted(pair_id for pair_id in counts if pair_id and pair_id not in expected_by_id)
    blank_identity_rows = [row.get("_row_number") for row, pair_id in zip(records, actual_ids) if not pair_id]
    missing_ids = sorted(set(expected_by_id) - set(actual_ids))
    immutable_mismatches = []
    invalid_labels = []
    missing_labels = []
    timestamps = []
    timestamp_missing_ids = []
    formula_issues = []
    completion_status_issues = []

    for row, pair_id in zip(records, actual_ids):
        if not pair_id or pair_id not in expected_by_id:
            continue
        source = expected_by_id[pair_id]
        for field in ("skill_claim", "candidate_evidence"):
            if row.get(field) != source[field]:
                immutable_mismatches.append({"pair_id": pair_id, "field": field})
        label = row.get("human_label")
        expected_status = "Pending" if label in (None, "") else "Complete"
        if row.get("review_completed") != expected_status:
            completion_status_issues.append({"pair_id": pair_id, "expected": expected_status, "actual": row.get("review_completed")})
        if label in (None, ""):
            missing_labels.append(pair_id)
        elif label not in LABELS:
            invalid_labels.append({"pair_id": pair_id, "value": label})
        stamp = row.get("reviewed_at_local")
        if label not in (None, "") and stamp not in (None, "", 0, "0"):
            timestamps.append(stamp)
        elif label not in (None, ""):
            timestamp_missing_ids.append(pair_id)

        line = int(row.get("_row_number", 0))
        saved = metadata.get("formulas", {}).get(pair_id, {})
        expected_completion = f'IF(E{line}="","Pending","Complete")'
        expected_timestamp = f'IF(E{line}="","",IF(G{line}="",NOW(),G{line}))'
        if _normalize_formula(saved.get("review_completed")) != _normalize_formula(expected_completion):
            formula_issues.append({"pair_id": pair_id, "field": "review_completed"})
        if _normalize_formula(saved.get("reviewed_at_local")) != _normalize_formula(expected_timestamp):
            formula_issues.append({"pair_id": pair_id, "field": "reviewed_at_local"})

    valid_count = sum(row.get("human_label") in LABELS and row.get("case_id") in expected_by_id for row in records)
    structurally_valid = not any((
        duplicates,
        unknown,
        blank_identity_rows,
        missing_ids,
        immutable_mismatches,
        invalid_labels,
        formula_issues,
        completion_status_issues,
        timestamp_missing_ids,
    ))
    complete = structurally_valid and not missing_labels and valid_count == len(expected)
    return {
        "assigned": len(expected),
        "rows_present": len(records),
        "valid_labels": valid_count,
        "missing_labels": len(missing_labels),
        "completion_percent": round(valid_count / len(expected) * 100, 2) if expected else None,
        "complete": complete,
        "duplicates": duplicates,
        "unknown_ids": unknown,
        "missing_ids": missing_ids,
        "blank_identity_rows": blank_identity_rows,
        "invalid_labels": invalid_labels,
        "missing_label_ids": missing_labels,
        "immutable_mismatches": immutable_mismatches,
        "formula_issues": formula_issues,
        "completion_status_issues": completion_status_issues,
        "timestamp_count_for_labeled_rows": len(timestamps),
        "timestamp_missing_ids": timestamp_missing_ids,
        "timestamp_values": timestamps,
    }


def load_machine_assessments(repository: Path, expected_ids: list[str]) -> dict[str, dict[str, str]]:
    """Load and validate one saved assessment per expected pair for each agent."""
    repository = Path(repository)
    plan = json.loads((repository / "data/annotation/phase3g/batches-v1/plan.json").read_text(encoding="utf-8"))
    expected_set = set(expected_ids)
    output: dict[str, dict[str, str]] = {}
    for reviewer in ("reviewer_a", "reviewer_b"):
        observations: dict[str, str] = {}
        for batch in plan["batches"]:
            path = repository / "data/annotation/phase3g/assisted-assessments-v1/v2/batches" / batch["batch_id"] / reviewer / "assessment.csv"
            with path.open("r", encoding="utf-8-sig", newline="") as stream:
                rows = list(csv.DictReader(stream))
            for row in rows:
                pair_id = row.get("pair_id", "")
                if not pair_id or pair_id in observations:
                    raise SoloReviewError(f"Missing or duplicate machine assessment ID in {path}")
                if row.get("reviewer_id") != reviewer:
                    raise SoloReviewError(f"Unexpected reviewer identity in {path} for {pair_id}")
                observations[pair_id] = row.get("evidence_category", "")
        if set(observations) != expected_set:
            missing = sorted(expected_set - set(observations))
            extra = sorted(set(observations) - expected_set)
            raise SoloReviewError(f"{reviewer} machine coverage mismatch; missing={len(missing)} extra={len(extra)}")
        invalid = sorted(pair_id for pair_id, label in observations.items() if label not in LABELS)
        if invalid:
            raise SoloReviewError(f"Invalid {reviewer} machine categories for {len(invalid)} cases")
        output[reviewer] = observations
    return output


def _comparison(human: dict[str, str], machine: dict[str, str], pair_ids: list[str]) -> dict[str, Any]:
    matrix = {label: {other: 0 for other in LABELS} for label in LABELS}
    machine_counts = Counter()
    human_counts = Counter()
    disagreements = []
    matches = 0
    for pair_id in pair_ids:
        left, right = human[pair_id], machine[pair_id]
        matrix[left][right] += 1
        human_counts[left] += 1
        machine_counts[right] += 1
        if left == right:
            matches += 1
        else:
            disagreements.append({"case_id": pair_id, "human_label": left, "machine_label": right})
    denominator = len(pair_ids)
    return {
        "denominator": denominator,
        "matches": matches,
        "disagreements": len(disagreements),
        "agreement_rate": matches / denominator if denominator else None,
        "disagreement_rate": len(disagreements) / denominator if denominator else None,
        "human_label_distribution": {label: human_counts[label] for label in LABELS},
        "machine_label_distribution": {label: machine_counts[label] for label in LABELS},
        "confusion_matrix_human_rows_machine_columns": matrix,
        "disagreement_cases": disagreements,
    }


def build_comparison_report(
    expected: list[dict[str, str]],
    records: list[dict[str, Any]],
    machine: dict[str, dict[str, str]],
    status: dict[str, Any],
) -> dict[str, Any]:
    if not status["complete"]:
        raise SoloReviewError("Comparison is locked until all 380 labels are valid")
    human = {row["case_id"]: row["human_label"] for row in records}
    pair_ids = [row["case_id"] for row in expected]
    comparisons = {
        reviewer: _comparison(human, machine[reviewer], pair_ids)
        for reviewer in ("reviewer_a", "reviewer_b")
    }
    any_disagreement = {
        pair_id for pair_id in pair_ids
        if any(human[pair_id] != machine[reviewer][pair_id] for reviewer in machine)
    }
    label_counts = Counter(human.values())
    timestamp_values = timestamp_values_as_iso(records)
    return {
        "report_version": "phase3g-solo-review.v1",
        "scope": "Single-human, label-only review of the 380 Phase III-G cases.",
        "rubric_version": "phase2.1",
        "human_review": {
            "assigned": status["assigned"],
            "valid_labels": status["valid_labels"],
            "completion_percent": status["completion_percent"],
            "label_distribution": {label: label_counts[label] for label in LABELS},
            "timestamp_count": len(timestamp_values),
            "timestamp_missing_count": len(status["timestamp_missing_ids"]),
            "timestamp_first": min(timestamp_values) if timestamp_values else None,
            "timestamp_last": max(timestamp_values) if timestamp_values else None,
        },
        "human_vs_machine": comparisons,
        "any_machine_disagreement": {
            "cases": len(any_disagreement),
            "denominator": len(pair_ids),
            "rate": len(any_disagreement) / len(pair_ids) if pair_ids else None,
            "case_ids": [pair_id for pair_id in pair_ids if pair_id in any_disagreement],
        },
        "interpretation_limits": [
            "This is a single-human, label-only annotation exercise, not independent inter-rater reliability.",
            "Human-versus-machine agreement describes correspondence only; it does not establish correctness or human ground truth.",
            "No multi-reviewer human adjudication occurred in this workflow.",
            "Labels describe textual evidence under the phase2.1 rubric, not independently verified skill proficiency.",
        ],
    }


def _iso_timestamp(value: Any) -> str | None:
    if value in (None, "", 0, "0"):
        return None
    try:
        serial = float(value)
    except (TypeError, ValueError):
        return str(value)
    return (datetime(1899, 12, 30) + timedelta(days=serial)).isoformat(timespec="seconds")


def _render_markdown(report: dict[str, Any], generated_at: str, sources: dict[str, str]) -> str:
    human = report["human_review"]
    lines = [
        "# Phase III-G Solo Human Review — Completion and Agreement",
        "",
        f"Generated: {generated_at}",
        "",
        "## Completion",
        "",
        f"- Human labels: {human['valid_labels']}/{human['assigned']} ({human['completion_percent']:.2f}%).",
        f"- Timestamp values captured: {human['timestamp_count']}/{human['assigned']}.",
        "- Human label distribution:",
    ]
    lines.extend(f"  - `{label}`: {count}" for label, count in human["label_distribution"].items())
    lines.extend(["", "## Human versus saved machine assessments", ""])
    for reviewer, result in report["human_vs_machine"].items():
        lines.extend([
            f"### {reviewer.replace('_', ' ').title()}",
            "",
            f"- Agreement: {result['matches']}/{result['denominator']} ({result['agreement_rate']:.2%}).",
            f"- Disagreements: {result['disagreements']}/{result['denominator']} ({result['disagreement_rate']:.2%}).",
            "- Confusion matrix (rows = human label; columns = machine label):",
            "",
            "| Human \\ Machine | " + " | ".join(LABELS) + " |",
            "|---|" + "---:|" * len(LABELS),
        ])
        for human_label in LABELS:
            lines.append("| " + human_label + " | " + " | ".join(str(result["confusion_matrix_human_rows_machine_columns"][human_label][label]) for label in LABELS) + " |")
        lines.extend(["", "- Label distributions:"])
        for label in LABELS:
            lines.append(f"  - `{label}` — human {result['human_label_distribution'][label]}; machine {result['machine_label_distribution'][label]}")
        lines.extend(["", "- Disagreement cases:"])
        if result["disagreement_cases"]:
            lines.extend(f"  - `{item['case_id']}`: human `{item['human_label']}`, machine `{item['machine_label']}`" for item in result["disagreement_cases"])
        else:
            lines.append("  - None.")
        lines.append("")
    lines.extend([
        "## Scope and interpretation",
        "",
        *[f"- {item}" for item in report["interpretation_limits"]],
        "",
        "## Input provenance",
        "",
        *[f"- `{path}` — SHA-256 `{digest}`" for path, digest in sorted(sources.items())],
        "",
    ])
    return "\n".join(lines)


def sha256_file(path: Path) -> str:
    import hashlib

    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def finalize_if_complete(repository: Path, workbook_path: Path, output_dir: Path) -> dict[str, Any]:
    """Compare and write reports only when the saved workbook has all 380 valid labels."""
    repository, workbook_path, output_dir = map(Path, (repository, workbook_path, output_dir))
    expected = load_expected_cases(repository)
    records, metadata = read_review_workbook(workbook_path)
    status = inspect_human_submission(records, metadata, expected)
    if not status["complete"]:
        return {"complete": False, "status": status, "reports": []}

    # This is intentionally the first point at which any machine output is read.
    machine = load_machine_assessments(repository, [row["case_id"] for row in expected])
    report = build_comparison_report(expected, records, machine, status)
    source_paths = {
        "workbook": workbook_path,
        "phase3g_plan": repository / "data/annotation/phase3g/batches-v1/plan.json",
    }
    for reviewer in ("reviewer_a", "reviewer_b"):
        for batch in json.loads(source_paths["phase3g_plan"].read_text(encoding="utf-8"))["batches"]:
            path = repository / "data/annotation/phase3g/assisted-assessments-v1/v2/batches" / batch["batch_id"] / reviewer / "assessment.csv"
            source_paths[f"{reviewer}:{batch['batch_id']}"] = path
    hashes = {str(path.relative_to(repository) if path.is_relative_to(repository) else path): sha256_file(path) for path in source_paths.values()}
    generated_at = datetime.now().astimezone().isoformat(timespec="seconds")
    report["generated_at_local"] = generated_at
    report["input_sha256"] = hashes

    output_dir.mkdir(parents=True, exist_ok=True)
    stem = "phase3g_solo_review_comparison_" + datetime.now().astimezone().strftime("%Y%m%dT%H%M%S")
    json_path = output_dir / f"{stem}.json"
    markdown_path = output_dir / f"{stem}.md"
    # Exclusive creation prevents any historical report from being overwritten.
    with json_path.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    markdown = _render_markdown(report, generated_at, hashes)
    with markdown_path.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(markdown)
    return {"complete": True, "status": status, "reports": [str(markdown_path), str(json_path)], "summary": report}


def watch_until_complete(repository: Path, workbook_path: Path, output_dir: Path, interval_seconds: int = 15) -> dict[str, Any]:
    if interval_seconds < 1:
        raise SoloReviewError("Polling interval must be at least one second")
    repository, workbook_path = Path(repository), Path(workbook_path)
    expected = load_expected_cases(repository)
    while True:
        try:
            records, metadata = read_review_workbook(workbook_path)
            status = inspect_human_submission(records, metadata, expected)
        except (OSError, SoloReviewError, zipfile.BadZipFile) as exc:
            # Excel may be saving the workbook. Report and retry; never use partial values.
            print(f"Workbook not ready; no comparison made: {exc}", flush=True)
            time.sleep(interval_seconds)
            continue
        if status["complete"]:
            return finalize_if_complete(repository, workbook_path, output_dir)
        blockers = (
            len(status["duplicates"])
            + len(status["unknown_ids"])
            + len(status["blank_identity_rows"])
            + len(status["missing_ids"])
            + len(status["invalid_labels"])
            + len(status["immutable_mismatches"])
            + len(status["formula_issues"])
            + len(status["completion_status_issues"])
            + len(status["timestamp_missing_ids"])
        )
        print(f"Review status: {status['valid_labels']}/{status['assigned']} valid labels; pending={status['missing_labels']}; blockers={blockers}", flush=True)
        time.sleep(interval_seconds)


def timestamp_values_as_iso(records: Iterable[dict[str, Any]]) -> list[str]:
    return [value for record in records if (value := _iso_timestamp(record.get("reviewed_at_local"))) is not None]

