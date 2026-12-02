"""Workbook adapter: preserve missing cells, program scope and cell provenance."""
from datetime import date
import hashlib
import json
import math
from pathlib import Path
import re
from .models import ConfigError, DataIssue, Dataset, Fact, Program, SchoolLocation, Source
from .schema import normalize_course
from .xlsx_reader import read_xlsx

SYNTHETIC = "SYNTHETIC_TEST_DATA"


def coerce(raw, spec):
    if raw is None or isinstance(raw, str) and raw.strip().lower() in ("", "unknown", "n/a", "null"):
        return None, "missing"
    kind = spec.get("type", "text")
    try:
        if kind == "boolean":
            if raw is True or str(raw).lower() in ("yes", "true", "1"):
                return True, "known"
            if raw is False or str(raw).lower() in ("no", "false", "0"):
                return False, "known"
            raise ValueError()
        if kind in ("number", "integer"):
            if isinstance(raw, bool):
                raise ValueError()
            value = float(raw)
            if not math.isfinite(value) or value < spec.get("min", -math.inf) or value > spec.get("max", math.inf):
                raise ValueError()
            if kind == "integer" and not value.is_integer():
                raise ValueError()
            return (int(value) if kind == "integer" else value), "known"
        if kind == "date":
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(raw)):
                raise ValueError()
            return date.fromisoformat(str(raw)).isoformat(), "known"
        if kind == "zip":
            if not isinstance(raw, str) or not re.fullmatch(r"[0-9]{5}", raw.strip()):
                raise ValueError()
            return raw.strip(), "known"
        if kind == "courses":
            if str(raw).strip().lower() in ("none", "no prerequisites", "not required"):
                return [], "known"
            values = [normalize_course(v) for v in str(raw).split(";") if v.strip()]
            if not values or any(not re.fullmatch(r"[A-Z]{2,8} [0-9]{2,5}[A-Z]?", v) for v in values):
                raise ValueError()
            return sorted(set(values)), "known"
        if kind == "enum":
            value = spec.get("mapping", {}).get(str(raw).lower())
            if value is None:
                raise ValueError()
            return value, "known"
        return str(raw).strip(), "known"
    except (ValueError, TypeError, OverflowError):
        return None, "invalid"


def _index(rows, key, sheet):
    result = {}
    for number, row in enumerate(rows, 2):
        value = row.get(key)
        if not isinstance(value, str) or not value.strip():
            raise ConfigError("%s row %s: missing %s" % (sheet, number, key))
        if value in result:
            raise ConfigError("%s: duplicate %s=%s" % (sheet, key, value))
        result[value] = (number, row)
    return result


def dataset_from_tables(tables, config, source_path="<memory>", source_sha256=""):
    table_config = config["data_schema"]["tables"]
    for name, options in table_config.items():
        if options.get("required") and name not in tables:
            raise ConfigError("Missing worksheet: " + name)
    indices = {name: _index(tables.get(name, []), options["key"], name) for name, options in table_config.items()}
    synthetic = any(row.get("synthetic_flag") == SYNTHETIC for _, row in indices["Programs"].values())
    issues, programs = [], []
    declarations = config["data_schema"]["fields"]
    school_locations = {}
    zip_spec = declarations.get("zip_code")
    if zip_spec and zip_spec.get("sheet") == "Schools":
        column = zip_spec.get("column", "zip_code")
        for sid, (number, row) in indices["Schools"].items():
            raw = row.get(column)
            value, state = coerce(raw, zip_spec)
            zipcode = Fact(value, state, (Source("Schools", number, column),), raw)
            school_locations[sid] = SchoolLocation(row.get("school_name") or None, zipcode)
    for pid, (number, row) in indices["Programs"].items():
        sid = row.get("school_id")
        if sid not in indices["Schools"]:
            raise ConfigError("Orphan program %s: school %s does not exist" % (pid, sid))
        school = indices["Schools"][sid][1]
        if not row.get("major_name") or not school.get("school_name"):
            raise ConfigError("Program %s: missing name" % pid)
        mirror_entry = indices["Admission_Rules"].get(pid)
        if mirror_entry and mirror_entry[1].get("school_id") != sid:
            raise ConfigError("Admission_Rules school_id mismatch: " + pid)
        facts = {}
        for name, spec in declarations.items():
            sheet, column = spec.get("sheet", "Programs"), spec.get("column", name)
            if sheet not in indices:
                raise ConfigError("Declare source table in data_schema.tables: " + sheet)
            entry = indices[sheet].get(pid if table_config[sheet]["key"] == "program_id" else sid)
            raw = entry[1].get(column) if entry else None
            value, state = coerce(raw, spec)
            sources = (Source(sheet, entry[0], column),) if entry else ()
            if synthetic and entry and column not in entry[1] and "synthetic_default" in spec:
                value, state = coerce(spec["synthetic_default"], spec)
                sources = (Source("config", 0, name + ".synthetic_default"),)
            mirror = spec.get("mirror")
            if mirror:
                other = indices[mirror["sheet"]].get(pid)
                if other:
                    other_value, other_state = coerce(other[1].get(mirror["column"]), spec)
                    sources += (Source(mirror["sheet"], other[0], mirror["column"]),)
                    if state == "known" and other_state == "known" and value != other_value:
                        state, value = "conflict", None
                    elif other_state == "invalid" and state == "known":
                        state, value = "conflict", None
                    # Missing program data stays missing: no implicit school/mirror backfill.
            if state in ("invalid", "conflict"):
                issues.append(DataIssue(state, pid, name, str(raw)))
            facts[name] = Fact(value, state, sources, raw)
        if synthetic and row.get("synthetic_flag") != SYNTHETIC:
            issues.append(DataIssue("mixed_synthetic_flags", pid, "synthetic_flag", "Missing or inconsistent synthetic marker"))
        extra = {name: dict(index.get(pid if table_config[name]["key"] == "program_id" else sid, (None, {}))[1]) for name, index in indices.items()}
        programs.append(Program(pid, sid, str(school["school_name"]), str(row["major_name"]), facts, extra))
    # Declared completeness counts do not participate in scoring.
    return Dataset(programs, issues, synthetic, str(source_path), source_sha256, school_locations)


def load_dataset(path, config, *, required_columns=None):
    path = Path(path)
    headers = {}
    if path.suffix.lower() == ".xlsx":
        tables = read_xlsx(path, headers_by_sheet=headers)
    elif path.suffix.lower() == ".json":
        content = json.loads(path.read_text(encoding="utf-8"))
        tables = content.get("tables", content) if isinstance(content, dict) else None
        if not isinstance(tables, dict) or any(not isinstance(rows, list) for rows in tables.values()):
            raise ConfigError("JSON dataset must contain worksheet-name → row-list tables")
        for name, rows in tables.items():
            if any(not isinstance(row, dict) for row in rows):
                raise ConfigError("Invalid row in " + name)
            headers[name] = set().union(*(row.keys() for row in rows))
    else:
        raise ConfigError("Supported datasets: .xlsx, .json")
    for name, columns in (required_columns or {}).items():
        if name not in tables:
            raise ConfigError("Missing worksheet: " + name)
        missing = set(columns) - headers.get(name, set())
        if missing and not (path.suffix.lower() == ".json" and not tables[name]):
            raise ConfigError("%s: missing columns %s" % (name, ", ".join(sorted(missing))))
    return dataset_from_tables(tables, config, path.resolve(), hashlib.sha256(path.read_bytes()).hexdigest())
