# 超星刷课 / 作业辅助（本地工作目录）

主程序：`launcher.py` → 启动 `vl_proxy.py`（本地题库代理，127.0.0.1:8765）→ 调 `chaoxing.exe -c config.ini`。
作业提交：`fetch_works.py` / `mysubmit.py`；选项是图片的题：`answer_option_imgs.py`。

## 答题质量三件套（answer_guard.py）

之前一次性让模型作答后直接提交，76 题错 2 题。现在把三道防线做进了脚本：

1. **多次采样投票**（`vl_proxy.py` / `answer_option_imgs.py`）
   同一题用不同温度（0.0 / 0.7 / 1.0）并发独立采样 3 次（耗时≈1 次调用），交给 `answer_guard.consensus()` 投票：
   - 全票一致 → `high`
   - 过半数且 ≥2 票 → `medium`
   - 出现分歧 → `low`
   每次采样失败会降级（high→medium；只剩 1 个样本→low）。

2. **低置信度题进待确认清单**
   置信度为 `low` 的题不自动作答（默认策略 `skip`：代理返回空答案，程序不会把它当已答），
   同时写入 `待确认题目.json` 与可读的 `待确认题目.md`（题干、选项、票型、一致率），人工确认后再处理。
   想让它"仍按最高票作答"可设 `CX_LOW_CONF_ACTION=best`。

3. **提交前规则检查 + 提交记录**（`mysubmit.py`）
   提交前解析页面隐藏域 `addTimes` / `limitWorkSubmitTimes`，当 `addTimes > limitWorkSubmitTimes` 时拒绝提交
   （抛异常并提示；确需提交传 `force=True`）。每次提交写一行 `提交记录.jsonl`（时间、URL、HTTP 码、规则快照）。
   同时提交地址优先用页面表单自己的 `action`（`addStudentWorkNewWeb?...`），不再写死旧入口。

## 微课任务点（microcourse.py）

`chaoxing.exe` 只支持 video/document，遇到 microCourse 会报 `Unknown card type` 跳过，任务点刷不满时作业/考试会被“章节任务点未达标”拦住。
网页端微课 iframe 会把完成接口 `GET /mooc-ans/job/microCourse?jobid=..&knowledgeid=..&courseid=..&clazzid=..&jtoken=..&checkMicroTopic=true&microTopicId=` 作为 `joburl` 传进去，页面翻到 80% 时请求它。`microcourse.py` 直接从章节 cards 页面解析 `mArg.attachments`（type=microCourse）里的 jobid/jtoken 调该接口：

```
python microcourse.py --cards _s_cards_<pid>.html [更多cards页面...]   # 加 --dry 只看 URL 不提交
```

返回 `{"msg":"添加考核点成功","status":true}` 即完成；课程页 `已完成任务点` 会变成 10/10。

## 作业（doHomeWorkNew）自动作答/提交（homework.py + homework_run.py）

```
python homework_run.py solve  --html hw_page.html --ans hw_answers.json   # 3 采样投票；low 题进 待确认题目.json/md 且跳过
python homework_run.py submit --html hw_page.html --ans hw_answers.json   # 规则检查 + POST 表单 + 写 提交记录.jsonl
```

- 进入作业页必须带 `isExpire` 返回的 `standardEnc`（不带会一直提示“章节任务点未达标”，不是真没达标）。
- 作业页 `randomOptions=true` 时**选项被打乱**：页面显示字母 A/B/C/D 只是序号，`input value` 才是提交用答案字母；`homework.py` 的 `map_display_to_value()` 已处理，模型按显示字母作答后映射回 value。
- 单选的 input `name=answer{qid}`；多选是 `answercheck{qid}` 复选框 + 隐藏域 `answer{qid}` 存拼接字母（按字母排序）。
- 提交地址是页面 `<form id="form1" action="addStudentWorkNewWeb?...">`（相对 `/mooc-ans/work/`），后面要拼 `&ua=pc&formType=post&saveStatus=1&version=1`。
- 批改详情页：作业列表里“查看”的链接 = `/mooc-ans/work/selectWorkQuestionYiPiYue?...&evaluation=0&openc=...`，逐题看 `我的答案` / `得分`。

实测（形势与政策作业 30 题）：提交 86 分，26/30 正确。2 道 low 题经官方原文确认后均答对；4 道错题全是 high/medium 置信度（3 采样一致）——投票只能防随机波动，防不住模型稳定的知识细节误记，想再提正确率需要给模型喂教材/PPT 原文（检索增强）。

### v2 优化：课程资料检索增强 + 结构守卫 + 复核

对着 4 道错题复盘后加的三层（`homework_run.py` 已默认开启）：

1. **课程资料 RAG（`course_materials.py`）**
   - 从章节 cards 的 `mArg.attachments`（type=document）拿 objectid → `GET /ananas/status/{objectid}` 拿预览 `pdf` 地址 → 下载到 `_course_pdf/` → `pypdf` 抽每页文字（无 PDF 时退化为下载原 pptx 用 zipfile 抽 `<a:t>` 文本）→ 存 `课程资料文本/<objectid>__<文件名>.txt`。
   - 作答时用字符二元组重叠检索出 top3 原文页塞进提示词：“参考原文（来自本课程 PPT/讲稿；与你的记忆冲突时以此原文为准）”。
   - 依赖：`pip install pypdf`。命令：`python course_materials.py --cards _s_cards_<pid>.html ...`
   - 实测：单选12 原句“必须将普惠共享作为‘人工智能+’的基本要求 让AI从‘高配选项’变成‘基础设施’”出自专题三 PPT 第32页，回测 v2 由错变对。
2. **结构守卫**
   - 题干含 不属于/不正确/不是/错误/不包括/除外 等反向词 → 提示词追加“先列符合正面表述的，再取补集”。
   - 多选题某次采样只给 1 个字母 → 加提醒重采一次；最终答案仍只有 1 字母 → 置信度降 `low` 进待确认（回测多选8 被拦下，不再盲交）。
3. **复核（verify）**：每题再用 1 次独立调用扮演“审题复核老师”（temperature=0，带参考原文），逐项核对是否看反题干/多选漏选多选；`Verdict=disagree` → 置信度降 `low`，复核建议答案写进 `待确认题目.json`。

开关：`CX_HW_MATERIALS=0` 关 RAG、`CX_HW_VERIFY=0` 或 `--no-verify` 关复核。

已知局限：单选2（理想信念 vs 使命担当）课程 PPT 里没有原句，且网上存在 2023 年旧文章的同句式表述，模型与联网搜索都仍答“理想信念”；这类题只能靠考后对分或人工核对最新权威原文。

### v3 扩展：期末考试全流程（整卷预览页作答）

考试和作业不同：进入后开始计时、`forbidMultiterminal=1`（多端登录会被强收），所以用常驻浏览器 + 本地 HTTP 驱动：

| 脚本 | 作用 |
|---|---|
| `exam_live.py` | 常驻 Playwright Edge（headless）进程，监听 `127.0.0.1:8799`，`POST /cmd` 支持 `goto/eval/html/screenshot/click/drag/wait` |
| `exam_ctl.py` | 命令行客户端：`eval '<js>'` / `eval @file.js` / `html` / `shot` / `click` / `drag` / `wait` |
| `exam_slide_pass.py` | 登录后的滑块验证码自动过：缺口轮廓定位 + 模板匹配算拖动距离，3 秒内完成 |
| `exam_parse.py` | 解析“整卷预览”页 → `exam_questions.json`（80 题；`options[].label` 是显示字母、`options[].value` 是提交值，`randomOptions=true` 选项乱序） |
| `exam_solve.py` | 调 `homework_run.solve_all(parsed, verify=True)` 自动跑一遍 → `exam_answers.json` |
| `exam_fill.py`（含个人考试答案，未随仓库提供） | 人工核对后的最终答案（`MINE`，按显示字母写）→ 映射成提交值 → 逐题点击选项并调用页面自带 `submitForm(true)` 临时保存 → 回读校验 |

踩坑记录（都是考试特有）：

- **预览页作答**：每题 `div.questionLi[data=qid]`，选项 `div.answerBg`（`span[data]` 是提交值），单选/判断 `onclick="saveSingleSelect(this,qid)"`、多选 `onclick="clickSaveMultiSelect(this,qid)"`（500ms 防抖）。点完 DOM 立即变，但服务端落库靠异步 `POST /exam-ans/exam/test/preview-save`，每次只带当前题参数。
- **必须回读服务端**：本地输入框 80 题全对，`fetch(location.href)` 重新拉预览页却发现最后一道多选是空的（它的防抖提交被前一次的 `submitOnce` 吞了）。补一次“取消再重选”触发页面自身提交才落库。校验公式：重新 fetch 当前页 → 正则抓 `id="answer<qid>"[^>]*value="([^"]*)"` → 与最终答案集合比对。
- **限时提交**：隐藏域 `#submitLimitTime=30`，服务端在进入考试 30 分钟内会拒绝交卷（`限时提交：考试30分钟内不允许提交考试`）。提前答完要等满 30 分钟（看 `#timer` 倒计时，剩余 ≤ 90′）再交。
- **交卷**：`a.completeBtn[onclick="finalSubmit();"]` 弹 `#submitConfirmPop`，`.confirm` 的 onclick 是 `finalSubmit(1)` → `submitForm(false)` → `finalSubmitTest`。成功会 `toast 提交成功` 并 `jumpExamLook()` 到成绩页（本次 99.0/100）。页面还挂着“开始重考”，但教师设置“取最后一次成绩”，**别点**。
- **语料/联网核对**：课程资料 PPT 抽文覆盖大部分题；经济数据、生态环境法典、服务业/AI 驱动等题需联网检索原文；判断题里“多选题选项被拆成单选”的情况看 `qtype` 与 `options` 即可识别。

## 本地题库与众包题库（question_bank.py / bank_sync.py / bank_server.py）

把“做过的题”沉淀成可检索、可导出、可共享的题库：同题下次直接命中，**不再调模型**（省 token）。

**默认开启，可关**：`CX_BANK=0` 关闭（做题流程里不查也不存）。接入点只有一个：`homework_run.solve_all(parsed, verify=None, use_bank=None, source='', course='')`
（`homework_run.py` 的 `main` 也有 `--no-bank` / `--bank-only`（只预览命中率、不调模型）/ `--source`；`exam_solve.py` 已传入 `source='exam'`）。
做题顺序：题库命中（exact → 相似题干 fuzzy）→ 未命中才走 RAG + 3 采样 + 复核 → 置信度 high/medium 的答案自动入库。

**key 怎么保证选项乱序也能命中**：`key = sha1(题型 + 归一化题干 + 排序后的选项文本)`；答案按「选项文本」存，命中时再映射回当前页面的提交值 value。判断题 对/正确/√ 归一成「对」、错/错误/× 归一成「错」。
**入库门槛**：只存 `high/medium`；冲突时高置信度（或新答案被复核认可）才覆盖旧答案，同级保留旧答案并记 `conflict_count`。

| 文件 | 作用 |
|---|---|
| `question_bank.py` | 本地题库（SQLite，默认 `题库.db`）。`lookup(q)` / `record(q, values, confidence, verified, course, source)` / `stats` / `search` / `export`(jsonl/csv/md) / `import` / `clear --yes` |
| `seed_bank.py` | 用历史已批改答卷给题库打底：`exam_questions.json + exam_final_answers.json`（80 条）+ `_md_homework_all.json`（选择/判断/多选，已批改的） |
| `bank_sync.py` | 众包同步客户端：`push`（只传未上传的）/ `pull`（增量合并）/ `status`。**默认开启**（`CX_BANK_SHARE=0` 关闭） |
| `bank_server.py` | 共享题库参考服务端（纯标准库，SQLite）。`POST /api/bank/contribute` 按答案票数累加；`GET /api/bank/pull?since=`；`GET /api/bank/stats`；`/health` |
| `test_question_bank.py` | 自测（不联网、不调模型；在临时目录和本地端口 8791 上跑） |

```powershell
python question_bank.py stats                    # 题库规模/置信度/未同步数
python question_bank.py search 西安事变          # 按题干关键词查（会显示答案与命中次数）
python question_bank.py export 题库导出.md       # 后缀 .jsonl / .csv / .md
python question_bank.py import 别处题库.jsonl
python seed_bank.py                              # 把已有历史答卷导入种子

# 开源后的众包题库（默认开启；发布前把服务地址填进 bank_sync.py 的 DEFAULT_SERVER，或让用户设 CX_BANK_SERVER）
python bank_server.py --port 8788 --db bank_server.db
$env:CX_BANK_SERVER="http://127.0.0.1:8788"; python bank_sync.py push
python bank_sync.py pull
# 做题流程里自动 pull/push 默认就开（CX_BANK_SHARE=0 关闭），失败自动忽略，不影响作答
```

**众包题库用途（为什么默认开启）**：你每做一道新题，客户端会把这题的题型、题干、选项文本、答案文本和置信度匿名上传到共享题库；下次（或别人）遇到同一道题时直接命中、不再调模型。**用的人越多，社区题库越大，能直接命中的题越多，大家的模型费用越低**——这就是「像大学搜题酱一样有自己的题库、越用越省钱」的来源。个人的每次作答同时也是在给题库补题。
**运行机制**：做题前自动 `pull` 增量合并进本地 `题库.db`；做完后自动把本地未上传的题 `push` 上去。同一道题（同一个 key）不同人提交不同答案时，服务端按票数累加，`pull` 只下发票数最高的答案（≥2 票标 high，1 票标 medium；客户端拉到的题 `pushed=1`，不会回传刷票）。
**怎么关**：`CX_BANK_SHARE=0`（只本地用题库，不做任何众包网络请求）。如果服务地址没配置（`DEFAULT_SERVER` 与 `CX_BANK_SERVER` 都为空），自动同步静默跳过，不会报错。
**隐私**：上传字段只有 `key/qtype/stem/options/options_sorted/answer/confidence/verified`，不含 qid、课程链接、账号、Cookie、来源标记；课程名默认不带（`CX_BANK_SHARE_COURSE=1` 才带）。README 的开源说明里要如实告诉用户「默认会匿名上传题目结构到共享题库、可用 CX_BANK_SHARE=0 关闭」。上线给公众用前建议加 HTTPS、`BANK_SERVER_TOKEN` 鉴权和网关限流（参考服务端只做了字段校验与数量上限，没做鉴权限流）。

## 环境变量

| 变量 | 默认 | 说明 |
|---|---|---|
| `DASHSCOPE_API_KEY` | 空 | 不设则读脚本目录 `apikey.txt` |
| `CX_SAMPLE_N` | 3 | 每题独立采样次数（1~5）；1 表示不交叉验证 |
| `CX_LOW_CONF_ACTION` | skip | 低置信度处理：`skip` 不返回答案 / `best` 返回最高票 |
| `CX_CLAZZ` / `CX_COURSE` / `CX_CPI` | 线代那门课 | `cxlib.py` 的课程参数覆盖 |
| `CX_BANK` | 1 | 本地题库总开关（1 命中免调模型 + 作答入库，0 关闭） |
| `CX_BANK_PATH` | `题库.db` | 题库 SQLite 路径 |
| `CX_BANK_FUZZY` | 1 | 近似题干匹配（相似度 ≥0.93 且选项集合一致）；0 关闭 |
| `CX_BANK_SHARE` | 1 | 众包题库自动同步（默认开）：做题前后自动 pull/push 匿名题目结构；0 关闭 |
| `CX_BANK_SERVER` / `CX_BANK_TOKEN` | 空 / 空 | 众包题库服务地址（留空则用 `bank_sync.py` 的 `DEFAULT_SERVER`；都为空则静默跳过）/ 鉴权 token（服务端设了 `BANK_SERVER_TOKEN` 时客户端要带） |
| `CX_BANK_SHARE_COURSE` | 0 | 上传时是否附带课程名 |

## 自测

```
python test_answer_guard.py      # 投票 / 规则解析 / 待确认清单 / 代理投票分支（不联网）
python test_question_bank.py     # 题库：乱序命中/判断题归一/冲突策略/fuzzy/导入导出/众包投票（不联网不调模型）
python _smoke_proxy.py           # 端到端真实调用一次（3 并发采样）
```

## 开源说明 / 隐私与安全

本仓库只包含**通用源码**，以下个人或运行期内容已全部剔除（本地项目目录保留，也不会进版本库）：

- `apikey.txt`（API Key）、`config.ini` / `_s_config.ini`（学习通账号密码）、`cookies*.txt`（登录 Cookie）
- `题库.db`、`exam_questions.json`、`exam_answers.json`、`exam_final_answers.json`、`hw_answers.json`、`cache*.json`、`_md_homework_all.json` 等答题/题库数据
- `exam_fill.py`（内含个人考试答案）、`chaoxing.exe`（第三方程序，请自行获取）
- 所有抓取页面 `*.html`、截图、日志 `*.log`、调试脚本 `_*.py`、课程资料文本等

首次使用：

1. 安装依赖：`pip install -r requirements.txt`（可选：`python -m playwright install msedge` 所需浏览器用系统自带 Edge 即可）
2. 复制 `config_template.ini` 为 `config.ini`，填写**你自己的**学习通账号密码；或 `python 导出cookies.py` 生成本机 `cookies.txt`
3. 把千问（DashScope）API Key 写入环境变量 `DASHSCOPE_API_KEY`，或创建 `apikey.txt`（只放一行 key）
4. 课程相关参数通过环境变量传入：`CX_COURSE` / `CX_CLAZZ` / `CX_CPI`

题库与隐私：

- **本地题库默认开启**：做过的题自动入库（`题库.db`），下次同题直接命中、不再调模型；`CX_BANK=0` 可关。
- **众包题库同步默认开启**：会把去标识化的题目结构（题干、选项文本、答案文本、置信度，不含 qid、账号、Cookie、链接、来源标记）上传到共享题库服务，并从社区题库拉取增量；`CX_BANK_SHARE=0` 可完全关闭。服务地址配置在 `bank_sync.py` 的 `DEFAULT_SERVER` 或环境变量 `CX_BANK_SERVER`，未配置时不会发任何请求。
- 仓库内不含任何真实密钥/账号/Cookie，若你自行改动后提交，请先确认 `.gitignore` 生效。

免责声明：本项目仅供学习交流与个人自动化研究使用，请遵守超星平台用户协议及所在学校的学术规范，切勿用于考试作弊或其他违规用途；因使用本工具产生的一切后果由使用者自行承担。
