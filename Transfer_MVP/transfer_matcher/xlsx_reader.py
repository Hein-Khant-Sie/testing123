"""Read XLSX cell values with the Python standard library. Never execute formulas."""
from datetime import datetime, timedelta
import posixpath
import re
from pathlib import Path
from zipfile import ZipFile
from xml.etree import ElementTree as ET

NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
RID = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
DATE_FORMAT_IDS = set(range(14, 23)) | set(range(45, 48))


def _text(element):
    return "".join(n.text or "" for n in element.findall(".//m:t", NS))


def _column(reference):
    number = 0
    for char in re.match(r"[A-Z]+", reference).group():
        number = number * 26 + ord(char) - 64
    return number - 1


def read_xlsx(path, *, headers_by_sheet=None):
    """Return {sheet_name: [row dictionaries]}; first nonempty row is header.

    Cached formula values are read if present. Formula text is never evaluated.
    Blank values remain None, not zero. Only local ZIP/XML data is read.
    """
    with ZipFile(Path(path)) as archive:
        workbook = ET.fromstring(archive.read("xl/workbook.xml"))
        relationships = ET.fromstring(archive.read("xl/_rels/workbook.xml.rels"))
        targets = {}
        for rel in relationships:
            if rel.get("TargetMode") == "External":
                continue
            target = rel.get("Target", "")
            targets[rel.get("Id")] = (
                target.lstrip("/") if target.startswith("/")
                else posixpath.normpath(posixpath.join("xl", target))
            )
        shared = []
        if "xl/sharedStrings.xml" in archive.namelist():
            shared = [_text(n) for n in ET.fromstring(
                archive.read("xl/sharedStrings.xml")).findall("m:si", NS)]
        date_styles = set()
        if "xl/styles.xml" in archive.namelist():
            styles = ET.fromstring(archive.read("xl/styles.xml"))
            custom_dates = set()
            for fmt in styles.findall("m:numFmts/m:numFmt", NS):
                code = re.sub(r'"[^"]*"|\\.|\[[^\]]*\]', "", fmt.get("formatCode", ""))
                if re.search(r"[yd]", code, re.I):
                    custom_dates.add(int(fmt.get("numFmtId")))
            for index, xf in enumerate(styles.findall("m:cellXfs/m:xf", NS)):
                if int(xf.get("numFmtId", 0)) in DATE_FORMAT_IDS | custom_dates:
                    date_styles.add(index)
        properties = workbook.find("m:workbookPr", NS)
        epoch = datetime(1904, 1, 1) if properties is not None and properties.get(
            "date1904") in ("1", "true") else datetime(1899, 12, 30)
        result = {}
        for sheet in workbook.findall("m:sheets/m:sheet", NS):
            xml_path = targets.get(sheet.get(RID))
            if not xml_path:
                continue
            root = ET.fromstring(archive.read(xml_path))
            rows = []
            for row in root.findall("m:sheetData/m:row", NS):
                values = {}
                for cell in row.findall("m:c", NS):
                    value_node = cell.find("m:v", NS)
                    kind = cell.get("t")
                    value = None
                    if kind == "inlineStr":
                        value = _text(cell)
                    elif value_node is not None and value_node.text is not None:
                        raw = value_node.text
                        if kind == "s":
                            value = shared[int(raw)]
                        elif kind == "b":
                            value = raw == "1"
                        elif kind in ("str", "d", "e"):
                            value = raw
                        else:
                            value = float(raw)
                            if int(cell.get("s", 0)) in date_styles:
                                value = (epoch + timedelta(days=value)).isoformat()[:10]
                            elif value.is_integer():
                                value = int(value)
                    values[_column(cell.get("r"))] = value
                if any(v is not None for v in values.values()):
                    rows.append(values)
            if not rows:
                result[sheet.get("name")] = []
                continue
            headers = rows[0]
            if headers_by_sheet is not None:
                headers_by_sheet[sheet.get("name")] = set(headers.values())
            result[sheet.get("name")] = [
                {str(header): row.get(col) for col, header in headers.items()
                 if header is not None} for row in rows[1:]
            ]
        return result
