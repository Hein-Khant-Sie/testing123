# 转学匹配终端 MVP · Transfer Matcher

在 VS Code 选择「打开文件夹」，打开整个 `Transfer_MVP`。使用右上角的「在终端运行 Python 文件」启动问答。

| 语言 | 启动文件 |
|---|---|
| 中文 | [run_transfer_mvp.py](run_transfer_mvp.py) |
| English | [run_transfer_mvp_en.py](run_transfer_mvp_en.py) |

项目使用 Python 3.9 或更新版本，可离线运行。测试工作簿与 ZIP 坐标表都已放在文件夹里。

从项目终端直接查看新版样例：

~~~text
python3 run_transfer_mvp.py --profile examples/mvp_planning.json
python3 run_transfer_mvp_en.py --profile examples/mvp_planning.json
~~~

运行方式、样例、ZIP 覆盖与测试见 [MVP 运行指南](docs/MVP.md)。

Open the whole `Transfer_MVP` folder in VS Code, then run [run_transfer_mvp_en.py](run_transfer_mvp_en.py) in the terminal for the English questionnaire. The included workbook contains synthetic test data.
