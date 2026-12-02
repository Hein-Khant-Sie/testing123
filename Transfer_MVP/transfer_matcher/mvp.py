"""Deterministic matching for the terminal MVP and its versioned JSON interface."""
from collections import Counter
from dataclasses import asdict
from decimal import Decimal
from fractions import Fraction
from functools import partial

from .config import ROOT, read_json
from .loaders import load_dataset
from .models import Check, ConfigError, Context, DataIssue, InputError, SchoolLocation, Score
from .mvp_geo import ZipResolver
from .mvp_profile import NYC, RULES_VERSION, SCHEMA_VERSION, get_catalog, validate_profile
from .registry import Registry
from .rules import accepts_transfer, cycle, minimum, prerequisites

GROUPS = ("recommended", "planning", "pending", "excluded")
ACADEMIC = {"gpa", "credits", "prerequisites"}
MINIMUM_COVERAGE = Fraction(4, 5)
TOPICS = ("why", "checks", "scores", "tuition", "distance", "missing", "credits", "materials", "planning")
FIELDS = {"major": "major_name", "region": "city", "delivery": "delivery_mode"}
TUITION_FIELDS = {"in_state": "tuition_in_state_year", "out_of_state": "tuition_out_state_year"}


class MVPConfigError(ConfigError):
    pass


def load_mvp_dataset(path):
    try:
        schema = read_json(ROOT / "config" / "data_schema.json")
        if not isinstance(schema["fields"], dict) or not isinstance(schema["tables"], dict):
            raise TypeError("Expected field and table declarations")
    except (KeyError, TypeError, ValueError, OSError) as error:
        raise MVPConfigError("Invalid matching configuration") from error
    dataset = load_dataset(path, {"data_schema": schema}, required_columns={"Schools": {"school_id"},
                                                           "Programs": {"program_id", "school_id"}})
    seen_schools = set()
    for program in dataset.programs:
        if program.school_id in seen_schools:
            continue
        seen_schools.add(program.school_id)
        cover = program.extra["Coverage"]
        if cover.get("zip_code") is not None and cover["zip_code"] != program.known("zip_code"):
            dataset.issues.append(DataIssue("coverage_zip_mismatch", program.school_id, "zip_code",
                                            "Schools is the primary ZIP source"))
    return dataset


def _fact_sources(program, *fields):
    return tuple(dict.fromkeys(source for field in fields for source in program.fact(field).sources))


def _tuition(program, profile):
    year = program.known("applicable_year")
    field = TUITION_FIELDS.get(profile["residency"])
    value = None
    if year is None or year != profile["application_year"]:
        reason = "year_not_verified"
    elif field is None:
        reason = "residency_unknown"
    elif program.known(field) is None:
        reason = "tuition_" + program.fact(field).state
    else:
        value = program.known(field)
        reason = "tuition_available"
    return {"status": "known" if value is not None else "unknown", "amount_usd": value,
            "residency": profile["residency"], "year": year, "reason_code": reason,
            "sources": [asdict(s) for s in _fact_sources(program, "applicable_year", *([field] if field else []))]}


def _match_index(field, value, options):
    if value is None:
        return None
    for index, option in enumerate(options):
        if field == "region":
            matched = value in NYC if option == "nyc" else option == "city:" + value
        else:
            matched = option == value
        if matched:
            return index
    return -1


def _qualifications(program, profile, evidence, tuition):
    context = Context(program, {"application_year": profile["application_year"],
                               "gpa": profile["gpa"],
                               "confirmed_transfer_credits": evidence.get("confirmed_entry_credits"),
                               "completed_courses": evidence.get("confirmed_completed_prerequisites"),
                               "course_mapping_confirmed": evidence.get("confirmed_completed_prerequisites") is not None},
                      None)
    checks = [cycle(context, {"id": "cycle", "data_field": "applicable_year"})]
    if profile["application_year"] is None:
        checks[0].status = "unknown"
    scoped = (
        (accepts_transfer, {"id": "transfer", "data_fields": ["transfer_acceptance", "school_transfer_acceptance"]}),
        (minimum, {"id": "gpa", "data_field": "min_gpa", "profile_field": "gpa"}),
        (minimum, {"id": "credits", "data_field": "min_transfer_credits", "profile_field": "confirmed_transfer_credits"}),
        (prerequisites, {"id": "prerequisites", "data_field": "prerequisites"}),
    )
    for handler, spec in scoped:
        fields = spec.get("data_fields") or [spec["data_field"]]
        if checks[0].status == "pass":
            check = handler(context, spec)
            if check.rule_id == "prerequisites" and check.message == "no_prerequisites":
                check.status = "not_applicable"
            if check.rule_id == "prerequisites":
                check.params["required_courses"] = program.known("prerequisites")
            if check.rule_id == "transfer":
                check.params["program_accepts_transfer"] = program.known("transfer_acceptance")
                check.params["school_accepts_transfer"] = program.known("school_transfer_acceptance")
            if check.status == "unknown":
                unavailable = {field: program.fact(field).state for field in fields
                               if program.fact(field).state != "known"}
                check.params["unavailable_fields"] = unavailable
        else:
            check = Check(spec["id"], "unknown", "year_not_verified",
                          {"year": program.known("applicable_year")}, _fact_sources(program, "applicable_year", *fields))
        checks.append(check)
    for key, field in FIELDS.items():
        preference = profile[key]
        actual = program.known(field)
        index = _match_index(key, actual, preference["values"])
        if not preference["required"]:
            checks.append(Check(key, "not_applicable", "not_required"))
            continue
        status = "unknown" if index is None else "fail" if index < 0 else "pass"
        checks.append(Check(key, status, "required_option",
                            {"actual": actual, "allowed": preference["values"], "data_state": program.fact(field).state},
                            _fact_sources(program, field)))
    cap = profile["budget"]["hard_cap_usd"]
    amount = tuition["amount_usd"]
    if cap is None:
        checks.append(Check("budget", "not_applicable", "not_required"))
    else:
        status = "unknown" if amount is None else "pass" if Decimal(str(amount)) <= Decimal(str(cap)) else "fail"
        field = TUITION_FIELDS.get(profile["residency"])
        sources = _fact_sources(program, "applicable_year", *([field] if field else []))
        checks.append(Check("budget", status, "tuition_cap",
                            {"actual": amount, "required": cap, "tuition_reason": tuition["reason_code"]},
                            sources))
    return checks


def _group_after_checks(checks):
    failures = [check for check in checks if check.status == "fail"]
    if not failures:
        return None
    if any(check.rule_id not in ACADEMIC and check.status in {"fail", "unknown"} for check in checks):
        return "excluded"
    return "planning"


def _academic_gaps(checks):
    gaps = []
    for check in checks:
        if check.rule_id not in ACADEMIC or check.status != "fail":
            continue
        gap = {"rule_id": check.rule_id, "sources": [asdict(source) for source in check.sources]}
        if check.rule_id == "prerequisites":
            gap["missing_course_codes"] = check.params["missing"]
        else:
            actual, required = check.params["actual"], check.params["required"]
            gap.update(current=actual, required=required,
                       gap=float(Decimal(str(required)) - Decimal(str(actual))))
        gaps.append(gap)
    return gaps


def _option_score(program, profile, tuition, distance, *, key):
    options = profile[key]["values"]
    field = FIELDS[key]
    value = program.known(field)
    index = _match_index(key, value, options)
    score = None if index is None else 100 if index == 0 else 60 if index > 0 else 0
    return Score(key, score, "ordered_preference",
                 {"actual": value, "preferred": options, "data_state": program.fact(field).state},
                 _fact_sources(program, field))


def _tuition_score(program, profile, tuition, distance):
    budget = profile["budget"]
    ideal, limit = budget["ideal_usd"], budget["soft_limit_usd"]
    if ideal is None:
        ideal = limit if limit is not None else budget["hard_cap_usd"]
    if limit is None:
        limit = ideal
    amount = tuition["amount_usd"]
    value = None
    if amount is not None:
        actual, start, end = map(lambda v: Decimal(str(v)), (amount, ideal, limit))
        if actual <= start:
            value = 100
        elif actual >= end:
            value = 0
        else:
            value = float(100 * (end - actual) / (end - start))
    field = TUITION_FIELDS.get(profile["residency"])
    return Score("tuition", value, tuition["reason_code"],
                 {"actual": amount, "ideal": ideal, "limit": limit},
                 _fact_sources(program, "applicable_year", *([field] if field else [])))


def _distance_score(program, profile, tuition, distance):
    miles, radius = distance["miles"], profile["distance"]["range_miles"]
    value = None if miles is None else 100 * max(0, 1 - miles / radius)
    return Score("distance", value, distance["reason_code"],
                 {"miles": miles, "range_miles": radius, "source_version": distance["source_version"]},
                 _fact_sources(program, "zip_code"))


def scoring_registry():
    registry = Registry()
    for key in FIELDS:
        registry.register_criterion(key, partial(_option_score, key=key))
    registry.register_criterion("tuition", _tuition_score)
    registry.register_criterion("distance", _distance_score)
    return registry


def _active_weights(profile):
    weights = profile["weights"]
    active = {key: Fraction(weights[key]) for key in ("major", "delivery")
              if profile[key]["state"] == "selected" and weights[key] > 0}
    if weights["tuition"] > 0 and any(v is not None for v in profile["budget"].values()):
        active["tuition"] = Fraction(weights["tuition"])
    geography = []
    if profile["region"]["state"] == "selected":
        geography.append("region")
    if profile["distance"]["enabled"]:
        geography.append("distance")
    for key in geography:
        if weights["geography"] > 0:
            active[key] = Fraction(weights["geography"], len(geography))
    return active


def _aggregate(scores, weights):
    total = sum(weights.values(), Fraction(0))
    if total == 0:
        return None, None
    known = {score.criterion_id: score.value for score in scores if score.value is not None}
    observed = sum((weights[key] for key in known), Fraction(0))
    if not observed:
        return None, Fraction(0)
    weighted = sum(weights[key] * Fraction(str(value)) for key, value in known.items())
    return weighted / observed, observed / total


def _record(check):
    result = asdict(check)
    result["reason_code"] = result.pop("message")
    return result


def _candidate(program, profile, evidence, distance, weights, registry):
    tuition = _tuition(program, profile)
    checks = _qualifications(program, profile, evidence, tuition)
    group = _group_after_checks(checks)
    scores = []
    fit = coverage = None
    if group != "excluded":
        scores = [registry.criteria[key](program, profile, tuition, distance) for key in weights]
        fit, coverage = _aggregate(scores, weights)
    if group is None:
        pending = any(check.status == "unknown" for check in checks)
        group = "pending" if pending or fit is None or coverage < MINIMUM_COVERAGE else "recommended"
    reasons = [{"reason_code": field, "value": program.known(field),
                "data_state": program.fact(field).state, "year": program.known("applicable_year"),
                "sources": [asdict(s) for s in _fact_sources(program, field)]}
               for field in ("deadline", "application_requirements")]
    reasons[0]["deadline_kind"] = program.known("deadline_kind")
    if not weights:
        reasons.append({"reason_code": "no_active_preferences"})
    elif group != "excluded" and coverage < MINIMUM_COVERAGE:
        reasons.append({"reason_code": "low_coverage"})
    return {"program_id": program.program_id, "school_id": program.school_id,
            "school_name": program.school_name, "major_name": program.major_name,
            "group": group, "fit_score": float(fit) if fit is not None else None,
            "coverage": float(coverage) if coverage is not None else None,
            "checks": [_record(check) for check in checks], "scores": [_record(score) for score in scores],
            "tuition": tuition, "distance": distance, "reasons": reasons,
            "academic_gaps": _academic_gaps(checks)}, fit, coverage


def _sort(item):
    candidate, fit, coverage = item
    group = candidate["group"]
    scores = (coverage, fit) if group == "pending" else (fit, coverage)
    descending = tuple(-v if v is not None else 1 for v in scores)
    return GROUPS.index(group), *descending, candidate["program_id"]


def validate_request(request, dataset):
    if not isinstance(request, dict) or request.get("schema_version") != SCHEMA_VERSION:
        raise InputError("unsupported_schema_version", "schema_version")
    if set(request) != {"schema_version", "profile"}:
        raise InputError("invalid_match_request", "profile")
    return validate_profile(request["profile"], dataset)


def match(request, dataset, resolver=None):
    profile = validate_request(request, dataset)
    resolver = resolver if resolver is not None else ZipResolver.load()
    weights = _active_weights(profile)
    total = sum(weights.values())
    registry = scoring_registry()
    evidence = {item["program_id"]: item for item in profile["academic_evidence"]}
    results, distances = [], {}
    for program in dataset.programs:
        if program.school_id not in distances:
            distance = resolver.distance(profile["origin_zip"], program.known("zip_code"))
            distance["sources"] = [asdict(source) for source in _fact_sources(program, "zip_code")]
            distances[program.school_id] = distance
        results.append(_candidate(program, profile, evidence.get(program.program_id, {}),
                                  distances[program.school_id], weights, registry))
    candidates = [item[0] for item in sorted(results, key=_sort)]
    group_counts = Counter(record["group"] for record in candidates)
    counts = {group: group_counts[group] for group in GROUPS}
    if not candidates:
        status = "no_candidates"
    elif counts["recommended"]:
        status = "ok"
    elif counts["planning"]:
        status = "planning_available"
    elif counts["pending"]:
        status = "no_recommended"
    else:
        status = "all_excluded"
    warnings = [{"code": issue.code, "record_id": issue.record_id, "field": issue.field}
                for issue in dataset.issues]
    if resolver.points is None:
        warnings.insert(0, {"code": "GEO_DATA_UNAVAILABLE"})
    failures = Counter(check["rule_id"] for record in candidates if record["group"] == "excluded"
                       for check in record["checks"] if check["status"] == "fail")
    return {"schema_version": SCHEMA_VERSION, "rules_version": RULES_VERSION,
            "data_version": dataset.source_sha256, "geo_version": resolver.version,
            "synthetic": dataset.synthetic, "status": status, "counts": counts,
            "normalized_weights": {key: float(weight / total) for key, weight in weights.items()},
            "candidates": candidates, "warnings": warnings,
            "exclusion_summary": dict(sorted(failures.items(), key=lambda item: (-item[1], item[0])))}


def zip_coverage(dataset, resolver):
    schools = dataset.school_locations or {
        p.school_id: SchoolLocation(p.school_name, p.fact("zip_code")) for p in dataset.programs
    }
    program_counts = Counter(p.school_id for p in dataset.programs)
    rows = []
    unmapped_zips = {}
    for school_id, school in sorted(schools.items()):
        zipcode = school.zip_code.value if school.zip_code.state == "known" else None
        point = resolver.lookup(zipcode)
        if school.zip_code.state == "invalid":
            status = "school_zip_invalid"
        elif zipcode is None:
            status = "school_zip_missing"
        elif resolver.points is None:
            status = "geo_data_unavailable"
        elif point is None:
            status = "unmapped"
            unmapped_zips.setdefault(zipcode, []).append(school_id)
        else:
            status = "mapped"
        rows.append({"school_id": school_id, "school_name": school.name, "zip_code": zipcode,
                     "program_count": program_counts[school_id], "status": status,
                     "point": point, "point_source": resolver.point_source(zipcode)})
    statuses = ("mapped", "unmapped", "school_zip_missing", "school_zip_invalid", "geo_data_unavailable")
    status_counts = Counter(row["status"] for row in rows)
    source_counts = Counter(row["point_source"]["kind"] for row in rows if row["point_source"])
    return {"data_version": dataset.source_sha256, "geo_version": resolver.version,
            "school_count": len(rows), "mapped_count": status_counts["mapped"],
            "coverage_rate": status_counts["mapped"] / len(rows) if rows else None,
            "census_mapped_count": source_counts["census_zcta"],
            "institutional_mapped_count": source_counts["institutional"],
            "schools_without_program_count": sum(row["program_count"] == 0 for row in rows),
            "status_counts": {status: status_counts[status] for status in statuses},
            "review": {
                "unmapped_zip_codes": [{"zip_code": code, "school_ids": ids}
                                       for code, ids in sorted(unmapped_zips.items())],
                "missing_zip_school_ids": [row["school_id"] for row in rows
                                           if row["status"] == "school_zip_missing"],
                "invalid_zip_school_ids": [row["school_id"] for row in rows
                                           if row["status"] == "school_zip_invalid"],
            },
            "schools": rows}
