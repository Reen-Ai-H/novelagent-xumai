# 叙脉项目规则

## 一句话定位

叙脉是「拆书」工具：导入一本小说，大模型读完全文，把人物、关系、剧情线、伏笔和设定摊开在一张图上，每张卡片都可以手动修改。标语「把一本小说看透」。不做 AI 写正文。

## 现役入口

- 架构、设计系统、运行方式、分工：[docs/REBUILD.md](docs/REBUILD.md)
- 产品决定：[docs/DECISIONS.md](docs/DECISIONS.md)（以最后一节为准）
- Codex 任务书：[docs/tasks/README.md](docs/tasks/README.md)
- 阶段状态：[PROGRESS.md](PROGRESS.md)、[BLOCKED.md](BLOCKED.md)

`docs/` 下其余文件与 `app/`、`core/`、`schemas/`、`frontend/`、旧 `tests/` 属于已被替代的旧版，任务 T1 完成前暂留在仓库里，不要参考、不要修改、不要让新代码依赖它们。

## 技术与命令

- 后端：Python、FastAPI、Pydantic、SQLite（标准库 sqlite3）、httpx；包在 `server/`，入口 `server/main.py`。
- 前端：React + Vite + TypeScript，在 `web/`。
- 环境：`uv venv .venv`；`uv pip install --python .venv/Scripts/python.exe -r requirements.txt`（macOS/Linux 用 `.venv/bin/python`）。
- 测试：`.venv/Scripts/python.exe -m pytest -q`。
- 静态检查：`python -m compileall -q server`；`cd web && npx tsc --noEmit && npx vite build`；`git diff --check`。
- 启动：`python -m uvicorn server.main:app --host 127.0.0.1 --port 8000`（先 `cd web && npm run build`）。

## 数据与安全硬约束

- `.env` 及真实密钥绝不读取后输出、提交或写入报告；只维护无值的 `.env.example`。
- `.xumai_data/` 是本地数据，禁止删除、批量改写或提交。
- 用户导入的小说正文只存在本地数据库，不进仓库、不进日志、不进错误信息。
- 自动化测试使用假模型，不调用真实模型或任何付费服务，不读 `.env`。
- 用户改过或手建的卡片，任何自动流程都不得覆盖。
- 不新增真实支付、分享发布、AI 续写/改写正文或生产部署，除非 `DECISIONS.md` 有新决定。

## 协作与交付

- 产品决策先写 `docs/DECISIONS.md`，再同步 `docs/REBUILD.md`。
- `server/schemas.py` 是唯一数据契约，改动必须同步 `web/src/api.ts`。
- 分工：Claude 负责架构、契约、`web/src/` 界面与样式、提示词方向和审查；Codex 按任务书实现，不改界面。
- 不用 skip、放宽断言、吞异常或假数据制造通过；每轮记录真实命令结果。
- 阶段分支 `codex/stage-33-deconstruction-rebuild`；每个 Codex 任务在自己的 worktree 和 `codex/stage-33-t<N>-<主题>` 分支上提交，由 Claude 审查后合入阶段分支。阶段完成后推送并开 Draft PR，在 `PROGRESS.md` 记录分支、提交和 PR。
