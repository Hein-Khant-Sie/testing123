from datetime import date
from .models import Check


def outcome(ctx, spec, status, message, **params):
    fields = [spec["data_field"]] if spec.get("data_field") else spec.get("data_fields", [])
    sources = tuple(dict.fromkeys(s for f in fields for s in ctx.program.fact(f).sources))
    return Check(spec["id"], status, message, params, sources)


def minimum(ctx, spec):
    minimum = ctx.program.known(spec["data_field"])
    value = ctx.profile.get(spec["profile_field"])
    if minimum is None or value is None:
        return outcome(ctx, spec, "unknown", "missing_comparison", actual=value, required=minimum)
    return outcome(ctx, spec, "pass" if value >= minimum else "fail", "minimum", actual=value, required=minimum)


def cycle(ctx, spec):
    year = ctx.program.known("applicable_year")
    return outcome(ctx, spec, "pass" if year == ctx.profile["application_year"] else "unknown", "cycle",
                   actual=ctx.profile["application_year"], required=year)


def accepts_transfer(ctx, spec):
    values = [ctx.program.known(f) for f in spec["data_fields"]]
    status = "fail" if False in values else "unknown" if None in values else "pass"
    return outcome(ctx, spec, status, "accepts_transfer")


def prerequisites(ctx, spec):
    required = ctx.program.known(spec["data_field"])
    if required == []:
        return outcome(ctx, spec, "pass", "no_prerequisites")
    completed = ctx.profile["completed_courses"]
    if required is None or completed is None or not ctx.profile["course_mapping_confirmed"]:
        return outcome(ctx, spec, "unknown", "courses_unconfirmed")
    missing = sorted(set(required) - set(completed))
    return outcome(ctx, spec, "fail" if missing else "pass", "prerequisites", missing=missing, required=required)


def deadline(ctx, spec):
    end = ctx.program.known("deadline")
    if end is None or ctx.program.known("deadline_kind") != "final":
        return outcome(ctx, spec, "unknown", "deadline_unknown")
    actual = ctx.profile["evaluation_date"]
    return outcome(ctx, spec, "pass" if date.fromisoformat(actual) <= date.fromisoformat(end) else "fail",
                   "deadline", actual=actual, required=end)


def set_constraint(ctx, spec):
    selections = ctx.profile[spec["profile_field"]]
    if not ctx.profile[spec["enabled_field"]]:
        return outcome(ctx, spec, "not_applicable", "not_required")
    value = ctx.program.known(spec["data_field"])
    if value is None:
        return outcome(ctx, spec, "unknown", "field_unknown")
    return outcome(ctx, spec, "pass" if value in selections else "fail", "selection", actual=value, required=selections)


def required_feature(ctx, spec):
    if ctx.profile[spec["profile_field"]] != "required":
        return outcome(ctx, spec, "not_applicable", "not_required")
    value = ctx.program.known(spec["data_field"])
    return outcome(ctx, spec, "unknown" if value is None else "pass" if value else "fail", "feature", actual=value)


def budget_cap(ctx, spec):
    if not ctx.profile["budget_hard"]:
        return outcome(ctx, spec, "not_applicable", "not_required")
    actual, maximum = ctx.cost.total, ctx.profile["budget_max"]
    return outcome(ctx, spec, "unknown" if actual is None else "pass" if actual <= maximum else "fail",
                   "budget_cap", actual=actual, required=maximum)


def materials(ctx, spec):
    value = ctx.program.known(spec["data_field"])
    return outcome(ctx, spec, "info" if value else "unknown", "materials", actual=value)


BUILTIN_RULES = {"minimum": minimum, "cycle": cycle, "accepts_transfer": accepts_transfer,
                 "prerequisites": prerequisites, "deadline": deadline, "set_constraint": set_constraint,
                 "required_feature": required_feature, "budget_cap": budget_cap, "materials": materials}
