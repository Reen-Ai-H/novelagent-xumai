# 重构盘点与补齐交付（2026-11-11）

范围：审阅阶段 33 基线 `64e8a97`，按 T4/T5 任务书补齐后端，整理现役文档。未改界面、样式或模型提示词。

## 重构后是什么

叙脉已经从 AI 写作平台收缩为「拆书」工具：导入小说 → 核对分章 → 后台拆解 → 看图与编辑。用户手建、修改过的卡片优先保留。

| 层次 | 当前实现 | 代码入口 |
| --- | --- | --- |
| 导入 | TXT、Markdown、DOCX、EPUB、带文字层的 PDF；切章、长章细分；分章改名/合并/拆分/删除接口 | `server/ingest.py`、`server/api.py` |
| 拆解 | 逐章抽取 → 人物综合 → 剧情综合 → 关系/伏笔/设定综合 → 发布；长章切窗、长书分批、失败隔离和缓存续跑 | `server/pipeline/` |
| 模型 | OpenAI 兼容接口、DeepSeek、Codex CLI，统一出口 | `server/llm.py` |
| 数据 | SQLite books / chapters / cards / jobs；六类卡片、证据、章节摘要 | `server/store.py`、`server/schemas.py` |
| 界面 | React + Vite + TypeScript；墨夜书架、夜山页头、故事脉络图、关系星图、阅读器和卡片编辑 | `web/src/` |
| 工程 | 旧实现移除，旧文档归档；离线测试和 Ubuntu/Windows CI 配置 | `tests/`、`.github/workflows/ci.yml` |

T1–T3 已在阶段分支；本次补齐的 T4/T5 为待 Claude 审查的候选，不代表已经在阶段分支运行。

## 本次补齐

### T4：账户与隔离

- `XUMAI_AUTH_MODE` 默认 `local`，无需登录；`accounts` 使用邮箱注册、登录、登出和会话查询。已有 `owner_id=local` 的书不迁移、不改写。
- `users`、`sessions` 采用增量建表。密码使用 scrypt + 每用户随机盐；随机 32 字节会话仅将 SHA-256 存进数据库。
- Cookie 为 HttpOnly / SameSite=Lax / Path=/，有效期 30 天、访问滑动续期。`XUMAI_COOKIE_SECURE` 控制 HTTPS Secure；登出撤销会话，重新登录轮换会话。
- 每个账户独立生成示例书和所有卡片编号，保留内部引用；不再因固定种子编号冲突而丢卡片。
- 登录和注册按 IP、规范化邮箱分别限流（10 次/10 分钟，进程内共享）；账户模式的写请求必须携带同源 Origin 或 Referer。
- 请求校验失败统一返回中文格式错误，避免默认校验响应回显密码或正文。登录错误不区分邮箱不存在与密码错误。

新增 `server/auth.py`、`tests/test_auth.py`；调整 config/main/api/store/demo/schemas、无值配置模板和前端接口文件。

威胁覆盖：越权读写、伪造/过期会话、登出后令牌重放、跨站写请求、暴力尝试、明文凭证落库和校验错误回显。未做邮箱验证、找回密码、分布式限流、账户管理和生产部署。限流与现有后台 worker 均按单进程运行；公网部署前仍需单独审查代理、HTTPS、容量和运维方案。

### T5：导出与重新导入

- `GET /api/books/{id}/export?format=md|json` 返回 UTF-8 文件下载，安全处理文件名；检查所有权，禁止缓存。
- Markdown 包括总览、结构分段、按重要度排序的人物及弧光/关系/证据、人物关系表、剧情线与事件、伏笔、分组设定和章节概要。引用翻译成人名；空字段省略；文本与表格内容转义。
- JSON 信封为 `format=xumai-board`、`version=1`、`exported_at`、`board`。包含完整 Board（含用户笔记与证据摘录），不包含章节正文和抽取缓存。
- `POST /api/books/import-board` 接收 multipart `file`。检查版本、卡片编号唯一性、引用类型及章节范围；所有卡片编号重建，人物、剧情线和章节引用一起重映射。
- 导入用单事务写入新作品，保留 `origin`、`user_edited` 和分析内容。结果书固定为 `ready`、`is_demo=false`，不恢复历史运行任务；书籍编号、时间戳重新生成。单独导入两次也不会覆盖任何原书。
- 按真实正文是否存在决定能否拆解；示例、备份和删除全部章节后的作品均不能排入空拆解任务。
- 读取 Board 使用同一数据库快照，避免导出期间的编辑混入不同时间的数据。

新增 `server/export.py`、`tests/test_export.py`；调整 api/store/schemas 和前端接口文件，并扩展账户隔离测试覆盖导出接口。

## 契约与界面接入

| 变化 | 前端已同步 | Claude 后续接入 |
| --- | --- | --- |
| `RuntimeInfo.auth_mode`、`AuthCredentials`、`User` | `api.me/register/login/logout` | 账户模式下的登录/注册/登出入口、401 处理 |
| `BoardExport` 信封 | 同名 TypeScript 类型 | JSON 文件选择入口 |
| 导出与导入接口 | `api.exportUrl`、`api.importBoard` | 下载按钮、导入成功后的导航 |
| 422 错误不再回显输入 | 原请求封装已支持字符串 `detail` | 按返回的中文提示展示 |

默认继续用 `local`，在账户界面接入前不要把启用 accounts 当成完整用户流程。开发代理需保留浏览器 Host；非浏览器 API 调用也需提供同源 Origin。无正文的导入书不能重新拆解，前端仍需相应禁用入口并解释原因；服务器已返回 409。

`server/schemas.py` 的新增字段均同步到 `web/src/api.ts`；未增加第三方依赖。既有 runtime 精确字典断言仅增加 `auth_mode=local`，其他基线断言未放宽。

## 验证记录

使用原项目已有虚拟环境；前端复用已有 node_modules。所有测试隔离到临时数据库，禁止读取 `.env`、发出真实模型请求或调用 Codex CLI。

| 检查 | 结果 |
| --- | --- |
| 原阶段分支 `python -m pytest -q` | 319 passed，0 failed，0 skipped |
| T4 全量 `python -m pytest -q` | 336 passed，0 failed，0 skipped |
| T4+T5 全量 `python -m pytest -q` | 360 passed，0 failed，0 skipped（40.04 秒） |
| `python -m compileall -q server` | 通过 |
| `cd web` 后 `npx tsc --noEmit`、`npx vite build` | T4、T4+T5 均通过 |
| `git diff --check` | 通过 |

新增回归包括：账户生命周期/过期/续期/限流/跨站拒绝、所有带 book_id 接口的跨账户与匿名访问、每用户示例、两格式导出、JSON 往返、用户卡片保护、非法文件与引用拒绝、原子回滚、UTF-8 文件名、账户内导入与下载续期。接口覆盖集合与 OpenAPI 对比，新增接口漏测会失败。

开发中两次红测均为新测试对现有行为的错误假设：路由集合改由 OpenAPI 枚举；示例人物实际含外貌，改为逐字段统计非空值数量。修正后重新全量运行，未跳过测试或削弱业务断言。

依赖仍有 1 条 Starlette TestClient/httpx 弃用警告；未屏蔽，也未因此更换依赖。本次没有浏览器验收、真实模型评测、真实小说 DOCX/PDF 验收或 GitHub CI 结果，不将这些写成通过。

## 待完成事项

1. Claude 审查并按 T4 → T5 顺序合入阶段分支，再接登录和导入/导出界面。
2. 确认分章修正接口的全部操作有界面入口，补移动端与键盘操作实测。
3. 用获授权样本进行真实长书效果评测、DeepSeek 对照和真实 DOCX/PDF 导入验收。本次不产生模型费用。
4. 阶段收口后再推送并开 Draft PR、验证 Windows/Ubuntu CI。本次按任务书不 push、不合并。

导出示例前 80 行见 [T5_EXPORT_SAMPLE.md](tasks/T5_EXPORT_SAMPLE.md)。分支与提交见 [PROGRESS.md](../PROGRESS.md)。
