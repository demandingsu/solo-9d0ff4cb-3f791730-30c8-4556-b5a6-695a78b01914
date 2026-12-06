# 译文编辑器键表差异排查台

译文编辑器换了键表后，维护者想知道：**老用户照旧键习惯按键，会在新版里误触什么？**

本项目用 Flask 做网页工具：录入旧版 / 新版各面板的键表（每条命令可指定执行后切换的面板），
按题述的两键序列状态机逐键模拟，并在两版的**联合状态空间**上 BFS，求出从选定起始面板出发、
让两版在同一步触发不同命令的**最短按键串**（一边触发、另一边等待/无动作也算），
随后在网页上逐键重放两版的命令与当前面板。找不到时明确提示两版行为一致。

此外提供**新版快捷键练习页**（`/practice`）：从已保存的新版键表选起始面板，沿面板切换
自动组题，译员在网页上逐题按键作答，交卷时用当时已保存的新版按题序重判整组实际输入。

- 后端：Python 3.11 + Flask 3（核心引擎零第三方依赖），生产用 gunicorn
- 前端：原生 HTML/CSS/JS，无 CDN、无构建步骤
- 交付：`Dockerfile` + `docker-compose.yml`，一条命令启动

---

## 一、需求与实现对照

| 需求 | 实现位置 |
| --- | --- |
| 录入新旧两版、各面板的键表 | 首页双栏编辑器，面板标签页 + 新增/删除面板；`app/templates/index.html`、`app/static/app.js` |
| 每条命令可指定执行后切到的面板 | 每行「执行后切到面板」下拉（取值来自本版本面板），引擎在执行后切换当前面板 |
| 同版同面板内一个键序列只绑一条命令 | `engine.normalize_document` 去重校验（400），前端 `clientErrors` 同步拦截 |
| 序列最多两键 | 录入框两个键位；服务端校验 `len(keys) <= 2`，API 与保存均强制 |
| 首键有单键命令立即执行；否则仅当是两键开头才等待 | `engine._first_key` / `process_press` |
| 续键匹配则执行；否则把续键当首键重新处理 | `engine.process_press` 中 `reprocessed=True` 分支，轨迹带说明文案 |
| 选起始面板，用两版键表出现过的键找最短差异串 | `engine.find_shortest_divergence`（BFS，字母表默认两版键并集，可选交集/单版） |
| 同一步触发不同命令即命中；一边触发另一边无动作也算 | `command_signature` 比较：执行命令身份 vs `None`（等待/无动作） |
| 网页逐键重放，显示两版命令和当前面板 | `/api/replay` + 播放器（上一步/下一步/自动播放/进度条/逐步日志/差异高亮） |
| 找不到则提示从该面板出发两版触发命令一致 | 搜索结果 `found:false` 时横幅展示一致性结论与枚举统计 |
| Docker Compose 启动并在网页演示 | `Dockerfile`、`docker-compose.yml`；内置「译境 TransEdit」示例键表与演示序列 |
| 译员新版快捷键练习页（组题/答题/交卷/改键续练） | `/practice` 页面（`practice.html` + `practice.js` + `practice.css`），领域逻辑 `app/practice.py`，接口 `/api/practice/*` |

### 新版快捷键练习：需求与实现对照

| 需求 | 实现位置 |
| --- | --- |
| 从**已保存的新版键表**选起始面板，沿面板切换挑命令排成一组题 | `practice.generate_questions`：从起始面板出发，优先选执行后切换面板的命令，下一题起始面板取上一题到达面板；接口只读取 `store.load()` 持久化文档，不接受内联键表 |
| 答题时只显示命令和应到的面板 | 下发题面经 `public_questions` 剥离 `keys` / `key_text` / `binding_id`，浏览器拿不到正确按法 |
| 每题最多输入两键 | 前端键位输入到 2 个即禁用其余键；后端 `normalize_answer` 强制 1~2 键，超长返回 400 |
| 整串只执行一个命令，且命令与到达面板都与题目相符才算对 | `practice.grade_answer` 复用 `engine.process_press` 跑整串状态机，校验 `execution_count==1`、命令、到达面板三项 |
| 答对后从到达面板开始下一题，答错留在原题和原面板 | 前端答对自动推进、答错清空输入停留原题；题链起始面板本就按到达面板衔接 |
| 练习途中照常保存键表 | 主页「保存键表」原子写回同一文件；练习页「🔄 刷新已保存键表」重新拉取后继续练 |
| 交卷取当时已保存新版，用同一份键表按题序重判每题实际整串 | `practice.grade_submission` 对每题调用同一 `grade_answer`，全部通过才 `completed=true` |
| 第一道失效题作废该题及之后成绩，回该题起始面板用新版接着练 | 题面起始面板在新版无任何命令即 `invalid`，该题与后续标 `voided`；前端回到 `first_failure` 题并截断后续进度 |
| 该题已无可用按法时提示重新选题 | 空面板出题 400「没有可用命令…请换一个起始面板」；交卷失效横幅提供「🧭 重新选题」按钮 |

---

## 二、快速开始

### 方式 A：Docker Compose（推荐）

```bash
docker compose up --build
```

启动后浏览器打开：

- 网页：<http://localhost:8000>
- 健康检查：<http://localhost:8000/api/health>

键表持久化在宿主机 `./data/keymaps.json`（compose 已把 `./data` 挂到容器 `/app/data`）。
网页上点「💾 保存键表」会原子写回该文件；「↺ 恢复示例数据」会重新写入内置示例。

停止服务：

```bash
docker compose down
```

> 若 8000 端口被占用，修改 `docker-compose.yml` 中 `"8000:8000"` 左侧的宿主端口即可。

### 方式 B：本地直接运行

```bash
python3 -m venv .venv && source .venv/bin/activate   # 可选
pip install -r requirements.txt

# 生产方式（与容器内一致）
gunicorn --bind 0.0.0.0:8000 app.server:app

# 或 Flask 开发服务器
python -m flask --app app.server run --host 0.0.0.0 --port 8000
```

> 部分 Debian/Ubuntu 的系统 Python 带 PEP 668 限制，可用 venv，或
> `pip install --break-system-packages`。

首次启动若 `data/keymaps.json` 不存在，会自动生成内置示例。

---

## 三、网页演示脚本（约 3 分钟）

页面已内置一个翻译编辑器「译境 TransEdit」的新旧键表（5 个面板：译文编辑 / 术语库 /
翻译记忆 / 查找替换 / 偏好设置），新版重排了 `g` 前缀序列并删掉了旧版 `q q`。

1. 起始面板保持「译文编辑」，点击 **🔍 查找最短差异按键串**。
2. 结果横幅给出最短串 **`gg`（2 键）**，并自动逐键播放：
   - 第 1 键 `g`：两版都没有单键命令，但都是两键序列开头 → 都显示「等待续键：g」；
   - 第 2 键 `g`：旧版 `gg` = **跳到首句段**（留在译文编辑）；新版 `gg` = **打开术语库面板**
     （当前面板切到「术语库」）→ 同一步触发不同命令，两行日志红底「命令差异」标记。
3. 用播放器的 **下一步 / 上一步 / 自动播放 / 进度条** 逐键查看；每条日志都带规则说明
   （例如「续键 x 与待匹配首键 g 不组成两键序列；按规则把 x 当作首键重新处理」）。
4. 用回放区的演示序列按钮体验边界情况：
   - `g x`：`gx` 未绑定 → 续键 `x` 被当作首键重处理，两版都立即执行单键「剪切选中译文」；
   - `g x q q`：重处理执行 `x` 后，旧版 `q` 进入 `qq` 等待、新版 `q` 无绑定，末步旧版触发
     「切换专注模式」而新版无动作；
   - `q q`：旧版有 `qq`、新版已删除 → 第 2 步一边执行一边无动作；
   - `g t` / `g m`：新版把术语库与记忆库的 `g` 前缀命令互换；
   - `Esc g g`：从「查找替换」面板出发，`Esc` 两版都回到译文编辑，随后 `gg` 差异可达（3 键）。
5. 在上方两栏编辑器里直接改键、命令名、目标面板，或增删面板/命令；**不保存也能直接搜索与重放**
   （分析请求携带当前编辑内容）；点「保存键表」才写入 `data/keymaps.json`。
6. 试一次错误录入（如同一面板重复绑定 `a`、或给一条序列填三个键），会看到校验错误清单；
   把两版键表改成完全相同后再搜索，会得到
   **「从「译文编辑」面板出发，在给定键集合内枚举所有按键串，两版在每一步触发的命令都一致。」**

### 新版快捷键练习演示（约 3 分钟）

点主页右上角 **🎓 新版快捷键练习**（或直接打开 <http://localhost:8000/practice>）：

1. 起始面板保持「译文编辑」、题量 5，点 **🧭 生成一组练习题**。题目只显示
   **应执行的命令**与**应到达的面板**，不显示按键；顶部圆点里第 1 题高亮、其余锁定。
2. 用下方新版键位按钮作答（每题最多两键，输满两个键后其余键位自动禁用，也可用物理键盘
   字符键 / Backspace / Enter）：
   - 答对：绿框提示「整串恰好执行一个命令、命令与到达面板都相符」，约 0.7 秒后自动进入下一题，
     下一题的起始面板正是上一题命令的到达面板；
   - 答错：红框说明实际触发了什么命令、到了哪个面板，输入清空，**留在原题、原面板**重试。
3. 五题都出现 ✓ 后点 **📝 交卷**：页面取**当时已保存的新版**，用同一份键表按题序重判每题
   实际输入的整串键，全部通过才显示「🏁 练习完成：5 / 5 题全部通过」，并附逐题重判清单。
4. **改键后接着练**：回主页把新版某条命令改名或改键，点「💾 保存键表」；再回练习页点
   **🔄 刷新已保存键表**，重新组题作答。交卷时若旧题面的命令已对不上新版，重判会在第一道
   未通过题处停下，作废该题及之后成绩，并把你送回该题起始面板用新版接着练。
5. **失效题**：若某题起始面板在新版上的命令被删光，交卷重判该题为「失效作废」、其后题目
   「连带作废」，横幅提示该题已无可用按法并提供 **🧭 重新选题**；对空面板直接组题会得到
   400「…没有可用命令，无法出题，请换一个起始面板」。
6. 练习进度（题面、每题最近一次整串输入、当前题号）保存在浏览器 `sessionStorage`，
   刷新页面不丢；但**判定与交卷永远以服务器已保存键表为准**，本地只存作答过程。

---

## 四、HTTP API

所有分析接口都接受可选的 `document`（当前编辑器内容）；不传则使用服务器已保存的键表。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/` | 键表编辑 / 差异排查主页 |
| GET | `/practice` | 新版快捷键练习页 |
| GET | `/api/health` | 健康检查 |
| GET | `/api/document` | 读取已保存文档、面板摘要、键字母表 |
| PUT | `/api/document` | 校验并保存文档（非法返回 400 + `errors`） |
| POST | `/api/document/reset` | 恢复内置示例 |
| POST | `/api/validate` | 只校验不保存 |
| POST | `/api/search` | 最短差异串搜索 |
| POST | `/api/replay` | 任意按键串的双版逐步轨迹 |
| POST | `/api/practice/questions` | 基于**已保存新版**生成一组练习题（题面不含正确按法） |
| POST | `/api/practice/grade` | 练习途中单题判定（整串恰好一个命令且命令、到达面板都对） |
| POST | `/api/practice/submit` | 交卷：用当前已保存新版按题序重判整组，含失效题作废 |

### 搜索示例

```bash
curl -s http://localhost:8000/api/search \
  -H 'Content-Type: application/json' \
  -d '{"start_panel":"edit"}' | python3 -m json.tool
```

请求体字段：

- `start_panel`（必填）：起始面板 id，如 `"edit"`；
- `document`（可选）：完整键表文档；
- `keys` / `key_text`：仅 `/api/replay` 使用；`key_text` 中单字符可连写（`gg`），
  含空格时按空白切分（`g t`），多字符键如 `Shift+Enter`、`Enter` 可整体识别；
- `key_scope`：`union`（默认，两版出现过的键并集）/ `intersection` / `old` / `new`；
- `compare_target`：`true` 时把「执行后面板不同」也计为差异（默认 `false`，只比较触发的命令）。

搜索响应 `result` 关键字段：`found`、`keys`、`key_text`、`length`、`divergence_index`、
`old_step`、`new_step`、`trace`（可直接用于逐键重放）、`searched_states`、`searched_edges`；
未命中时为 `found:false` + `message`。

### 练习接口

三个练习接口都**只使用服务器已保存的新版键表**（不接受 `document` 入参），因此练习途中
保存键表后，后续判定与交卷重判自动采用最新保存内容。

```bash
# 1) 组题：start_panel 必填，count 1~20，seed 可选（同 seed 可复现同一组题）
curl -s http://localhost:8000/api/practice/questions \
  -H 'Content-Type: application/json' \
  -d '{"start_panel":"edit","count":5,"seed":42}'
# -> practice.questions[] 每题只有 start_panel/command/target_panel 等题面，
#    正确按法 keys/key_text 已在服务端剥离，不会下发给浏览器

# 2) 单题判定：question 为题面，keys 为本题整串输入（1~2 键）
curl -s http://localhost:8000/api/practice/grade \
  -H 'Content-Type: application/json' \
  -d '{"question":{"start_panel":"edit","command":"保存译文","target_panel":null},"keys":["s"]}'
# -> result.correct / single_execution / command_ok / panel_ok / actual / steps

# 3) 交卷：questions 题面 + answers 每题实际整串，按题序用同一份已保存新版重判
curl -s http://localhost:8000/api/practice/submit \
  -H 'Content-Type: application/json' \
  -d '{"questions":[...],"answers":[["s"],["g","g"]]}'
# -> verdict.completed（全部通过才 true）、first_failure、results[]（correct/wrong/invalid/voided）
```

判定口径（`app/practice.py`）：对整串键跑一遍现有两键状态机，必须**恰好执行一个命令**，
且该命令身份与题面 `command` 相同、最终到达面板与题面 `target_panel`（为空则要求留在起始面板）
相同，三者全满足才 `correct=true`。交卷时若某题起始面板在当前新版上已无任何命令，该题标记
`invalid`、其后各题标记 `voided`，成绩一并作废。

---

## 五、核心算法

### 逐键状态机（每版独立）

状态 = `(当前面板, 待续首键)`。对每个键 `k`：

1. 若存在待续首键 `p`：查当前面板的两键表 `(p, k)`；
   - 命中 → 执行绑定命令，按 `target` 切换面板（`null` 留原地），清空待续；
   - 未命中 → **把 `k` 作为首键重新走第 2 步**，并在轨迹中标记 `reprocessed`。
2. 作为首键处理：当前面板存在 `k` 的单键绑定 → 立即执行（单键优先级高于两键前缀）；
   否则若 `k` 是任意两键序列的第一键 → 进入等待（`pending=k`）；否则无动作。

每步产出结构化 `step`：`kind = execute | wait | none`、`command`、`matched_keys`、
`panel_before/after`、`pending_before/after`、`reprocessed`、中文 `note`。

### 最短差异 BFS

- 联合状态：`(旧面板, 旧待续键, 新面板, 新待续键)`，起点 `(S, None, S, None)`；
- 边：依次输入字母表中的键，两版同时推进一个状态机步；
- 命中条件：该步两版的命令身份不同（执行的命令文本不同；或一侧执行而另一侧为 wait/none）；
- BFS 按串长分层、键按 `(长度, 码位)` 确定顺序遍历，且每个联合状态只保留首次到达路径，
  因此首个命中即**最短且字典序最小**的差异串；状态空间有限（面板数 × 可能的待续键），
  搜索必然终止且对「是否存在差异」完备；
- 命中后用同一状态机生成完整双版轨迹供网页回放。

---

## 六、自测

仓库自带四层自测（本次交付前均已实际运行）：

```bash
# 1) 引擎 + API + 练习领域：134 个用例
#    （含 60 组随机小键表与暴力枚举 oracle 的对拍，以及练习组题/判定/交卷/失效作废）
PYTHONPATH=. python3 -m pytest tests/ -q

# 2) 对运行中的服务做 28 项 HTTP 端到端冒烟（标准库，无依赖，含练习全流程）
#    先启动服务（8000），然后：
python3 scripts/smoke_http.py http://127.0.0.1:8000

# 3) 主页真实 DOM 接线自测（jsdom 加载真实 index.html/app.js 并点击驱动，32 项）
# 4) 练习页真实 DOM 接线自测（jsdom 加载 practice.html/practice.js，约 43~45 项，
#    含按每题实际键位数动态生成的断言，故数量随随机题组略有浮动）
#    先启动服务（8000），再准备 jsdom：
mkdir -p /tmp/uitest && npm install --prefix /tmp/uitest jsdom
NODE_PATH=/tmp/uitest/node_modules node tests/ui_dom_check.cjs
NODE_PATH=/tmp/uitest/node_modules node tests/ui_practice_check.cjs
```

另有 `node --check app/static/app.js`、`node --check app/static/practice.js`
与 `python -m py_compile` 语法核对。

---

## 七、交付核对：已实现 / 已验证 / 未完成

### 已实现

- Flask 网页应用：键表录入（两版 × 多面板 × 增删改）、面板目标选择、前后端双重校验、
  JSON 持久化与一键恢复示例；
- 严格按题述规则实现的逐键状态机（单键优先、两键等待、续键失配后以续键为首键重处理、
  命令后切面板并影响后续键表上下文）；
- 联合状态 BFS 最短差异搜索（最短 + 字典序最小、完备、带搜索统计），支持键范围与
  「面板差异也算」选项；
- 逐键重放播放器：双版命令/当前面板/待续状态/逐步规则说明/差异高亮/自动播放/进度拖动/
  虚拟键位与演示序列；
- **新版快捷键练习页（本次新增）**：`/practice` 路由 + 独立 `practice.html/js/css`，
  纯领域模块 `app/practice.py`（组题、单题判定、交卷重判、失效题作废），三个
  `/api/practice/*` 接口一律基于已保存新版；题面剥离正确按法、每题限两键、整串恰好一个
  命令且命令与到达面板都对才通过、改键保存后刷新即可续练、交卷按题序重判、第一道失效题
  作废其后成绩并引导重新选题；练习进度存 `sessionStorage`；
- Dockerfile + docker-compose.yml（含健康检查、数据卷、gunicorn 双 worker）；
- 134 个 pytest 用例、28 项 HTTP 冒烟、两个 jsdom UI 自测脚本、本 README。

### 已验证（本环境实际执行）

- `pytest tests/ -q`：**134 passed**（原引擎/API 98 个全保留；新增练习领域 `test_practice.py`
  23 个、练习 API `test_practice_api.py` 13 个，覆盖组题衔接与可复现、题面不泄题、1~2 键
  限制、单命令/命令不符/面板不符/零命令/两命令重处理、交卷全对、改键后重判失败、失效题
  作废其后、空答案与数量不一致、畸形题面不崩溃等）；
- 以与容器相同的 `gunicorn app.server:app`（2 worker + 4 线程）在本机 Python 3.11 /
  Flask 3.1.3 真实启动，`scripts/smoke_http.py`：**28/28 通过**（原 16 项差异排查 +
  12 项练习：组题不泄题、题链衔接、单题对错、三键 400、整组交卷、改键保存后按新版重判、
  失效题作废、空面板 400 提示重新选题）；
- 用 jsdom 加载真实页面驱动点击：主页 **32/32 通过**、练习页 **全部通过（43~45 项，随随机题组
  键位数浮动）**（练习页覆盖起始面板下拉、组题圆点与锁定、题面无按键、键位两键上限、
  答对自动推进、答错留题、全对交卷横幅与逐题重判清单、再练一组清会话、改键保存→刷新→再组题
  →仍可全通过、刷新页面后的会话恢复）；
  练习页测试曾暴露并修复一个真实缺陷——交卷完成横幅原先漏渲染逐题重判表，现已在通过与
  未通过两种横幅都插入 `verdict-table`；
- 另用 curl 手工走查完整用户故事：出题不泄题、`gg`/`s`/三键判定、整组交卷、练习途中改名
  保存后交卷首题失败、清空面板后第一道失效题及其后全部 `voided`、空面板组题 400，
  并确认保存通过原子写落到数据文件；
- `docker-compose.yml` 通过 YAML 解析；全部 Python/JS 文件通过语法编译检查；
- 冒烟与 UI 自测结束后数据文件已恢复为内置示例（首条命令为「保存译文」）。

### 未完成 / 限制（如实说明）

- **本沙箱没有 Docker / Compose 运行时**（无 `docker` 二进制与 daemon），因此未能在此环境
  实际执行 `docker compose up --build`；Dockerfile 与 compose 已逐行核对并通过 YAML 解析，
  应用本身已用完全相同的 gunicorn 启动命令在本机实测通过。在具备 Docker 的评审环境中
  `docker compose up --build` 应可直接启动；如构建期拉取 `python:3.11-slim` 或 PyPI 较慢，
  属网络环境问题。
- 没有真实图形浏览器，未做截图与像素级视觉检查；UI 行为由 jsdom 对真实前端脚本的
  事件级驱动验证，CSS 布局仅做了响应式写法与静态检查。
- 键以「无空白 token」建模（典型单字符键 `g`/`?`，也支持 `Enter`、`Esc`、`Shift+Enter`
  等命名键）；网页通过键位按钮、输入框与 API 数组/文本喂键，未捕获物理键盘的全局按键事件
  （本工具是键表分析/重放台，不是编辑器本身，题述「按键串」按 token 序列处理）。
- 存储为单文件 JSON、每次请求读盘（保证多 worker 一致），面向维护者演示与小规模键表，
  未做高并发写压测。
- 按约定未创建 git commit；全部交付物位于工作区 `/workspace`。
