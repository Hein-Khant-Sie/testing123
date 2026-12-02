"""Bilingual, fixed explanations backed by the public match result."""
from .models import InputError
from .mvp import TOPICS

TEXT = {
    "recommended": ("主要推荐", "Recommendations"), "planning": ("转学规划", "Transfer planning"),
    "pending": ("待核实", "Needs verification"), "excluded": ("排除", "Excluded"),
    "cycle": ("适用年份", "Applicable year"), "transfer": ("接受转学", "Accepts transfers"),
    "gpa": ("最低 GPA", "Minimum GPA"), "credits": ("门槛学分", "Entry credits"),
    "prerequisites": ("先修课", "Prerequisites"), "major": ("专业", "Major"),
    "region": ("校区地区", "Campus region"), "delivery": ("授课形式", "Delivery format"),
    "budget": ("年学费硬上限", "Annual tuition cap"), "tuition": ("年学费", "Annual tuition"),
    "distance": ("距校区", "Distance to campus"), "geography": ("地理", "Geography"),
    "pass": ("通过", "Pass"), "fail": ("目前未达到", "Currently unmet"),
    "unknown": ("待核实", "Needs verification"), "not_applicable": ("不适用", "Not applicable"),
    "why": ("推荐原因", "Why this result?"), "checks": ("资格检查", "Eligibility checks"),
    "scores": ("分项评分", "Score breakdown"), "missing": ("缺失信息", "Missing information"),
    "materials": ("材料与截止日", "Materials and deadline"),
    "no_active_preferences": ("未启用评分", "No active scoring preferences"),
    "low_coverage": ("覆盖率低于 80%", "Coverage below 80%"),
    "geo_data_unavailable": ("离线坐标表不可用", "Offline coordinate table unavailable"),
    "origin_zip_missing": ("未填写起点 ZIP", "No origin ZIP entered"),
    "origin_zip_unmapped": ("起点 ZIP 无代表坐标", "Origin ZIP has no representative point"),
    "school_zip_missing": ("缺少有效的学校 ZIP", "School ZIP is missing or invalid"),
    "school_zip_unmapped": ("学校 ZIP 无代表坐标", "School ZIP has no representative point"),
    "year_not_verified": ("该年度资料待核实", "Data for that year needs verification"),
    "residency_unknown": ("学费居民类别未知", "Tuition residency unknown"),
    "tuition_missing": ("专业级学费缺失", "Program tuition missing"),
    "tuition_invalid": ("专业级学费无效", "Program tuition invalid"),
    "tuition_conflict": ("专业级学费有冲突", "Program tuition sources conflict"),
    "gap": ("当前 {actual}，门槛 {required}，相差 {gap}", "Current {actual}, required {required}, gap {gap}"),
    "compare": ("当前 {actual}，要求 {required}", "Current {actual}, required {required}"),
    "options": ("候选为 {actual}，所选条件为 {allowed}", "Candidate: {actual}. Selected: {allowed}"),
    "first_choice": ("命中首选", "First choice"),
    "alternate_choice": ("命中其他可接受选项", "Acceptable alternative"),
    "unselected_choice": ("已知选项未命中偏好", "Known option outside selected preferences"),
    "missing_courses": ("还缺 {codes}", "Still needed: {codes}"),
    "required_courses": ("要求课程 {codes}", "Required courses: {codes}"),
    "transfer_closed": ("已明确不接受转学", "Explicitly does not accept transfers"),
    "invalid": ("字段无效", "Invalid field"), "conflict": ("资料来源冲突", "Conflicting data"),
    "source": ("来源", "Source"), "coverage": ("覆盖率", "Coverage"), "fit": ("适配分", "Fit"),
    "institutional_point": ("校方公布的校区代表点", "University-published campus reference point"),
    "unscored": ("未评分", "Unscored"), "no_items": ("本项没有明细。", "No details for this topic."),
    "planning_note": ("请核对目标年度要求及本校课程对应，再据此制定学习计划。",
                      "Verify the target year's requirements and course equivalencies before planning courses."),
    "credit_note": ("门槛学分是申请条件。课程能抵多少学分需另查课程对应和学位要求。",
                    "Entry credits are an admission requirement. Verify equivalencies for degree credit."),
    "disclaimer": ("适配分衡量已知偏好，录取概率未计算。",
                   "Fit measures known preferences. Admission probability is not calculated."),
    "planning_available": ("当前无主要推荐。以下为可继续考虑的转学规划候选。",
                           "No current recommendations. Review these transfer planning options."),
    "no_recommended": ("当前无主要推荐。请查看待核实项。", "No current recommendations. Review the items needing verification."),
    "no_candidates": ("当前数据没有可比较的组合。", "The dataset has no options to compare."),
    "all_excluded": ("全部被排除。可查询原因或编辑答案。", "All options were excluded. Review reasons or edit your answers."),
    "deadline": ("截止日", "Deadline"), "application_requirements": ("申请材料", "Application materials"),
    "deadline_type_unknown": ("截止类型待核实", "Deadline type needs verification"),
    "missing_data": ("缺少可用数据", "Data unavailable"),
    "miles": ("{value:.1f} 英里（ZIP 近似直线距离）", "{value:.1f} mi (approximate ZIP straight-line distance)"),
    "annual_usd": ("${value:,.2f} / 年", "${value:,.2f} / year"),
    "synthetic": ("【虚构测试数据】申请要求、费用和专业组合用于演示。",
                  "[Synthetic test data] Requirements, costs and options are for demonstration."),
}


def labels(locale):
    if not isinstance(locale, str) or locale not in {"zh", "en"}:
        raise InputError("invalid_option", "locale")
    return {key: pair[locale == "en"] for key, pair in TEXT.items()}


def display_value(value, tr):
    if value is None:
        return tr["unknown"]
    if isinstance(value, (int, float)):
        return format(value, ".12g")
    if isinstance(value, list):
        return ", ".join(display_value(item, tr) for item in value)
    friendly = {"in_person": "In-person", "online": "Online", "hybrid": "Hybrid", "nyc": "NYC"}
    return friendly.get(value, str(value).removeprefix("city:"))


def check_line(check, tr):
    rule, params = check["rule_id"], check["params"]
    line = tr[rule] + " · " + tr[check["status"]]
    if "required" in params and (params.get("actual") is not None or params["required"] is not None):
        line += " · " + tr["compare"].format(actual=display_value(params.get("actual"), tr),
                                             required=display_value(params["required"], tr))
    elif check["reason_code"] == "required_option":
        line += " · " + tr["options"].format(actual=display_value(params["actual"], tr),
                                             allowed=display_value(params["allowed"], tr))
    if params.get("missing"):
        line += " · " + tr["missing_courses"].format(codes=", ".join(params["missing"]))
    elif check["status"] == "unknown" and params.get("required_courses"):
        line += " · " + tr["required_courses"].format(codes=", ".join(params["required_courses"]))
    if rule == "transfer" and check["status"] == "fail":
        line += " · " + tr["transfer_closed"]
    for state in ("conflict", "invalid"):
        if state in params.get("unavailable_fields", {}).values():
            line += " · " + tr[state]
    reason = params.get("tuition_reason") or check["reason_code"]
    if check["status"] == "unknown" and reason in tr:
        line += " · " + tr[reason]
    return line


def gap_line(gap, tr):
    rule = gap["rule_id"]
    if rule == "prerequisites":
        detail = tr["missing_courses"].format(codes=", ".join(gap["missing_course_codes"]))
    else:
        values = {key: display_value(gap[key], tr) for key in ("required", "gap")}
        detail = tr["gap"].format(actual=display_value(gap["current"], tr), **values)
    return tr[rule] + " · " + detail


def score_line(score, tr):
    criterion, value = score["criterion_id"], score["value"]
    if value is None:
        detail = tr.get(score["reason_code"], tr["unknown"])
        return tr[criterion] + " · " + detail
    line = f"{tr[criterion]} · {value:.1f} / 100"
    params = score["params"]
    if score["reason_code"] == "ordered_preference":
        descriptions = {100: "first_choice", 60: "alternate_choice", 0: "unselected_choice"}
        return line + " · " + tr[descriptions[value]] + " · " + display_value(params["actual"], tr)
    if criterion == "tuition":
        return line + " · " + tr["annual_usd"].format(value=params["actual"])
    if criterion == "distance":
        return line + " · " + tr["miles"].format(value=params["miles"])
    return line


def explain(result, program_id, topic, locale):
    tr = labels(locale)
    if not isinstance(topic, str) or topic not in TOPICS:
        raise InputError("invalid_topic", "topic")
    candidate = next((row for row in result["candidates"] if row["program_id"] == program_id), None)
    if candidate is None:
        raise InputError("program_not_found", "program_id")
    messages, evidence = [], []
    if topic in {"why", "checks", "missing", "credits", "planning"}:
        checks = candidate["checks"]
        if topic in {"missing", "planning"}:
            checks = [row for row in checks if row["status"] == "unknown"]
        elif topic == "credits":
            checks = [row for row in checks if row["rule_id"] in {"credits", "prerequisites"}]
        elif topic == "why":
            checks = [row for row in checks if row["status"] != "not_applicable"]
        evidence.extend(checks)
        messages.extend(check_line(row, tr) for row in checks)
    if topic in {"why", "scores", "missing"}:
        scores = [row for row in candidate["scores"] if topic != "missing" or row["value"] is None]
        messages.extend(score_line(row, tr) for row in scores)
        evidence.extend(scores)
        messages.extend(tr[row["reason_code"]] for row in candidate["reasons"]
                        if row["reason_code"] in {"low_coverage", "no_active_preferences"})
    if topic in {"why", "planning"} and candidate["academic_gaps"]:
        evidence.extend(candidate["academic_gaps"])
        messages.extend(gap_line(row, tr) for row in candidate["academic_gaps"])
        messages.append(tr["planning_note"])
    if topic == "credits":
        messages.append(tr["credit_note"])
    if topic in {"tuition", "distance"}:
        record = candidate[topic]
        evidence.append(record)
        value = record["amount_usd"] if topic == "tuition" else record["miles"]
        detail = tr.get(record["reason_code"], tr["unknown"]) if value is None else tr[
            "annual_usd" if topic == "tuition" else "miles"].format(value=value)
        messages.append(tr[topic] + " · " + detail)
        if topic == "distance" and record.get("school_point_source"):
            source = record["school_point_source"]
            if source["kind"] == "institutional":
                messages.append(tr["institutional_point"] + " · " + source["label"])
            messages.append(tr["source"] + " · " + source["url"])
    if topic in {"materials", "missing"}:
        for row in candidate["reasons"]:
            code = row["reason_code"]
            if code not in {"deadline", "application_requirements"} or topic == "missing" and row["value"] is not None:
                continue
            message = tr[code] + " · " + (row["value"] or tr["missing_data"])
            if row["year"] is not None:
                message += f" ({row['year']})"
            if code == "deadline" and row.get("deadline_kind") not in {"final", "priority"}:
                message += " · " + tr["deadline_type_unknown"]
            messages.append(message)
            evidence.append(row)
    return {"program_id": program_id, "topic": topic,
            "messages": messages or [tr["no_items"]], "evidence": evidence}
