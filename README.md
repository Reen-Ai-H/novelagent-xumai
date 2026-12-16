# 叙脉 · 把一本小说看透

导入一本小说，大模型读完全文，把人物、关系、剧情线、事件、伏笔和设定摊开在一张图上，每张卡片都可以手动修改。

**在线演示**（纯静态，只含《红楼梦》前十八回示例，不能导入）：[GitHub Pages](https://reen-ai-h.github.io/novelagent-xumai/) · [腾讯云](https://xvmai-d1grww3kw98852ee1-1327945068.tcloudbaseapp.com/xumai/)（首次访问需点「确定访问」）

## 使用流程

1. **导入**：上传 TXT、Markdown、DOCX、EPUB、PDF（需带文字层）或粘贴正文，选择「参考作品 / 我的作品」。
2. **核对分章**：核对自动切章结果，确认后才开始调用模型。
3. **拆解**：后台逐章阅读，可离开页面；中断后利用单章缓存续跑。
4. **看与改**：从故事脉络图进入人物、关系、剧情、伏笔、设定与章节，点开卡片即可编辑。用户改过或手建的卡片会在重新拆解时保留。

## 快速开始

在仓库根目录执行，命令与 [重构说明](docs/REBUILD.md#4-本地运行) 一致。

```bash
uv venv .venv
uv pip install --python .venv/Scripts/python.exe -r requirements.txt   # macOS/Linux 用 .venv/bin/python
cd web && npm install && npm run build && cd ..
.venv/Scripts/python.exe -m uvicorn server.main:app --host 127.0.0.1 --port 8000
```

访问 <http://127.0.0.1:8000>。macOS/Linux 的虚拟环境解释器为 `.venv/bin/python`。前端开发时另开终端执行 `cd web && npm run dev`，访问 5173，由 Vite 将 `/api` 代理到后端。

## 模型配置

参照 [.env.example](.env.example) 在本地配置 `.env`。支持 OpenAI 兼容接口、DeepSeek 和本机已登录的 Codex CLI，通过 `LLM_PROVIDER` 切换；不配置 Key 时会尝试使用本机 Codex CLI，仅供本地调试。调用模型需要可用的配置。密钥与导入正文留在本地，勿提交到仓库。

## 目录结构

```text
server/                 FastAPI、SQLite、导入、模型出口与拆解管线
web/                    React + Vite + TypeScript 前端
tests/                  离线 pytest 测试，使用临时数据库和假模型
scripts/                拆解效果评测脚本（会调用真实模型，手动运行）
docs/REBUILD.md         现役架构、设计系统与运行说明
docs/DECISIONS.md       产品决定
docs/tasks/             任务书
.github/workflows/      Ubuntu / Windows CI
.xumai_data/            本地 SQLite 数据（运行时创建，不入库）
```

## 验证与文档

```bash
uv pip install --python .venv/Scripts/python.exe -r requirements-dev.txt
.venv/Scripts/python.exe -m pytest -q
.venv/Scripts/python.exe -m compileall -q server
cd web && npm ci && npx tsc --noEmit && npx vite build
```

测试不读取 `.env`、不调用真实模型、不发送真实网络请求。CI 使用 Python 3.12、Node LTS，在 Ubuntu 与 Windows 上运行同一套检查。

[文档索引](docs/README.md) · [重构说明](docs/REBUILD.md) · [产品决定](docs/DECISIONS.md) · [任务书](docs/tasks/README.md) · [阶段状态](PROGRESS.md) · [阻塞记录](BLOCKED.md)
