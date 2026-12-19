![mooc-pilot](docs/banner.svg)

![tests](https://github.com/Fr0zennnnnnnn/mooc-pilot/actions/workflows/tests.yml/badge.svg)
![license](https://img.shields.io/github/license/Fr0zennnnnnnn/mooc-pilot)
![python](https://img.shields.io/badge/python-3.10%2B-blue)

配合 `chaoxing.exe` 使用的超星学习通作业、考试辅助脚本。通过本地代理调用通义千问（Qwen）完成答题，并提供本地题库和可选的众包题库同步。

## 目录

- [功能特性](#功能特性)
- [部署](#部署)
- [仓库结构](#仓库结构)
- [脚本一览](#脚本一览)
- [常用命令](#常用命令)
- [答题流程与质量保障](#答题流程与质量保障)
- [题库](#题库)
- [环境变量](#环境变量)
- [常见问题](#常见问题)
- [自测](#自测)
- [说明](#说明)

## 功能特性

- 多采样投票：同一题以不同温度并发采样 3 次，全票一致记为 `high`，有分歧记为 `low`
- 独立复核：再调用一次模型检查是否看反题干、多选漏选，不通过则降级
- 课程资料检索：抓取本章节 PPT / 讲稿转为文本，作答时把相关片段注入提示词
- 本地题库：同题再次出现时直接命中，不调用模型；选项乱序也能匹配；支持 JSONL / CSV / Markdown 导出
- 众包题库（默认开启，可关闭）：匿名上传题目结构并拉取增量
- 考试辅助：常驻浏览器控制、滑块验证码处理、整卷预览页填涂与服务端回读校验
- 提交前规则检查：解析 `addTimes` / `limitWorkSubmitTimes`，超过限制时拒绝提交
- 微课任务点补全：补刷 `chaoxing.exe` 跳过的 microCourse 任务点

## 部署

### 方式一：桌面版（推荐，无需装 Python）

从 [Releases](https://github.com/Fr0zennnnnnnn/mooc-pilot/releases/latest) 下载 `mooc-pilot-v1.0.0-win64.zip`，解压后双击 `mooc-pilot.exe`，浏览器会自动打开控制台：

1. 在「基础配置」填入学习通手机号、密码、通义千问 API Key，点击保存
2. 把自己的 `chaoxing.exe` 路径填入「运行环境」并点击导入（会复制到程序旁边的 `data\` 目录）
3. 点击「开始刷课」，下方日志窗口实时显示运行情况；停止按钮可随时结束

配置、题库、日志都保存在 `data\` 目录，卸载时直接删除整个文件夹即可。

### 方式二：脚本部署（需 Python 3.10+）

从 [Releases](https://github.com/Fr0zennnnnnnn/mooc-pilot/releases/latest) 下载 `mooc-pilot-v1.0.0.zip`，解压后：

1. 双击 `一键部署.bat`，会自动创建 `.venv`、安装依赖，并生成 `src\config.ini` 和空的 `src\apikey.txt`
2. 编辑 `src\config.ini`，填写学习通手机号和密码；编辑 `src\apikey.txt`，粘贴千问 API Key（一行）
3. 把 `chaoxing.exe` 放进 `src\` 目录（仓库不包含该程序）
4. 双击 `开始刷课.bat` 启动

需要本机已安装 Python 3.10 及以上版本并勾选 Add python.exe to PATH，浏览器使用系统自带的 Edge。

<details>
<summary>手动 clone 部署</summary>

```powershell
git clone https://github.com/Fr0zennnnnnnn/mooc-pilot.git
cd mooc-pilot
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
copy src\config_template.ini src\config.ini
# 填写 src\config.ini 的账号密码，新建 src\apikey.txt 写入千问 API Key，把 chaoxing.exe 放进 src\
.venv\Scripts\python.exe src\launcher.py
```

</details>

## 仓库结构

```
mooc-pilot/
├── 一键部署.bat              创建 .venv、安装依赖、初始化配置
├── 开始刷课.bat              启动本地模型代理与 chaoxing.exe
├── requirements.txt
├── docs/
│   └── banner.svg
├── src/                      源码与运行时文件目录
│   ├── launcher.py           主入口
│   ├── vl_proxy.py           千问 OpenAI 兼容代理（多采样投票）
│   ├── answer_guard.py       投票共识 / 待确认清单 / 提交规则检查
│   ├── homework.py           作业页解析与表单构造
│   ├── homework_run.py       作业作答主流程
│   ├── course_materials.py   课程资料抓取与检索
│   ├── question_bank.py      本地题库
│   ├── bank_sync.py          众包题库客户端
│   ├── bank_server.py        众包题库服务端
│   ├── seed_bank.py          题库初始化
│   ├── exam_*.py             考试相关脚本
│   └── config_template.ini   配置模板
├── tests/
│   ├── test_answer_guard.py
│   └── test_question_bank.py
└── .github/workflows/tests.yml
```

`config.ini`、`apikey.txt`、`cookies.txt`、`chaoxing.exe`、`题库.db` 等文件放在 `src/` 下，`.gitignore` 已排除这些文件。

## 脚本一览

| 脚本（`src/`） | 作用 |
|---|---|
| `launcher.py` | 启动本地题库代理 `127.0.0.1:8765` 和 `chaoxing.exe -c config.ini` |
| `vl_proxy.py` | 接收 `chaoxing.exe` 发来的题目，调用千问视觉/文本模型，包含采样投票 |
| `answer_guard.py` | 投票共识 `consensus()`、待确认清单 `UncertainLedger`、提交规则检查 |
| `homework.py` | 解析作业页（题干、选项、乱序映射），构造提交表单 |
| `homework_run.py` | 作业自动作答：检索、采样、复核、题库读写、提交 |
| `answer_option_imgs.py` | 选项为图片时调用视觉模型识别，生成 `option_lookup.json` |
| `course_materials.py` | 抓取课程 PPT/讲稿并抽取文本到 `课程资料文本/` |
| `microcourse.py` | 补全 microCourse 任务点 |
| `fetch_works.py` | 按 `CX_COURSE` 抓取课程全部章节测验页面 |
| `mysubmit.py` | 旧版提交脚本（规则检查 + 提交记录） |
| `导出cookies.py` | 从本机 Edge/Chrome 导出超星 Cookie 到 `cookies.txt` |
| `question_bank.py` | 本地题库（SQLite）：查询、写入、统计、搜索、导出、导入 |
| `seed_bank.py` | 用历史已批改答卷初始化题库 |
| `bank_sync.py` | 众包题库同步客户端 |
| `bank_server.py` | 共享题库参考服务端（标准库 + SQLite） |
| `exam_live.py` / `exam_ctl.py` | 常驻 Playwright Edge 与命令行控制端 |
| `exam_slide_pass.py` | 滑块验证码自动通过 |
| `exam_parse.py` | 解析整卷预览页，生成 `exam_questions.json` |
| `exam_solve.py` | 考试题自动作答，生成 `exam_answers.json` |

## 常用命令

以下命令默认先进入 `src` 目录。

```powershell
# 作业
python homework_run.py solve  --html hw.html --ans hw_answers.json
python homework_run.py submit --html hw.html --ans hw_answers.json

# 考试
python exam_live.py
python exam_slide_pass.py
python exam_parse.py
python exam_solve.py
python exam_fill.py --fill   # 填涂并回读校验，exam_fill.py 含个人答案，未随仓库提供

# 题库
python question_bank.py stats
python question_bank.py search 关键词
python question_bank.py export out.md
python question_bank.py import in.jsonl
python seed_bank.py

# 众包服务端（可选）
python bank_server.py --port 8788 --db bank_server.db
$env:CX_BANK_SERVER="http://127.0.0.1:8788"; python bank_sync.py push; python bank_sync.py pull
```

## 答题流程与质量保障

```
题目 HTML -> 本地题库命中？ --是--> 直接返回答案
                |否
                v
      课程资料检索 + 结构守卫（反向词 / 多选单字母检查）
                v
      3 次独立采样（不同温度）-> 投票（high / medium / low）
                v
      独立复核（agree / disagree）
                v
      high/medium 写入本地题库 -> 同步众包题库（可选）
                v
      low 题写入 待确认题目.json / .md，不自动作答
```

**投票与守卫（`answer_guard.py`）**

- 同一题使用不同温度（0.0 / 0.7 / 1.0）并发采样 3 次。全票一致为 `high`；过半数且至少 2 票为 `medium`；有分歧为 `low`
- `low` 的题默认跳过（`skip`），写入 `待确认题目.json` 和 `待确认题目.md`；设置 `CX_LOW_CONF_ACTION=best` 可按最高票作答
- `addTimes > limitWorkSubmitTimes` 时拒绝提交，每次提交向 `提交记录.jsonl` 追加一行
- 题干含“不属于 / 不正确 / 不包括 / 除外”等反向词时追加提示；多选题只输出 1 个字母时重新采样，仍是 1 个则降为 `low`
- 复核：temperature=0 再次调用模型检查答案，不同意则降级为 `low`，可用 `CX_HW_VERIFY=0` 或 `--no-verify` 关闭
- 课程资料检索：解析章节 cards 中的 PPT/讲稿，用 `pypdf` 抽文，按二元组重叠检索 top3 注入提示词，可用 `CX_HW_MATERIALS=0` 关闭

**考试流程**

- `exam_live.py` 启动常驻 headless Edge，通过 `POST http://127.0.0.1:8799/cmd` 发送 `goto/eval/html/screenshot/click/drag/wait`
- 选项乱序：`options[].label` 是页面显示字母，`options[].value` 是提交值
- 填涂后必须回读服务端页面校验，避免防抖导致提交丢失
- 提前答完需等页面限时结束后才能交卷

## 题库

**本地题库**：`题库.db`（SQLite，位于 `src/`），默认开启，`CX_BANK=0` 关闭。

- 键值：`sha1(题型 + 归一化题干 + 排序后的选项文本)`，答案按选项文本保存，命中时映射回当前页面的提交值
- 只保存 `high` / `medium`；同题出现不同答案时，高置信度或复核通过的新答案才会覆盖旧答案
- 相似度不低于 0.93 且选项集合一致时也会命中，`CX_BANK_FUZZY=0` 关闭

**众包题库**：`bank_sync.py`（客户端）与 `bank_server.py`（参考服务端）。

- 默认开启，`CX_BANK_SHARE=0` 关闭；未配置服务地址时不发送任何请求
- 做题前自动 `pull` 增量，做完自动 `push` 未上传的题，同步失败会被忽略，不影响答题
- 同一题答案不同时按票数累加，`pull` 只返回票数最高的答案（2 票及以上为 `high`，1 票为 `medium`）
- 客户端拉取到的题标记 `pushed=1`，不会回传
- 服务地址通过 `bank_sync.py` 的 `DEFAULT_SERVER` 或环境变量 `CX_BANK_SERVER` 配置；公开部署前请自行加 HTTPS、`BANK_SERVER_TOKEN` 鉴权和限流

## 环境变量

| 变量 | 默认 | 说明 |
|---|---|---|
| `DASHSCOPE_API_KEY` | 空 | 千问 API Key，未设置时读取 `src/apikey.txt` |
| `CX_SAMPLE_N` | 3 | 每题采样次数（1~5） |
| `CX_LOW_CONF_ACTION` | skip | 低置信度处理：`skip` 不返回答案，`best` 返回最高票 |
| `CX_HW_MATERIALS` | 1 | 设为 0 关闭课程资料检索 |
| `CX_HW_VERIFY` | 1 | 设为 0 关闭复核 |
| `CX_CLAZZ` / `CX_COURSE` / `CX_CPI` | 空 | 课程参数（`cxlib.py` / `fetch_works.py` 使用） |
| `CX_BANK` | 1 | 本地题库开关 |
| `CX_BANK_PATH` | `题库.db` | 本地题库路径 |
| `CX_BANK_FUZZY` | 1 | 近似题干匹配开关 |
| `CX_BANK_SHARE` | 1 | 众包题库自动同步开关 |
| `CX_BANK_SERVER` / `CX_BANK_TOKEN` | 空 | 众包服务地址 / 鉴权 token |
| `CX_BANK_SHARE_COURSE` | 0 | 上传时是否附带课程名 |

## 常见问题

- 选项乱序：作业页 `randomOptions=true` 时，页面字母只是序号，提交值在 `input value` 中，脚本用 `map_display_to_value()` 处理
- 提示“章节任务点未达标”：进入作业页要带上 `isExpire` 返回的 `standardEnc`
- 多选题：`input name=answercheck{qid}` 为复选框，隐藏域 `answer{qid}` 保存按字母排序的拼接值
- 提交地址：优先取页面 `<form id="form1" action="addStudentWorkNewWeb?...">`，追加 `&ua=pc&formType=post&saveStatus=1&version=1`
- 考试预览页：每题 `div.questionLi[data=qid]`，选项 `div.answerBg`（`span[data]` 为提交值），单选、判断、多选分别对应不同的 `onclick` 函数
- 限时交卷：服务端在一段时间内拒绝交卷，提前答完需等待倒计时
- 多采样投票只能降低随机波动，无法避免模型稳定的知识性错误，因此配合课程资料检索、复核和题库兜底

## 自测

```powershell
python tests\test_answer_guard.py
python tests\test_question_bank.py
```

## 说明

- 仓库只包含通用源码，以下内容已移除并被 `.gitignore` 排除：`apikey.txt`、`config.ini`、`cookies*.txt`、`题库.db`、`exam_questions.json`、`exam_answers.json`、`hw_answers.json`、`cache*.json`、`exam_fill.py`、`chaoxing.exe`、抓取的页面、截图、日志和课程资料文本等
- 本地题库数据只保存在本机 `src/题库.db`
- 众包同步只上传题型、题干、选项文本、答案文本和置信度，不上传 qid、账号、Cookie、课程链接和来源标记；课程名默认不上传（`CX_BANK_SHARE_COURSE=1` 才附带）
- 仓库不包含任何真实密钥、账号或 Cookie

本项目仅供学习交流与个人自动化研究使用，请遵守超星平台用户协议及所在学校的相关规定。