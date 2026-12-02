"""Normalize course codes used in the workbook and questionnaire."""
import re


def normalize_course(code):
    code = re.sub(r"\s+", "", code.strip().upper())
    match = re.fullmatch(r"([A-Z]{2,8})([0-9]{2,5}[A-Z]?)", code)
    return "%s %s" % match.groups() if match else code
