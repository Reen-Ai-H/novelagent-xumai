# 叙脉 · 拆书：重构说明（现役）

状态：现役架构与设计事实，2026-11-11 起替代 `PRODUCT_SPEC.md`、`ARCHITECTURE.md`、`DESIGN_SYSTEM.md`、`UX_FLOWS.md`、`ROADMAP.md`。决策来源见 `DECISIONS.md` 最后一节。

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

`GET /api/runtime` · `GET/POST /api/books` · `GET/PATCH/DELETE /api/books/{id}` · `POST /api/books/{id}/analyze?fresh=` · `POST /api/books/{id}/cancel` · `GET /api/books/{id}/board` · `GET /api/books/{id}/chapters/{n}` · `POST /api/books/{id}/cards` · `PATCH/DELETE /api/books/{id}/cards/{card_id}`

## 3. 设计系统「纸本」

气质：一卷摊开的书。安静、有文气、信息密而不乱。

| 角色 | 色值 | 用途 |
| --- | --- | --- |
| 宣纸 `--paper` | `#F5F2EA` | 页面底 |
| 素纸 `--surface` | `#FFFDF9` | 卡片、抽屉、页头 |
| 墨 `--ink` / `--ink-2` / `--ink-3` | `#1D1C1A` / `#55514A` / `#8E897E` | 三级文字；主按钮用墨色 |
| 朱砂 `--accent` | `#C8452F` | 只标「此处要紧」：主角、张力、转折与高潮、当前标签 |
| 矿物色板 | 黛蓝 朱砂 松绿 赭黄 藕紫 石青 胭脂 苍灰 | 剧情线与人物的分类色（`web/src/lib.ts` 的 `PALETTE`） |

- **字体**：标题、人名、小说文本用宋体（自托管 Noto Serif SC，按 unicode-range 分片按需加载）；界面文字用系统黑体；章节号与数字用等宽。
- **角色印**：不用任何头像图片。每人一方印章，取名字中不与他人重复的一个字；主要人物实心（白文），次要人物线框（朱文）。
- **线装书封面**：书架上每本书是色纸封皮 + 订线 + 竖排题签。
- **故事脉络图**（招牌组件，`web/src/board/StoryMap.tsx`）：横轴是章节，自上而下为 结构分段 → 张力曲线 → 剧情线与事件 → 伏笔埋收 → 人物出场。所有图层共用一条章节轴，竖看一列就是一章的全貌。空心点是普通事件，实心点是转折与高潮；空心菱形是埋伏笔，实心圆是回收，虚线拖到书末表示尚未回收。
- **编辑**：所有卡片点开即右侧抽屉；人物卡先看「档案」再进编辑；被用户改过的卡片带「已手动修改」。
- 不用：渐变霓虹、玻璃拟态、机器人/AI 头像、无意义的图表和装饰曲线。朱砂面积要小。
- 动效只有抽屉滑入、卡片悬浮、进度条；遵守 `prefers-reduced-motion`。桌面优先（1280 内容宽），960 以下退化为单栏可读。

## 4. 本地运行

```bash
uv venv .venv
uv pip install --python .venv/Scripts/python.exe -r requirements.txt   # macOS/Linux 用 .venv/bin/python
cd web && npm install && npm run build && cd ..
.venv/Scripts/python.exe -m uvicorn server.main:app --host 127.0.0.1 --port 8000
```

前端开发：另开终端 `cd web && npm run dev`，访问 5173。检查：`cd web && npx tsc --noEmit && npx vite build`。

模型配置见 `.env.example`。什么都不配时，若本机装了并登录了 Codex CLI，会自动借用它跑 GPT（慢，仅供调效果）。

## 5. 分工与任务

Claude：架构、数据契约、前端、提示词方向、任务书与审查。Codex：`docs/tasks/` 下的任务，一个任务一个 worktree 和分支，完成后由 Claude 审查合入 `codex/stage-33-deconstruction-rebuild`。

| 任务 | 内容 | 状态 |
| --- | --- | --- |
| [T1](tasks/T1_CLEANUP_AND_TESTS.md) | 移除旧实现、后端测试套件、新 CI | 待做 |
| [T2](tasks/T2_INGEST.md) | DOCX / EPUB 导入、切章规则与分章修正接口 | 待做 |
| [T3](tasks/T3_PIPELINE_HARDENING.md) | 长章切窗、长书分批综合、单章失败隔离、效果评测脚本 | 待做 |
| [T4](tasks/T4_ACCOUNTS.md) | 账户、会话与多用户隔离 | 待做（依赖 T1） |
| [T5](tasks/T5_EXPORT.md) | 导出 Markdown / JSON | 待做（依赖 T1） |

之后（未排期，需另行拍板）：计费与额度、生产部署、「我的作品」增量更新（新增章节只拆新章）。
