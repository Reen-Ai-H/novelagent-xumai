# 叙脉 · 拆书：重构说明（现役）

状态：现役架构与设计事实。决策来源见 [DECISIONS.md](DECISIONS.md)。

## 1. 产品

一句话：**放进一本小说，几分钟后在一张图上看完它的人物、关系、剧情和伏笔；每张卡片都能改。**

主流程只有四步：

1. **导入**：拖入文件或粘贴正文，选择「参考作品 / 我的作品」。
2. **核对分章**：系统自动切章，用户确认后才开始花钱拆解。
3. **拆解**：后台逐章阅读，可离开页面；中断后续跑不重复计费。
4. **看与改**：总览（故事脉络图）→ 人物 / 关系 / 剧情 / 伏笔 / 设定 / 章节；点任何卡片即可编辑。

为什么旧版效果差：旧「拆解引擎」是 1800 行正则与关键词规则，从未调用大模型，读不懂小说；同时为已放弃的 AI 写作功能背了大量事务与锁的复杂度。本次重构两件事都推倒重来。

## 2. 架构

```text
web/  React + Vite + TS ──fetch──▶  server/api.py   HTTP 接口（校验、归属、错误翻译）
                                        │
                     ┌──────────────────┼────────────────────┐
              server/ingest.py    server/store.py      server/pipeline/
              解码 + 切章          SQLite 唯一存储       runner.py  编排
                                   books/chapters/      prompts.py 提示词
                                   cards/jobs                │
                                                       server/llm.py
                                                 openai │ deepseek │ codex
```

- `server/schemas.py` 是**唯一数据契约**，`web/src/api.ts` 与之逐字段对应。改字段：schemas.py → api.ts → `web/src/board/CardDrawer.tsx` 的 `FIELDS`。
- `server/main.py` 只做装配；`create_app(settings, llm, worker=False)` 供测试注入临时目录和假模型。
- 生产由 FastAPI 直接托管 `web/dist`；开发时 Vite(5173) 代理 `/api` 到 8000。
- 数据在 `.xumai_data/xumai.sqlite3`（不入库）。账户体系未接入前，`current_user()` 固定返回 `local`，是唯一接入点。

### 数据模型

| 表 | 内容 |
| --- | --- |
| `books` | 作品元信息、状态（draft/queued/analyzing/ready/failed）、`overview` JSON |
| `chapters` | 正文、`digest`（概要/张力/出场）、`extraction`（单章抽取缓存，续跑用） |
| `cards` | 六种卡片：character / relationship / plotline / event / foreshadowing / setting，`data` 为 JSON，带 `origin` 与 `user_edited` |
| `jobs` | 拆解任务：阶段、进度、错误、token 用量、所用模型 |

规则：`origin=ai 且 user_edited=0` 的卡片可被重新拆解替换；其余永不覆盖，且同名 AI 卡片会被跳过。

### 拆解管线（`server/pipeline/runner.py`）

| 阶段 | 调用 | 输入 → 输出 |
| --- | --- | --- |
| extract | 每章 1 次，并发 | 章节正文 + 已知人物名单 → 概要、张力、人物笔记、事件、关系、伏笔、设定 |
| cast | 1 次 | 全书人物笔记 → 合并别名后的人物卡 |
| plot | 1 次 | 章节概要 + 带编号的事件 → 总览、分幕、剧情线、事件节拍 |
| threads | 1 次 | 关系/伏笔/设定笔记 → 合并去重，伏笔埋收配对 |
| finalize | 0 次 | 名字映射为 id、原文校验证据、单事务发布 |

模型输出一律视为不可信：逐条 Pydantic 校验，坏条目丢弃；`quote` 必须是该章原文子串才保留为证据。

### 接口

`GET /api/runtime` · `GET/POST /api/books` · `GET/PATCH/DELETE /api/books/{id}` · `POST /api/books/{id}/analyze?fresh=` · `POST /api/books/{id}/cancel` · `GET /api/books/{id}/estimate` · `GET /api/books/{id}/board` · `GET/PATCH/DELETE /api/books/{id}/chapters/{n}` · `POST /api/books/{id}/chapters/{n}/merge` · `POST /api/books/{id}/chapters/{n}/split` · `POST /api/books/{id}/cards` · `PATCH/DELETE /api/books/{id}/cards/{card_id}`

## 3. 设计系统「墨夜」

气质：夜里摊开一卷书。深墨为底，月白为字，鎏金点睛；第一眼要让人「哇」，细看每个图形都有信息。（2026-11-11 用户要求更有冲击力后，由浅色「纸本」改为此方向。）

| 角色 | 色值 | 用途 |
| --- | --- | --- |
| 墨 `--paper` / `--surface` / `--sunk` | `#0B0C10` / `#14161B` / `#1D2027` | 页面底、卡片、输入框 |
| 月白 `--ink` / `--ink-2` / `--ink-3` | `#EFE9DC` / `#B3AD9F` / `#767266` | 三级文字 |
| 鎏金 `--gold` | `#E3BF7C` | 主按钮、当前标签、数字、张力曲线、转折与高潮 |
| 朱砂 `--accent` | `#E5553B` | 只给主角和最要紧的提示，面积要小 |
| 矿物色板 | 黛蓝 朱砂 松绿 赭黄 藕紫 石青 胭脂 苍灰（提亮版） | 剧情线与人物分类色（`web/src/lib.ts` 的 `PALETTE`） |

- **夜山页头**（`web/src/board/Hero.tsx`）：每本书的页头是一幅只属于它的水墨夜山。中景描金的山脊**就是全书逐章的张力曲线**，月亮悬在张力最高的那一章上空；远山近丘由书名播种的噪声生成，同一本书永远是同一座山。入场时群山逐层升起、金线描出山脊、书名逐字浮现、数字滚动。
- **故事脉络图**（`StoryMap.tsx`）：横轴是章节，自上而下为 结构分段 → 张力 → 剧情线与事件 → 伏笔埋收 → 人物出场，共用一条章节轴。线条带辉光并从左到右画出，事件点按章节先后依次亮起。空心点是普通事件，实心点是转折与高潮；空心菱形是埋伏笔，实心圆是回收，虚线拖到书末表示尚未回收。
- **关系星图**（`RelationGraph.tsx`）：星空底，人物是带光晕的星，圆越大越重要、线越粗越紧密。
- **角色印**：不用任何头像图片。每人一方印章，取名字中不与他人重复的一个字；主要人物实心，次要人物线框。人物卡角落有同一个字的巨大淡影。
- **线装书封面**：书架上每本书是深色封皮 + 订线 + 竖排题签，悬停时泛出封皮色的光。
- **首页字粒场**（`web/src/landing/`）：上千个汉字粒子（预渲染字图集 + Canvas），随滚动在五幕之间重组：字海 → 十八回竖排书页（逐回变金）→ 人物星图（每颗星由该人物的名字与印象聚成，可悬停）→ 张力山脊（月悬最高潮，可沿山脊悬停看每一回）→ 伏笔弧线（埋到收，未收的伸向书外）。所有图形取自示例拆解数据。
- **作品页交互**：⌘K 搜索面板、拆解回放、标签下滑动的金线、数字键切换视图。
- **字体**：标题、人名、小说文本用宋体（自托管 Noto Serif SC，按 unicode-range 分片按需加载）；界面用系统黑体；章节号与数字用等宽。
- **动效原则**：只在「第一次看见」时播放（页头、图表、卡片入场），之后安静；遵守 `prefers-reduced-motion`。关键信息不依赖动画结束才可读的逻辑（动画只做透明度与位移）。
- 不用：机器人/AI 头像、无信息的装饰图表、满屏渐变霓虹。辉光只给数据线和重点数字。

## 4. 本地运行

```bash
uv venv .venv
uv pip install --python .venv/Scripts/python.exe -r requirements.txt   # macOS/Linux 用 .venv/bin/python
cd web && npm install && npm run build && cd ..
.venv/Scripts/python.exe -m uvicorn server.main:app --host 127.0.0.1 --port 8000
```

在线演示站：`cd web && npm run build:pages` 产出 `web/dist-pages/`（base `/novelagent-xumai/`），推到 `gh-pages` 分支即发布到 https://reen-ai-h.github.io/novelagent-xumai/ 。演示模式下 `api.ts` 改由 `web/src/demo/mock.ts` 代答。

腾讯云镜像：https://xvmai-d1grww3kw98852ee1-1327945068.tcloudbaseapp.com/xumai/ 。构建后只上传到 `xumai` 子目录，**不要省略末尾的 `xumai`**，否则会覆盖同一环境根路径上的另一个项目：

```bash
cd web && npm run build:tencent
npx --yes --package=@cloudbase/cli tcb hosting deploy dist-tencent xumai -e xvmai-d1grww3kw98852ee1   # 登录失效时先 tcb login
```

示例作品的地址写在 `web/vite.config.ts` 的 `DEMO_ROUTES`，新增可直接访问的页面时要同步。

前端开发：另开终端 `cd web && npm run dev`，访问 5173。检查：`cd web && npx tsc --noEmit && npx vite build`。

模型配置见 `.env.example`。什么都不配时，若本机装了并登录了 Codex CLI，会自动借用它跑 GPT（慢，仅供调效果）。

## 5. 分工与任务

Claude：架构、数据契约、前端、提示词方向、任务书与审查。Codex：`docs/tasks/` 下的任务，一个任务一个 worktree 和分支，完成后由 Claude 审查合入 `codex/stage-33-deconstruction-rebuild`。

| 任务 | 内容 | 状态 |
| --- | --- | --- |
| [T1](tasks/T1_CLEANUP_AND_TESTS.md) | 移除旧实现、后端测试套件、新 CI | 已合入 |
| [T2](tasks/T2_INGEST.md) | DOCX / EPUB 导入、切章规则与分章修正接口（PDF 由 Claude 补） | 已合入 |
| [T3](tasks/T3_PIPELINE_HARDENING.md) | 长章切窗、长书分批综合、单章失败隔离、效果评测脚本 | 已合入 |
| [T4](tasks/T4_ACCOUNTS.md) | 账户、会话与多用户隔离 | 后端候选已完成，待审查合入；界面未接 |
| [T5](tasks/T5_EXPORT.md) | 导出 Markdown / JSON | 后端候选已完成，待审查合入；界面未接 |

之后（未排期，需另行拍板）：计费与额度、生产部署、「我的作品」增量更新（新增章节只拆新章）。
