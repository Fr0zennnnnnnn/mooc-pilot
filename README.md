![chaoxing-helper](docs/banner.svg)

[![tests](https://github.com/Fr0zennnnnnnn/chaoxing-helper/actions/workflows/tests.yml/badge.svg)](https://github.com/Fr0zennnnnnnn/chaoxing-helper/actions)
[![release](https://img.shields.io/github/v/release/Fr0zennnnnnnn/chaoxing-helper?color=6366f1)](https://github.com/Fr0zennnnnnnn/chaoxing-helper/releases/latest)
[![license](https://img.shields.io/github/license/Fr0zennnnnnnn/chaoxing-helper?color=22c55e)](LICENSE)
[![python](https://img.shields.io/badge/python-3.10%2B-3b82f6)](https://www.python.org/)
[![platform](https://img.shields.io/badge/platform-Windows-lightgrey)](#)

用大模型（通义千问 Qwen）自动完成超星学习通的章节作业与考试，并把每次做过的题沉淀成**本地题库 + 众包题库**——越用越快、越用越省 token。

## 目录

- [功能特性](#功能特性) · [快捷部署](#快捷部署推荐) · [仓库结构](#仓库结构) · [答题流程](#答题流程) · [脚本一览](#脚本一览) · [题库](#本地题库与众包题库) · [环境变量](#环境变量) · [常见问题](#常见问题与踩坑速查) · [隐私与安全](#隐私与安全)

## 功能特性

| | |
|---|---|
| 🎯 **多采样投票** | 同一题用不同温度并发采样 3 次，全票一致才标 `high`，有分歧标 `low` 不自动提交 |
| 🧑‍⚖️ **独立复核** | 再由「复核老师」调用检查是否看反题干、多选漏选，不同意就降级进待确认清单 |
| 📚 **课程资料 RAG** | 自动抓取本章节 PPT / 讲稿转文本，作答时把最相关的 top3 原文注入提示词 |
| 🗄️ **本地题库（默认开）** | 同题下次直接命中，不再调模型；选项乱序也能命中；支持导出 JSONL / CSV / Markdown |
| 🌐 **众包题库（默认开）** | 匿名上传题目结构并从社区拉取增量，用的人越多命中率越高 |
| 📝 **考试全流程** | 常驻浏览器驱动、滑块验证码自动通过、整卷预览页填涂 + 服务端回读校验 |
| 🛡️ **提交前规则检查** | 解析 `addTimes` / `limitWorkSubmitTimes`，超过限制直接拒绝提交 |
| ⚡ **微课任务点补全** | 补刷 `chaoxing.exe` 会跳过的 microCourse 任务点 |

## 快捷部署（推荐）

到 [Releases](https://github.com/Fr0zennnnnnnn/chaoxing-helper/releases/latest) 下载 `chaoxing-helper-v1.0.0.zip`，解压后：

1. 双击 **`一键部署.bat`** —— 自动建 `.venv`、装依赖、生成 `src\config.ini` 和空 `src\apikey.txt`
2. 编辑 `src\config.ini` 填**你自己的**学习通手机号和密码；编辑 `src\apikey.txt` 粘贴千问 API Key（一行）
3. 把第三方程序 `chaoxing.exe` 放进 `src\` 目录（不在仓库内，请自行获取）
4. 双击 **`开始刷课.bat`** 启动

> 需要提前安装 Python 3.10+ 并勾选 *Add python.exe to PATH*；浏览器使用系统自带 Edge。

<details>
<summary>或者手动 clone 部署</summary>

```powershell
git clone https://github.com/Fr0zennnnnnnn/chaoxing-helper.git
cd chaoxing-helper
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
copy src\config_template.ini src\config.ini    # 填账号密码
# 新建 src\apikey.txt 写入千问 API Key；把 chaoxing.exe 放进 src\
.venv\Scripts\python.exe src\launcher.py
```

</details>

## 仓库结构

```
chaoxing-helper/
├── 一键部署.bat            # 双击：创建 .venv + 安装依赖 + 初始化配置
├── 开始刷课.bat            # 双击：启动本地模型代理 + chaoxing.exe
├── requirements.txt
├── docs/
│   └── banner.svg
├── src/                    # 全部源码与运行时工作目录
│   ├── launcher.py         # 主入口
│   ├── vl_proxy.py         # 千问 OpenAI 兼容代理（多采样投票）
│   ├── answer_guard.py     # 投票共识 / 待确认清单 / 提交规则检查
│   ├── homework.py / homework_run.py   # 作业解析与作答主流程
│   ├── course_materials.py # 课程资料抓取与 RAG
│   ├── question_bank.py / bank_sync.py / bank_server.py / seed_bank.py  # 题库
│   ├── exam_*.py           # 考试全流程
│   ├── config_template.ini # 配置模板（复制为 config.ini）
│   └── ...                 # 其余辅助脚本
├── tests/
│   ├── test_answer_guard.py
│   └── test_question_bank.py
└── .github/workflows/tests.yml   # CI：push / PR 自动跑自测
```

> 你的 `config.ini`、`apikey.txt`、`cookies.txt`、`chaoxing.exe`、`题库.db` 等都放在 `src/`；`.gitignore` 已全部排除，不会误提交。

## 答题流程

```
题目 HTML ──▶ 本地题库命中？──是──▶ 直接返回答案（零模型调用）
                  │否
                  ▼
      课程资料 RAG 检索 + 结构守卫（反向词 / 多选单字母检查）
                  ▼
      3 次独立采样（不同温度）──▶ 投票（high / medium / low）
                  ▼
      独立复核（Verdict: agree / disagree）
                  ▼
      high/medium 入库本地题库 ──▶ 自动同步众包题库（可选）
                  ▼
      low 题写入 待确认题目.json / .md，不自动作答
```

## 脚本一览

| 脚本（`src/`） | 作用 |
|---|---|
| `launcher.py` | 一键启动：本地题库代理 `127.0.0.1:8765` + `chaoxing.exe -c config.ini` |
| `vl_proxy.py` | OpenAI 兼容代理，接 `chaoxing.exe` 发来的题目，调千问视觉/文本模型，含采样投票 |
| `answer_guard.py` | 投票共识 `consensus()`、待确认清单 `UncertainLedger`、提交规则检查 |
| `homework.py` | 解析作业页（题干/选项/乱序映射）、构造提交表单 |
| `homework_run.py` | 作业自动作答主流程：RAG + 采样 + 复核 + 题库存取 + 提交 |
| `answer_option_imgs.py` | 选项是图片的题：视觉模型识别后预计算答案 `option_lookup.json` |
| `course_materials.py` | 抓取课程 PPT/讲稿 → PDF 抽文 → `课程资料文本/`，供 RAG 检索 |
| `microcourse.py` | 补全微课（microCourse）任务点 |
| `fetch_works.py` | 按 `CX_COURSE` 抓取课程全部章节测验页面 |
| `mysubmit.py` | 旧版提交脚本（规则检查 + 提交记录） |
| `导出cookies.py` | 从本机 Edge/Chrome 导出超星 Cookie 到 `cookies.txt` |
| `question_bank.py` | 本地题库（SQLite）：查、存、统计、搜索、导出、导入 |
| `seed_bank.py` | 用历史已批改答卷给本地题库打底 |
| `bank_sync.py` | 众包题库同步客户端：`push` / `pull` / `status` |
| `bank_server.py` | 共享题库参考服务端（纯标准库 + SQLite） |
| `exam_live.py` / `exam_ctl.py` | 常驻 Playwright Edge 与命令行控制端 |
| `exam_slide_pass.py` | 滑块验证码自动通过（轮廓定位 + 模板匹配） |
| `exam_parse.py` | 解析整卷预览页 → `exam_questions.json` |
| `exam_solve.py` | 考试题自动作答 → `exam_answers.json` |

## 常用命令

以下命令默认先 `cd src`。

```powershell
# ---- 作业 ----
python homework_run.py solve  --html hw.html --ans hw_answers.json   # 作答（low 题进 待确认题目.md 并跳过）
python homework_run.py submit --html hw.html --ans hw_answers.json   # 规则检查 + 提交

# ---- 考试 ----
python exam_live.py          # 启动常驻浏览器（127.0.0.1:8799）
python exam_slide_pass.py    # 自动过滑块验证码
python exam_parse.py         # 解析整卷预览页 → exam_questions.json
python exam_solve.py         # 自动作答 → exam_answers.json
python exam_fill.py --fill   # 填涂并回读校验（含个人答案字典，未随仓库提供）

# ---- 题库 ----
python question_bank.py stats               # 题库规模 / 置信度 / 未同步数
python question_bank.py search 关键词        # 按题干搜索
python question_bank.py export out.md       # 支持 .jsonl / .csv / .md
python question_bank.py import in.jsonl
python seed_bank.py                         # 用历史已批改答卷打底

# ---- 众包服务端（自建可选）----
python bank_server.py --port 8788 --db bank_server.db
$env:CX_BANK_SERVER="http://127.0.0.1:8788"; python bank_sync.py push; python bank_sync.py pull
```

## 答题质量保障

**三件套（`answer_guard.py`）**

1. **多次采样投票**：同一题用不同温度（0.0 / 0.7 / 1.0）并发采样 3 次（耗时≈1 次调用）。全票一致 → `high`；过半数且 ≥2 票 → `medium`；有分歧 → `low`；采样失败会降级。
2. **低置信度待确认**：`low` 的题默认不自动作答（`skip`），写入 `待确认题目.json` 和 `待确认题目.md`；`CX_LOW_CONF_ACTION=best` 可改为按最高票作答。
3. **提交前规则检查**：`addTimes > limitWorkSubmitTimes` 时拒绝提交；每次提交写一行 `提交记录.jsonl`。

**v2 增强（`homework_run.py` 默认开启）**

- **课程资料 RAG**：解析章节 cards 的 PPT/讲稿 → `pypdf` 抽文 → 二元组重叠检索 top3 注入提示词；`CX_HW_MATERIALS=0` 关闭
- **结构守卫**：题干含「不属于 / 不正确 / 不包括 / 除外」等反向词时追加提示；多选题只吐 1 个字母时重采，仍只有 1 个则降为 `low`
- **独立复核**：temperature=0 再调一次模型扮演复核老师，不同意则降级为 `low`；`CX_HW_VERIFY=0` 或 `--no-verify` 关闭

**v3 考试流程**

- `exam_live.py` 常驻 headless Edge，外部通过 `POST http://127.0.0.1:8799/cmd` 发送 `goto/eval/html/screenshot/click/drag/wait`
- 选项乱序：`options[].label` 是页面显示字母，`options[].value` 才是提交值
- 填涂后必须回读服务端页面校验，防止防抖提交被吞
- 提前答完需等页面限时（如 30 分钟）结束后才能交卷

## 本地题库与众包题库

**本地题库**：`题库.db`（SQLite，位于 `src/`），默认开启，`CX_BANK=0` 关闭。

- **乱序安全**：`key = sha1(题型 + 归一化题干 + 排序后的选项文本)`，答案按「选项文本」存，命中时映射回当前页面的提交值
- **入库门槛**：只存 `high` / `medium`；同题不同答案时高置信度（或新答案被复核认可）才覆盖旧答案
- **近似匹配**：相似度 ≥0.93 且选项集合一致时也会命中（`CX_BANK_FUZZY=0` 关闭）

**众包题库**：`bank_sync.py`（客户端）+ `bank_server.py`（参考服务端）。

- **默认开启**，`CX_BANK_SHARE=0` 完全关闭；未配置服务地址时不发任何请求
- 做题前自动 `pull` 增量，做完自动 `push` 未上传的题；任何同步失败都被忽略，不影响答题
- 同一道题不同用户答案不同时，服务端按票数累加，`pull` 只下发票数最高的答案（≥2 票标 `high`，1 票标 `medium`）
- 客户端拉到的题标记 `pushed=1`，不会回传刷票
- 服务地址：`bank_sync.py` 的 `DEFAULT_SERVER` 或环境变量 `CX_BANK_SERVER`；公开部署前请自行加 HTTPS、`BANK_SERVER_TOKEN` 鉴权和网关限流

## 环境变量

| 变量 | 默认 | 说明 |
|---|---|---|
| `DASHSCOPE_API_KEY` | 空 | 千问 API Key；不设则读 `src/apikey.txt` |
| `CX_SAMPLE_N` | 3 | 每题独立采样次数（1~5），1 表示不交叉验证 |
| `CX_LOW_CONF_ACTION` | skip | 低置信度处理：`skip` 不返回答案 / `best` 返回最高票 |
| `CX_HW_MATERIALS` | 1 | 0 关闭课程资料 RAG |
| `CX_HW_VERIFY` | 1 | 0 关闭审题复核 |
| `CX_CLAZZ` / `CX_COURSE` / `CX_CPI` | 空 | 课程参数（`cxlib.py` / `fetch_works.py` 使用） |
| `CX_BANK` | 1 | 本地题库总开关 |
| `CX_BANK_PATH` | `题库.db` | 本地题库 SQLite 路径 |
| `CX_BANK_FUZZY` | 1 | 近似题干匹配开关 |
| `CX_BANK_SHARE` | 1 | 众包题库自动同步开关，0 关闭 |
| `CX_BANK_SERVER` / `CX_BANK_TOKEN` | 空 | 众包服务地址 / 鉴权 token |
| `CX_BANK_SHARE_COURSE` | 0 | 上传时是否附带课程名 |

## 常见问题与踩坑速查

- **选项乱序**：作业页 `randomOptions=true` 时页面字母只是序号，提交要看 `input value`；脚本已用 `map_display_to_value()` 处理
- **「章节任务点未达标」**：进入作业页必须带上 `isExpire` 返回的 `standardEnc`，否则会一直误报
- **多选题**：`input name=answercheck{qid}` 复选框 + 隐藏域 `answer{qid}` 存按字母排序的拼接值
- **提交地址**：优先取页面 `<form id="form1" action="addStudentWorkNewWeb?...">`，追加 `&ua=pc&formType=post&saveStatus=1&version=1`
- **考试预览页**：每题 `div.questionLi[data=qid]`，选项 `div.answerBg`（`span[data]` 为提交值），单选/判断/多选各有对应的 `onclick` 函数
- **防抖吞提交**：预览页选项变更后异步保存，填完必须重新拉取服务端页面回读校验
- **限时交卷**：服务端在进入考试一段时间内拒绝交卷，提前答完需等待倒计时
- **投票的边界**：多采样投票只能防随机波动，防不住模型稳定的知识细节误记，所以需要 RAG + 复核 + 题库兜底

## 自测

```powershell
python tests\test_answer_guard.py      # 投票 / 规则解析 / 待确认清单 / 代理投票分支
python tests\test_question_bank.py     # 题库乱序命中 / 判断题归一 / 冲突策略 / fuzzy / 导入导出 / 众包投票（35 项）
```

## 隐私与安全

本仓库只包含**通用源码**，以下个人或运行期内容已全部剔除（`.gitignore` 也已排除）：

- `apikey.txt`、`config.ini` / `_s_config.ini`、`cookies*.txt`
- `题库.db`、`exam_questions.json`、`exam_answers.json`、`exam_final_answers.json`、`hw_answers.json`、`cache*.json` 等答题与题库数据
- `exam_fill.py`（含个人考试答案）、`chaoxing.exe`（第三方程序）
- 所有抓取页面 `*.html`、截图、日志、调试脚本 `_*.py`、课程资料文本等

**题库与隐私**

- 本地题库默认开启（`CX_BANK=0` 关闭），数据只存在本机 `src/题库.db`
- 众包同步默认开启（`CX_BANK_SHARE=0` 关闭）：仅上传去标识化的题目结构——题型、题干、选项文本、答案文本、置信度，**不上传** qid、账号、Cookie、课程链接、来源标记；课程名默认不带（`CX_BANK_SHARE_COURSE=1` 才带）
- 服务地址未配置（`DEFAULT_SERVER` 与 `CX_BANK_SERVER` 都为空）时不会发起任何众包请求
- 仓库内不含任何真实密钥、账号或 Cookie；如果你自行改动后提交，请先确认 `.gitignore` 生效

## 免责声明

本项目仅供学习交流与个人自动化研究使用。请遵守超星平台用户协议及所在学校的学术规范，**切勿用于考试作弊**或其他违规用途；因使用本工具产生的一切后果由使用者自行承担。