"""Bilingual terminal interaction and local JSON entry points for the MVP."""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import re
import sys
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

from .config import ROOT
from .i18n import Translator
from .models import ConfigError, InputError
from .mvp import GROUPS, TOPICS, MVPConfigError, load_mvp_dataset, match, validate_request, zip_coverage
from .mvp_explain import display_value, explain, gap_line, labels
from .mvp_geo import DEFAULT_PATH, ZipResolver, is_zip
from .mvp_profile import (DEFAULT_YEAR, SCHEMA_VERSION, choice_state, course_codes,
                          defaults, get_catalog, number, validate_profile)
from .questionnaire import UserQuit, read, yes_no

UI = {
    "title": ("社区大学转学匹配 · 终端测试", "Community college transfer matching · terminal test"),
    "major_strategy": ("专业方向", "Major direction"), "decided": ("我已确定", "I have decided"),
    "comparing": ("我在比较几个专业", "I am comparing majors"), "exploring": ("我想探索", "I want to explore"),
    "interests": ("感兴趣的领域", "Areas of interest"), "suggestions": ("可以考虑的专业", "Majors to consider"),
    "major_pick": ("从已收录专业中选择", "Choose from the covered majors"),
    "missing_major": ("当前资料只覆盖下列专业。", "The current dataset covers the majors listed below."),
    "ordered": ("按偏好顺序输入编号，逗号分隔", "Enter numbers in preference order, separated by commas"),
    "optional": ("? 不知道，0 都可以，回车保留", "? unknown, 0 no restriction, Enter keeps current"),
    "required": ("这是必须条件吗？", "Is this a must-have?"),
    "year": ("目标申请年份（? 未知）", "Target application year (? unknown)"),
    "grade": ("当前 GPA（0–4，? 未知）", "Current GPA (0–4, ? unknown)"),
    "zip": ("用于估算距离的五位起点 ZIP（? 跳过）", "Five-digit origin ZIP for approximate distance (? skip)"),
    "prefer_nearby": ("排序时更偏好附近校区吗？", "Prefer nearby campuses in the ranking?"),
    "distance_range": ("距离评分范围（英里）", "Distance scoring range (miles)"),
    "ideal_usd": ("理想年学费（美元，? 跳过）", "Ideal annual tuition (USD, ? skip)"),
    "soft_limit_usd": ("软评分上限（美元，? 跳过）", "Soft scoring limit (USD, ? skip)"),
    "hard_cap_usd": ("必须满足的年学费上限（美元，? 跳过）", "Hard annual tuition cap (USD, ? skip)"),
    "residency": ("你适用的学费居民类别", "Your tuition residency category"),
    "in_state": ("州内", "In-state"), "out_of_state": ("州外", "Out-of-state"),
    "weights": ("调整四项相对权重（0–100）", "Adjust relative weights (0–100)"),
    "summary": ("确认需求摘要", "Confirm your answers"), "confirmed": ("确认并匹配？", "Confirm and match?"),
    "all_ok": ("都可以", "No restriction"), "soft": ("偏好", "Preference"), "hard": ("必须", "Required"),
    "private_zip": ("已填起点 ZIP（仅本次会话）", "Origin ZIP entered (session only)"),
    "has_evidence": ("已填写学术确认的候选数", "Options with confirmed academic evidence"),
    "option": ("请选择", "Choose an option"), "invalid": ("输入有误，请重填。", "Invalid input. Try again."),
    "editing": ("编辑哪一组答案？", "Which answers do you want to edit?"),
    "academic": ("学术情况", "Academic information"), "location": ("地点和授课形式", "Location and delivery"),
    "edit": ("修改答案", "Edit answers"), "evidence": ("核实一个候选的学分／课程", "Confirm credits or courses for one option"),
    "inspect": ("查询候选与原因", "Inspect an option"), "show_all": ("显示全部候选", "Show all options"),
    "export": ("显示结果 JSON", "Show result JSON"), "exit": ("退出", "Exit"),
    "cancel": ("取消", "Cancel"), "done": ("完成编辑并查看摘要", "Finish editing and review"),
    "id": ("候选 ID（0 返回）", "Candidate ID (0 to return)"),
    "topics": ("选择要查看的内容", "Choose a detail to view"),
    "confirm_evidence": ("你已核实以下学分或课程适用于该专业和年份吗？", "Have you verified these credits or courses apply to this program and year?"),
    "evidence_year": ("请先选择此候选资料适用的年份。", "First select the year covered by this option."),
    "credit_prompt": ("已确认门槛学分（? 未知）", "Confirmed entry credits (? unknown)"),
    "course_prompt": ("已确认课程代码，逗号或分号分隔（0 表示没有，? 未知）",
                      "Confirmed courses, comma or semicolon separated (0 none, ? unknown)"),
    "invalid_order": ("理想预算须小于等于软评分上限。请重填。", "Ideal tuition must be at or below the soft limit. Try again."),
    "invalid_zip": ("ZIP 必须是五位数字。", "Use exactly five ASCII digits for the ZIP."),
    "unknown_option": ("找不到这个选项。", "That option is unavailable."),
    "dataset_error": ("无法读取数据表，请检查工作簿表名、主键和关联。", "Unable to read the dataset. Check tables, keys and references."),
    "config_error": ("匹配配置无效。", "The matching configuration is invalid."),
    "profile_error": ("无法读取答案文件，请检查路径和 JSON。", "Unable to read the answers. Check the file and JSON."),
    "version_error": ("答案版本不受支持。请使用当前 MVP 格式的答案文件。", "Unsupported answers version. Use an answers file in the current MVP format."),
    "eof": ("输入已结束。", "Input ended."), "hidden": ("还有 {count} 项，可在菜单显示全部。", "{count} more options. Use the menu to show all."),
}


def _ui(language):
    return {key: pair[language == "en"] for key, pair in UI.items()}


def _json(value):
    print(json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2))


def render_result(result, language, limit=5):
    tr, ui = labels(language), _ui(language)
    if result["synthetic"]:
        print(tr["synthetic"])
    if any(warning["code"] == "GEO_DATA_UNAVAILABLE" for warning in result["warnings"]):
        print(tr["geo_data_unavailable"])
    if result["status"] != "ok":
        print(tr[result["status"]])
    print(tr["disclaimer"])
    for group in GROUPS:
        count = result["counts"][group]
        print(f"\n{tr[group]} ({count})")
        rows = [candidate for candidate in result["candidates"] if candidate["group"] == group]
        visible = rows[:limit] if limit else rows
        for row in visible:
            line = f"  [{row['program_id']}] {row['school_name']} / {row['major_name']}"
            if row["fit_score"] is not None:
                line += f" · {tr['fit']} {row['fit_score']:.1f} / 100 · {tr['coverage']} {row['coverage']:.1%}"
            elif group != "excluded":
                line += " · " + tr["unscored"]
                if row["coverage"] is not None:
                    line += f" · {tr['coverage']} {row['coverage']:.1%}"
            distance = row["distance"]
            distance_text = (tr["miles"].format(value=distance["miles"]) if distance["miles"] is not None
                             else tr[distance["reason_code"]])
            point_source = distance.get("school_point_source")
            if distance["miles"] is not None and point_source and point_source["kind"] == "institutional":
                distance_text += " · " + tr["institutional_point"]
            print(line + " · " + tr["distance"] + " " + distance_text)
            if group == "planning":
                for gap in row["academic_gaps"]:
                    print("      " + gap_line(gap, tr))
                unverified = [tr[check["rule_id"]] for check in row["checks"] if check["status"] == "unknown"]
                if unverified:
                    print("      " + tr["unknown"] + " · " + ", ".join(unverified))
        if len(visible) < count:
            print("  " + ui["hidden"].format(count=count - len(visible)))
    if result["status"] == "all_excluded":
        for rule, count in result["exclusion_summary"].items():
            print(f"  {tr[rule]} · {count}")


class Terminal:
    def __init__(self, dataset, resolver, language):
        self.dataset = dataset
        self.resolver = resolver
        self.language = language
        self.tr = labels(language)
        self.ui = _ui(language)
        self.translator = Translator(language)
        self.catalog = get_catalog(dataset)
        self.programs = {program.program_id: program for program in dataset.programs}

    def _menu(self, title, items, default=None):
        print("\n" + title)
        for index, item in enumerate(items, 1):
            print(f"  {index}. {item}")
        while True:
            suffix = f" [{default + 1}]" if default is not None else ""
            raw = read(self.ui["option"] + suffix + " > ")
            if not raw and default is not None:
                return default
            if re.fullmatch(r"[0-9]+", raw) and len(raw) <= 8 and 1 <= int(raw) <= len(items):
                return int(raw) - 1
            print(self.ui["invalid"])

    def _ask_value(self, title, current, validator, parse=lambda value: value, nullable=True, private=False):
        shown = self.ui["private_zip"] if private and current is not None else display_value(current, self.tr)
        while True:
            raw = read(f"{title} [{shown}] > ")
            if not raw:
                return current
            if raw in {"?", "？"} and nullable:
                return None
            try:
                return validator(parse(raw))
            except (ValueError, OverflowError):
                print(self.ui["invalid_zip"] if private else self.ui["invalid"])

    def _number(self, title, current, field, low=0, high=None, integer=False, nullable=True, places=None):
        return self._ask_value(title, current,
                               lambda value: number(value, field, low, high, integer=integer, places=places),
                               int if integer else float, nullable)

    def _selected(self, title, options, current, minimum=1, maximum=None):
        print("\n" + title)
        for index, item in enumerate(options, 1):
            print(f"  {index}. {item['label']}")
        if not options:
            return choice_state()
        print(self.ui["ordered"] + " · " + self.ui["optional"])
        prior = display_value(current["values"], self.tr) if current["values"] else (
            self.ui["all_ok"] if current["state"] == "any" else self.tr["unknown"])
        while True:
            raw = read(f"[{prior}] > ")
            if not raw:
                return deepcopy(current)
            if raw in {"?", "？", "0"}:
                return choice_state("any" if raw == "0" else "unknown")
            parts = re.split(r"[,，、\s]+", raw)
            if any(re.fullmatch(r"[0-9]{1,8}", item) is None for item in parts):
                print(self.ui["invalid"])
                continue
            indexes = [int(item) - 1 for item in parts]
            if (not minimum <= len(indexes) <= (maximum if maximum is not None else len(options))
                    or len(set(indexes)) != len(indexes) or any(not 0 <= i < len(options) for i in indexes)):
                print(self.ui["invalid"])
                continue
            return choice_state("selected", [options[index]["id"] for index in indexes], current["required"])

    def _choose_required(self, selection):
        if selection["state"] == "selected":
            selection["required"] = yes_no(self.ui["required"], self.translator, selection["required"])
        return selection

    def major(self, profile):
        ui = self.ui
        modes = ("decided", "comparing", "exploring")
        prior = profile["major_strategy"]
        mode = modes[self._menu(ui["major_strategy"], [ui[key] for key in modes], modes.index(prior))]
        if mode != prior:
            profile["major"] = choice_state()
            profile["interest_ids"] = []
        profile["major_strategy"] = mode
        options = self.catalog["majors"]
        if mode == "exploring":
            groups = self.catalog["interests"]
            local = [{"id": group["id"], "label": group["label"][self.language]} for group in groups]
            active = profile["interest_ids"]
            choice = self._selected(ui["interests"], local, choice_state("selected" if active else "unknown", active))
            if choice["values"] != active:
                profile["major"] = choice_state()
            profile["interest_ids"] = choice["values"]
            by_id = {group["id"]: group["majors"] for group in groups}
            suggested = list(dict.fromkeys(major for key in choice["values"] for major in by_id[key]))
            if suggested:
                print(ui["suggestions"] + " · " + ", ".join(suggested))
                options_by_id = {item["id"]: item for item in options}
                options = [options_by_id[key] for key in suggested] + [item for item in options if item["id"] not in suggested]
        print(ui["missing_major"])
        chosen = self._selected(ui["major_pick"], options, profile["major"], 2 if mode == "comparing" else 1,
                                1 if mode == "decided" else None)
        profile["major"] = self._choose_required(chosen)

    def academic(self, profile):
        prior_year = profile["application_year"]
        year = self._number(self.ui["year"], prior_year, "application_year", 1000, 9999, integer=True)
        if year != prior_year:
            profile["academic_evidence"] = []
        profile["application_year"] = year
        profile["gpa"] = self._number(self.ui["grade"], profile["gpa"], "gpa", 0, 4)

    def location(self, profile):
        for key, options in (("region", self.catalog["regions"]), ("delivery", self.catalog["delivery"])):
            profile[key] = self._choose_required(self._selected(self.tr[key], options, profile[key]))

        def validate_zip(value):
            if not is_zip(value):
                raise InputError("invalid_zip", "origin_zip")
            return value

        profile["origin_zip"] = self._ask_value(self.ui["zip"], profile["origin_zip"], validate_zip, private=True)
        if yes_no(self.ui["prefer_nearby"], self.translator, profile["distance"]["enabled"]):
            def positive(value):
                number(value, "distance.range_miles", nullable=False)
                if value <= 0:
                    raise InputError("invalid_distance_range", "distance.range_miles")
                return value
            prior = profile["distance"]["range_miles"] or self.catalog["default_range_miles"]
            radius = self._ask_value(self.ui["distance_range"], prior, positive, float, nullable=False)
            profile["distance"] = {"enabled": True, "range_miles": radius}
        else:
            profile["distance"] = {"enabled": False, "range_miles": None}

    def budget(self, profile):
        budget = profile["budget"]
        for key in ("ideal_usd", "soft_limit_usd", "hard_cap_usd"):
            maximum_check = key == "soft_limit_usd" and budget["ideal_usd"] is not None
            while True:
                value = self._number(self.ui[key], budget[key], "budget." + key, places=2)
                if not maximum_check or value is None or budget["ideal_usd"] <= value:
                    budget[key] = value
                    break
                print(self.ui["invalid_order"])
        if any(value is not None for value in budget.values()):
            choices = ("in_state", "out_of_state", "unknown")
            options = [self.ui["in_state"], self.ui["out_of_state"], self.tr["unknown"]]
            profile["residency"] = choices[self._menu(self.ui["residency"], options, choices.index(profile["residency"]))]
        else:
            profile["residency"] = "unknown"

    def weights(self, profile):
        for key, current in profile["weights"].items():
            profile["weights"][key] = self._number(self.tr[key], current, "weights." + key,
                                                    0, 100, integer=True, nullable=False)

    def summary(self, profile):
        ui, tr = self.ui, self.tr
        print("\n" + ui["summary"])
        print(f"  {ui['major_strategy']} · {ui[profile['major_strategy']]}")
        for label, key in ((ui["year"], "application_year"), (ui["grade"], "gpa")):
            print(f"  {label} · {display_value(profile[key], tr)}")
        for key in ("major", "region", "delivery"):
            choice = profile[key]
            if choice["state"] == "selected":
                value = display_value(choice["values"], tr) + " · " + ui["hard" if choice["required"] else "soft"]
            else:
                value = ui["all_ok"] if choice["state"] == "any" else tr["unknown"]
            print(f"  {tr[key]} · {value}")
        if profile["origin_zip"] is not None:
            print("  " + ui["private_zip"])
        if profile["distance"]["enabled"]:
            print(f"  {ui['distance_range']} · {profile['distance']['range_miles']}")
        for key, value in profile["budget"].items():
            if value is not None:
                print(f"  {ui[key]} · {value}")
        residency = profile["residency"]
        if any(value is not None for value in profile["budget"].values()):
            print(f"  {ui['residency']} · {ui.get(residency, tr['unknown'])}")
        weight_text = ", ".join(f"{tr[key]} {value}" for key, value in profile["weights"].items())
        print(f"  {ui['weights']} · {weight_text}")
        print(f"  {ui['has_evidence']} · {len(profile['academic_evidence'])}")

    def edit(self, profile):
        draft = deepcopy(profile)
        actions = (self.major, self.academic, self.location, self.budget, self.weights)
        items = [self.tr["major"], self.ui["academic"], self.ui["location"], self.tr["tuition"], self.ui["weights"],
                 self.ui["done"], self.ui["cancel"]]
        while True:
            choice = self._menu(self.ui["editing"], items)
            if choice < len(actions):
                actions[choice](draft)
            elif choice == len(actions):
                return draft
            else:
                return None

    def _program(self):
        while True:
            pid = read(self.ui["id"] + " > ")
            if pid == "0" or not pid:
                return None
            program = self.programs.get(pid) or self.programs.get(pid.upper())
            if program is not None:
                return program
            print(self.ui["unknown_option"])

    def add_evidence(self, profile, result):
        program = self._program()
        if program is None:
            return None
        year = profile["application_year"]
        if year is None or year != program.known("applicable_year"):
            print(self.ui["evidence_year"])
            return None
        print("\n".join(explain(result, program.program_id, "credits", self.language)["messages"]))
        if not yes_no(self.ui["confirm_evidence"], self.translator):
            return None
        draft = deepcopy(profile)
        existing = next((item for item in draft["academic_evidence"] if item["program_id"] == program.program_id), {})
        credits = self._number(self.ui["credit_prompt"], existing.get("confirmed_entry_credits"), "credits")

        def parse_courses(raw):
            return [] if raw == "0" else re.split(r"[;,；，]+", raw)

        courses = self._ask_value(self.ui["course_prompt"], existing.get("confirmed_completed_prerequisites"),
                                  lambda values: course_codes(values, "prerequisites"), parse_courses)
        draft["academic_evidence"] = [item for item in draft["academic_evidence"] if item["program_id"] != program.program_id]
        if credits is not None or courses is not None:
            draft["academic_evidence"].append({"program_id": program.program_id, "application_year": year,
                                                "confirmed_entry_credits": credits,
                                                "confirmed_completed_prerequisites": courses})
        return draft

    def inspect(self, result):
        program = self._program()
        if program is None:
            return
        topic = self._menu(self.ui["topics"], [self.tr[key] for key in TOPICS] + [self.ui["cancel"]])
        if topic == len(TOPICS):
            return
        answer = explain(result, program.program_id, TOPICS[topic], self.language)
        print("\n".join(answer["messages"]))
        locations = dict.fromkeys(f"{source['sheet']}!{source['column']} (row {source['row']})"
                                  for item in answer["evidence"] for source in item.get("sources", []))
        if locations:
            print(self.tr["source"] + " · " + ", ".join(locations))

    def _calculate(self, draft):
        profile = validate_profile(draft, self.dataset)
        result = match({"schema_version": SCHEMA_VERSION, "profile": profile}, self.dataset, self.resolver)
        return profile, result

    def run(self, initial=None):
        print(self.ui["title"])
        if self.dataset.synthetic:
            print(self.tr["synthetic"])
        draft = deepcopy(initial) if initial is not None else defaults()
        if initial is None:
            draft["application_year"] = DEFAULT_YEAR
            for step in (self.major, self.academic, self.location, self.budget):
                step(draft)
            if yes_no(self.ui["weights"], self.translator):
                self.weights(draft)
        while True:
            self.summary(draft)
            if yes_no(self.ui["confirmed"], self.translator, default=True):
                profile, result = self._calculate(draft)
                break
            updated = self.edit(draft)
            if updated is None:
                return
            draft = updated
        render_result(result, self.language)
        items = [self.ui[key] for key in ("inspect", "edit", "evidence", "show_all", "export", "exit")]
        while True:
            choice = self._menu(self.ui["title"], items)
            if choice == 0:
                self.inspect(result)
            elif choice in {1, 2}:
                updated = self.edit(profile) if choice == 1 else self.add_evidence(profile, result)
                if updated is None:
                    continue
                self.summary(updated)
                if yes_no(self.ui["confirmed"], self.translator, default=True):
                    try:
                        profile, result = self._calculate(updated)
                    except InputError as error:
                        print(self.ui["invalid"] + " " + error.field)
                        continue
                    render_result(result, self.language)
            elif choice == 3:
                render_result(result, self.language, limit=0)
            elif choice == 4:
                _json(result)
            else:
                return


def main(argv=None, default_language="zh"):
    parser = argparse.ArgumentParser()
    parser.add_argument("--lang", choices=("zh", "en"), default=default_language)
    parser.add_argument("--data", type=Path, default=ROOT / "synthetic_transfer_test_data.xlsx")
    parser.add_argument("--geo-data", type=Path, default=DEFAULT_PATH)
    parser.add_argument("--profile", type=Path)
    parser.add_argument("--json", action="store_true", help="Print the complete match response as JSON")
    parser.add_argument("--interactive", action="store_true", help="Edit and inspect a profile in the terminal")
    diagnostics = parser.add_mutually_exclusive_group()
    diagnostics.add_argument("--catalog", action="store_true", help="Print the catalog as JSON")
    diagnostics.add_argument("--zip-audit", action="store_true", help="Print school ZIP coverage as JSON")
    args = parser.parse_args(argv)
    if args.json and (args.interactive or not (args.profile or args.catalog or args.zip_audit)):
        parser.error("--json requires --profile, --catalog or --zip-audit and does not combine with --interactive")
    if args.profile and (args.catalog or args.zip_audit):
        parser.error("--profile does not combine with diagnostics")
    ui = _ui(args.lang)
    structured = args.json or args.catalog or args.zip_audit

    def fail(code, message, **details):
        if structured:
            _json({"error": {"code": code, "message": message, "details": details}})
        else:
            print(message + (" " + details["field_path"] if details.get("field_path") else ""), file=sys.stderr)
        return 1

    try:
        dataset = load_mvp_dataset(args.data.expanduser())
    except MVPConfigError:
        return fail("CONFIG_INVALID", ui["config_error"])
    except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError, OverflowError, ParseError, BadZipFile) as error:
        return fail("DATASET_INVALID", ui["dataset_error"], diagnostic=str(error) if isinstance(error, ConfigError) else None)
    if args.catalog:
        _json(get_catalog(dataset))
        return 0
    resolver = ZipResolver.load(args.geo_data.expanduser())
    if args.zip_audit:
        _json(zip_coverage(dataset, resolver))
        return 0
    try:
        if args.profile:
            try:
                request = json.loads(args.profile.expanduser().read_text(encoding="utf-8"))
            except (OSError, ValueError):
                return fail("INPUT_INVALID", ui["profile_error"], field_path="profile")
            if args.interactive:
                Terminal(dataset, resolver, args.lang).run(validate_request(request, dataset))
            else:
                result = match(request, dataset, resolver)
                if args.json:
                    _json(result)
                else:
                    render_result(result, args.lang)
        else:
            Terminal(dataset, resolver, args.lang).run()
    except InputError as error:
        version = error.code == "unsupported_schema_version"
        return fail("UNSUPPORTED_SCHEMA_VERSION" if version else "INPUT_INVALID",
                    ui["version_error"] if version else ui["invalid"], field_path=error.field,
                    reason_code=error.code, **error.params)
    except (UserQuit, KeyboardInterrupt):
        return 0
    except EOFError:
        return fail("INPUT_INVALID", ui["eof"], reason_code="unexpected_eof")
    return 0
