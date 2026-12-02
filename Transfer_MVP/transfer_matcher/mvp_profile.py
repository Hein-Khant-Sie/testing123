"""Versioned catalog and profile validation shared by the terminal and JSON APIs."""
from decimal import Decimal
import math
import re

from .models import InputError
from .mvp_geo import is_zip
from .schema import normalize_course

SCHEMA_VERSION = "transfer-mvp/1.0"
RULES_VERSION = "transfer-mvp/1.0"
DEFAULT_YEAR = 2027
DEFAULT_DISTANCE = 25
DEFAULT_WEIGHTS = {"major": 40, "tuition": 30, "geography": 20, "delivery": 10}
DELIVERY = {"in_person": "In-person", "hybrid": "Hybrid", "online": "Online"}
NYC = frozenset({"New York", "Queens", "Brooklyn", "Bronx"})
INTERESTS = {
    "technology": ("技术与工程", "Technology and engineering",
                   ("Computer Science", "Data Science", "Mechanical Engineering")),
    "business": ("商业与经济", "Business and economics", ("Business Administration", "Economics")),
    "health": ("健康", "Health", ("Nursing", "Public Health")),
    "social": ("社会与传播", "Society and communication", ("Psychology", "Communication")),
    "biology": ("生命科学", "Life sciences", ("Biology",)),
}
BUDGET_FIELDS = ("ideal_usd", "soft_limit_usd", "hard_cap_usd")


def get_catalog(dataset):
    majors = sorted({p.major_name for p in dataset.programs})
    cities = sorted({p.known("city") for p in dataset.programs if p.known("city") is not None})
    years = sorted({p.known("applicable_year") for p in dataset.programs
                    if p.known("applicable_year") is not None})
    regions = [{"id": "city:" + city, "label": city} for city in cities]
    if NYC.intersection(cities):
        regions.insert(0, {"id": "nyc", "label": "NYC"})
    return {"schema_version": SCHEMA_VERSION, "rules_version": RULES_VERSION,
            "data_version": dataset.source_sha256, "years": years, "default_year": DEFAULT_YEAR,
            "majors": [{"id": name, "label": name} for name in majors], "regions": regions,
            "delivery": [{"id": key, "label": name} for key, name in DELIVERY.items()],
            "interests": [{"id": key, "label": {"zh": zh, "en": en},
                           "majors": [name for name in names if name in majors]}
                          for key, (zh, en, names) in INTERESTS.items() if set(names).intersection(majors)],
            "default_weights": DEFAULT_WEIGHTS.copy(), "default_range_miles": DEFAULT_DISTANCE,
            "units": {"distance": "miles", "tuition": "USD/year", "gpa_scale": 4}}


def choice_state(state="unknown", values=None, required=False):
    return {"state": state, "values": [] if values is None else values, "required": required}


def defaults():
    return {"application_year": None, "gpa": None, "major_strategy": "exploring",
            "interest_ids": [], "major": choice_state(), "region": choice_state(),
            "delivery": choice_state(), "origin_zip": None,
            "distance": {"enabled": False, "range_miles": None}, "residency": "unknown",
            "budget": dict.fromkeys(BUDGET_FIELDS), "weights": DEFAULT_WEIGHTS.copy(),
            "academic_evidence": []}


def object_value(value, fields, path):
    if not isinstance(value, dict):
        raise InputError("expected_object", path)
    if set(value).difference(fields):
        # Do not echo arbitrary input keys, which can contain private information.
        raise InputError("unknown_field", path)
    return value


def number(value, path, low=0, high=None, *, integer=False, nullable=True, places=None):
    if value is None and nullable:
        return None
    if type(value) not in (int, float) or integer and type(value) is not int:
        raise InputError("invalid_number", path)
    try:
        finite = math.isfinite(value)
    except OverflowError:
        finite = False
    if not finite or value < low or high is not None and value > high:
        raise InputError("number_out_of_range", path, minimum=low, maximum=high)
    if places is not None and Decimal(str(value)).as_tuple().exponent < -places:
        raise InputError("too_many_decimal_places", path, places=places)
    return value


def enum(value, supported, path):
    if not isinstance(value, str) or value not in supported:
        raise InputError("invalid_option", path)
    return value


def boolean(value, path):
    if type(value) is not bool:
        raise InputError("expected_boolean", path)
    return value


def option_list(values, options, path):
    if not isinstance(values, list):
        raise InputError("expected_list", path)
    result = [enum(value, options, path) for value in values]
    if len(set(result)) != len(result):
        raise InputError("duplicate_option", path)
    return result


def validate_choice(raw, options, path):
    raw = object_value(raw, {"state", "values", "required"}, path)
    state = enum(raw.get("state", "unknown"), ("unknown", "any", "selected"), path + ".state")
    values = option_list(raw.get("values", []), options, path + ".values")
    required = boolean(raw.get("required", False), path + ".required")
    if state == "selected" and not values or state != "selected" and (values or required):
        raise InputError("inconsistent_selection", path)
    return choice_state(state, values, required)


def course_codes(values, path):
    if values is None:
        return None
    if not isinstance(values, list) or any(not isinstance(value, str) for value in values):
        raise InputError("expected_course_list", path)
    cleaned = [normalize_course(value) for value in values]
    if any(re.fullmatch(r"[A-Z]{2,8} [0-9]{2,5}[A-Z]?", value) is None for value in cleaned):
        raise InputError("invalid_course_code", path)
    return sorted(set(cleaned))


def validate_evidence(values, dataset, year):
    if not isinstance(values, list):
        raise InputError("expected_list", "academic_evidence")
    programs = {p.program_id: p for p in dataset.programs}
    evidence = []
    seen = set()
    for index, raw in enumerate(values):
        path = "academic_evidence." + str(index)
        fields = {"program_id", "application_year", "confirmed_entry_credits",
                  "confirmed_completed_prerequisites"}
        raw = object_value(raw, fields, path)
        program_id = enum(raw.get("program_id"), programs, path + ".program_id")
        evidence_year = number(raw.get("application_year"), path + ".application_year",
                               1000, 9999, integer=True, nullable=False)
        if evidence_year != year or evidence_year != programs[program_id].known("applicable_year"):
            raise InputError("evidence_year_mismatch", path + ".application_year")
        if program_id in seen:
            raise InputError("duplicate_evidence", path + ".program_id")
        seen.add(program_id)
        evidence.append({"program_id": program_id, "application_year": evidence_year,
                         "confirmed_entry_credits": number(raw.get("confirmed_entry_credits"),
                                                           path + ".confirmed_entry_credits"),
                         "confirmed_completed_prerequisites": course_codes(
                             raw.get("confirmed_completed_prerequisites"),
                             path + ".confirmed_completed_prerequisites")})
    return evidence


def validate_profile(raw, dataset):
    profile = defaults()
    profile.update(object_value(raw, profile, "profile"))
    catalog = get_catalog(dataset)
    year = number(profile["application_year"], "application_year", 1000, 9999, integer=True)
    profile["application_year"] = year
    profile["gpa"] = number(profile["gpa"], "gpa", 0, 4)
    strategy = enum(profile["major_strategy"], ("decided", "comparing", "exploring"), "major_strategy")
    interest_ids = option_list(profile["interest_ids"], {o["id"] for o in catalog["interests"]}, "interest_ids")
    if strategy != "exploring" and interest_ids:
        raise InputError("inactive_field", "interest_ids")
    profile["interest_ids"] = interest_ids
    for key, catalog_key in (("major", "majors"), ("region", "regions"), ("delivery", "delivery")):
        profile[key] = validate_choice(profile[key], {o["id"] for o in catalog[catalog_key]}, key)
    major = profile["major"]
    if major["state"] == "selected":
        if strategy == "decided" and len(major["values"]) != 1:
            raise InputError("choose_one_major", "major.values")
        if strategy == "comparing" and len(major["values"]) < 2:
            raise InputError("choose_multiple_majors", "major.values")
    zipcode = profile["origin_zip"]
    if zipcode is not None:
        if not isinstance(zipcode, str) or not is_zip(zipcode.strip()):
            raise InputError("invalid_zip", "origin_zip")
        profile["origin_zip"] = zipcode.strip()
    distance = object_value(profile["distance"], {"enabled", "range_miles"}, "distance")
    enabled = boolean(distance.get("enabled", False), "distance.enabled")
    radius = number(distance.get("range_miles"), "distance.range_miles")
    if radius == 0 or not enabled and radius is not None:
        raise InputError("invalid_distance_range", "distance.range_miles")
    profile["distance"] = {"enabled": enabled, "range_miles": (radius or DEFAULT_DISTANCE) if enabled else None}
    budget = object_value(profile["budget"], BUDGET_FIELDS, "budget")
    budget = {key: number(budget.get(key), "budget." + key, places=2) for key in BUDGET_FIELDS}
    ideal, limit = budget["ideal_usd"], budget["soft_limit_usd"]
    if ideal is not None and limit is not None and ideal > limit:
        raise InputError("budget_order", "budget.soft_limit_usd")
    profile["budget"] = budget
    residency = enum(profile["residency"], ("in_state", "out_of_state", "unknown"), "residency")
    profile["residency"] = residency
    weights = object_value(profile["weights"], DEFAULT_WEIGHTS, "weights")
    profile["weights"] = {key: number(weights.get(key, default), "weights." + key, 0, 100,
                                      integer=True, nullable=False)
                          for key, default in DEFAULT_WEIGHTS.items()}
    profile["academic_evidence"] = validate_evidence(profile["academic_evidence"], dataset, year)
    return profile
