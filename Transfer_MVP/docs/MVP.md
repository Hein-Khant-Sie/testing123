# 转学匹配终端 MVP

需要 Python 3.9+。程序在终端离线运行，工作簿中的申请要求、费用和专业组合均用于合成数据测试。

## 运行

在 VS Code 打开 `Transfer_MVP` 文件夹，选中根目录的 `run_transfer_mvp.py`（中文）或 `run_transfer_mvp_en.py`（英文），使用「在终端运行 Python 文件」。也可以在项目终端运行：

~~~text
python3 run_transfer_mvp.py
python3 run_transfer_mvp_en.py
~~~

| 文件或目录 | 用途 |
|---|---|
| `run_transfer_mvp.py` | 当前 MVP 问答入口，默认中文。 |
| `run_transfer_mvp_en.py` | 当前 MVP 问答入口，默认英文。 |
| `examples/mvp_planning.json` | 当前 MVP 的演示答案。 |
| `synthetic_transfer_test_data.xlsx` | 学校和专业配对的合成工作簿。 |
| `data/` | 离线 ZIP 坐标表及来源。 |

用样例直接查看结果，或接着编辑样例：

~~~text
python3 run_transfer_mvp.py --profile examples/mvp_planning.json
python3 run_transfer_mvp.py --profile examples/mvp_planning.json --interactive
~~~

样例含 1 个主要推荐、6 个转学规划、8 个待核实和 135 个排除的候选。候选详情可以按 ID 查看。比如选择 `S02-P01` 的「转学规划」，可以看到当前 GPA 2.60、记录门槛 2.70，相差 0.10。通过「核实一个候选的学分／课程」可对指定候选补充记录。问卷回车保留当前值，`?` 表示未知，分类选择的 `0` 表示都可以。课程确认中的 `0` 表示用户确认没有已修的对应课程。

适配分衡量已知偏好，覆盖率说明多少偏好可以检查。转学规划展示已知的学术差距，申请和修课前仍需核对目标年度的真实要求。

## 本地 JSON

~~~text
python3 run_transfer_mvp.py --catalog
python3 run_transfer_mvp.py --profile examples/mvp_planning.json --json
python3 run_transfer_mvp.py --zip-audit
~~~

输入使用 `schema_version`（`transfer-mvp/1.0`）和 `profile`。用户选择的值来自 `--catalog`。

| 字段 | 输入 |
|---|---|
| `application_year`、`gpa` | 四位整数年份、0–4 数值。未知用 `null`。CLI 默认年份为 2027。 |
| `major_strategy`、`interest_ids` | `decided`、`comparing` 或 `exploring`。兴趣 ID 列表只用于探索分支。 |
| `major`、`region`、`delivery` | 包含 `state`、有序 `values` 和 `required`。状态为 `selected`、`unknown` 或 `any`。后两者使用空列表和 `required: false`。 |
| `origin_zip`、`distance` | 五位 ZIP 字符串或 `null`。距离选项使用 `enabled` 与可选的正数 `range_miles`，默认 25 英里。 |
| `residency`、`budget` | `in_state`、`out_of_state` 或 `unknown`。预算包含可选的 `ideal_usd`、`soft_limit_usd`、`hard_cap_usd`。 |
| `weights` | `major`、`tuition`、`geography`、`delivery` 的相对权重，默认 40、30、20、10。 |
| `academic_evidence` | 候选确认列表。每项含 `program_id`、`application_year` 及可选 `confirmed_entry_credits` 与 `confirmed_completed_prerequisites`。 |

输出包含版本、合成标识、状态、四组计数、参与评分的归一化权重、全部候选与数据警告。候选组值为 `recommended`、`planning`、`pending` 或 `excluded`。`fit_score` 范围为 0–100，`coverage` 范围为 0–1，未知为 `null`。`academic_gaps` 提供已知的 GPA、学分差额或缺少的课程代码。候选提供检查、分项分、年学费与校区距离的原因和来源。JSON 不含起点 ZIP、用户坐标或本机路径。

同样的本地函数入口是 `get_catalog(dataset)`、`match(request, dataset, resolver)` 和 `explain(result, program_id, topic, locale)`。

## ZIP 覆盖与验收

离线距离优先使用 2020 Census ZCTA Gazetteer 的代表点。Census 表缺少某个 ZIP 时，再查 [校方核实的邮编坐标](../data/institutional_zip_points.json)。两份表都查不到时，结果保留距离未知。距离按代表点之间的球面直线计算。 [Census 发布页](https://www.census.gov/geographies/reference-files/time-series/geo/gazetteer-files.2020.html)

[覆盖报告](../outputs/mvp_zip_coverage.json) 记录了 15 所学校的坐标来源，其中 14 所来自 Census，University at Buffalo 的 `14260` 使用校方公布的 North Campus Flint Entrance 坐标 `43.001, -78.790`。终端的「距校区」详情和 JSON 均注明该代表点的来源。 [UB 北校区导航](https://www.buffalo.edu/admissions/visit.to-north-campus.html) · [UB 校区邮编](https://www.buffalo.edu/administrative-services/campus-mail/campus-addresses-and-zip-codes.html)

导入新版资料后，可重新生成报告。报告以 `Schools` 中的学校 ID 为分母，包括暂时没有专业记录的学校。不同学校共用 ZIP 时各计一所，`review.unmapped_zip_codes` 中按 ZIP 汇总受影响的学校 ID。ZIP 空白和格式无效分别列出，便于先修正原始资料。报告同时记录输入文件和坐标数据的版本。

~~~text
python3 run_transfer_mvp.py --data expanded_workbook.xlsx --zip-audit
~~~

覆盖率衡量学校是否有可用的代表坐标。将来如果一所学校有多个校区且专业分布在不同地点，需要记录专业与校区的关系，再按校区核对距离。

~~~text
python3 -m unittest discover -s tests -v
~~~
