![mooc-pilot](https://gcore.jsdelivr.net/gh/Fr0zennnnnnnn/mooc-pilot@main/docs/banner.svg)

![tests](https://github.com/Fr0zennnnnnnn/mooc-pilot/actions/workflows/tests.yml/badge.svg)
![release](https://img.shields.io/github/v/release/Fr0zennnnnnnn/mooc-pilot)
![license](https://img.shields.io/github/license/Fr0zennnnnnnn/mooc-pilot)
![python](https://img.shields.io/badge/python-3.10%2B-blue)
![platform](https://img.shields.io/badge/platform-Windows-lightgrey)

超星学习通刷课、作业、考试辅助工具。接入大模型自动答题，支持多采样投票、复核、课程资料检索、本地题库和众包题库。提供免安装 Python 的 Windows 桌面版。

![界面预览](https://gcore.jsdelivr.net/gh/Fr0zennnnnnnn/mooc-pilot@main/docs/preview.png?v=20261219)

## 特性

- **多采样投票**：同一题用不同温度采样 3 次，全票一致才算高置信，有分歧不自动作答
- **独立复核**：再调一次模型检查是否看反题干、多选漏选，不通过就降级
- **课程资料检索**：抓取章节 PPT / 讲稿，作答时把相关原文注入提示词
- **本地题库**：做过的题下次直接命中不再调模型，选项乱序也能匹配
- **众包题库**：默认匿名上传题目结构并拉取社区增量，用的人越多命中率越高
- **考试辅助**：常驻浏览器控制、滑块验证码处理、填涂后回读校验
- **提交保护**：提交前检查次数限制，低置信度题目默认跳过并写入待确认清单

## 快速开始

### 桌面版（推荐）

1. 到 [Releases](https://github.com/Fr0zennnnnnnn/mooc-pilot/releases/latest) 下载 `mooc-pilot-v1.0.0-win64.zip` 并解压
2. 双击 `mooc-pilot.exe`，浏览器自动打开控制台
3. 填写学习通账号、密码、模型 API Key 并保存
4. 点击「开始刷课」

所有配置、题库和日志保存在程序旁的 `data\` 目录，卸载时删除文件夹即可。

### 命令行版（需 Python 3.10+）

```powershell
git clone https://github.com/Fr0zennnnnnnn/mooc-pilot.git
cd mooc-pilot
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
copy src\config_template.ini src\config.ini
# 填写 src\config.ini，写入 src\apikey.txt
.venv\Scripts\python.exe src\launcher.py
```

## 使用

桌面版界面说明：

| 区域 | 作用 |
|---|---|
| 基础配置 | 账号、API Key、课程 ID、倍速、并发数、自动提交、cookies 登录、众包开关 |
| 运行环境 | 检测内置刷课引擎、API Key 与账号配置 |
| 启动 | 开始 / 停止刷课，实时日志 |
| 本地题库 | 统计、搜索、导出 Markdown / JSONL |

众包题库默认开启，`CX_BANK_SHARE=0` 或在界面取消勾选即可关闭。只上传题型、题干、选项文本、答案文本和置信度，不上传 qid、账号、Cookie 或课程链接；未配置服务端地址时不会发出任何请求。

## 配置

常用环境变量：

| 变量 | 默认 | 说明 |
|---|---|---|
| `DASHSCOPE_API_KEY` | 空 | 大模型 API Key，未设置时读取 `apikey.txt` |
| `CX_API_URL` | 空 | 自定义 OpenAI 兼容接口地址（不填用默认兼容地址） |
| `CX_VL_MODEL` | 内置默认 | 视觉模型名 |
| `CX_TEXT_MODEL` | 内置默认 | 文本模型名 |
| `CX_SAMPLE_N` | 3 | 每题采样次数（1~5） |
| `CX_LOW_CONF_ACTION` | skip | 低置信度处理：`skip` 跳过 / `best` 取最高票 |
| `CX_HW_MATERIALS` | 1 | 0 关闭课程资料检索 |
| `CX_HW_VERIFY` | 1 | 0 关闭独立复核 |
| `CX_BANK` | 1 | 本地题库开关 |
| `CX_BANK_SHARE` | 1 | 众包题库同步开关 |
| `CX_BANK_SERVER` | 空 | 众包服务端地址 |

<details>
<summary>全部脚本与命令行用法</summary>

| 脚本（`src/`） | 作用 |
|---|---|
| `mooc_pilot.py` / `gui_server.py` | 桌面版入口与本地控制台 |
| `launcher.py` | 启动本地代理与内置刷课引擎 |
| `vl_proxy.py` | 大模型 OpenAI 兼容代理，含采样投票 |
| `answer_guard.py` | 投票共识、待确认清单、提交规则检查 |
| `homework.py` / `homework_run.py` | 作业解析与自动作答 |
| `course_materials.py` | 课程资料抓取与检索 |
| `question_bank.py` | 本地题库（SQLite） |
| `bank_sync.py` / `bank_server.py` | 众包题库客户端与服务端 |
| `fetch_works.py` | 按 `CX_COURSE` 抓取章节测验页面 |
| `exam_*.py` | 考试相关脚本 |
| `engine/` | 内置刷课引擎（源自 Samueli924/chaoxing，GPL-3.0） |

```powershell
# 以下命令在 src 目录执行
python homework_run.py solve  --html hw.html --ans hw_answers.json
python homework_run.py submit --html hw.html --ans hw_answers.json
python question_bank.py stats
python question_bank.py search 关键词
python question_bank.py export out.md
```

</details>

<details>
<summary>常见问题</summary>

- **提示章节任务点未达标**：进入作业页要带上 `isExpire` 返回的 `standardEnc`
- **选项乱序**：提交值以 `input value` 为准，脚本已用 `map_display_to_value()` 处理
- **限时交卷**：服务端在一段时间内拒绝交卷，提前答完需要等倒计时结束
- **多采样投票的局限**：只能防随机波动，防不住模型稳定的知识性错误，因此需要检索、复核和题库兜底

</details>

## 开发

```powershell
python tests\test_answer_guard.py
python tests\test_question_bank.py
# 重新打包桌面版：固定依赖 -- requirements.lock，打包配置 -- mooc-pilot.spec
powershell -ExecutionPolicy Bypass -File build_win.ps1
```

打包流程会自动校验产物（禁止夹带 `config.ini`、`apikey.txt`、cookies、`*.db`、日志或 `data/`），生成 `dist\SHA256SUMS`，并对解压后的发布包做干净目录冒烟测试。推送 `v*` 标签或手动触发 `release-integrity` workflow 时会重新构建、运行测试与 gitleaks 扫描、生成校验和并附加 GitHub 构建来源证明。

## 说明

- 仓库只包含通用源码，`config.ini`、`apikey.txt`、`cookies.txt`、`题库.db`、答题记录、抓取页面等均已被 `.gitignore` 排除
- 刷课引擎位于 `engine/`，基于开源项目 [Samueli924/chaoxing](https://github.com/Samueli924/chaoxing)（GPL-3.0）并做了打包适配，遵循 GPL-3.0 协议，详见 `engine/LICENSE`
- 本项目仅供学习交流与个人自动化研究使用，请遵守超星平台用户协议及所在学校的相关规定