# T1 清理旧实现与测试基建

## 目标

仓库里只留下新产品（`server/` + `web/`），并给新后端配上可信的自动化测试和 CI。完成后，任何人 clone 下来不会再被旧代码和旧文档误导。

## 背景

旧实现（独立创作、AI 导演台、规则拆解引擎）已被 `docs/DECISIONS.md` 2026-11-11 一节整体替代。它们仍完整保留在 `main` 分支历史中，本分支上直接删除即可，不需要兼容层。

## 要做的事

1. **删除旧实现**（`git rm`）：`app/`、`core/`、`schemas/`、`frontend/`、`tests/`（全部旧测试与 `browser_*`、`run_quality_gates.py`）、根目录 `main.py`、`config.py`、`fix.md`、`teachme.md`、`design-prototypes/`、`docs/assets/`。
2. **归档旧文档**：把 `docs/` 下除 `REBUILD.md`、`DECISIONS.md`、`README.md`、`tasks/` 以外的文件和目录移到 `docs/history/legacy-v1/`（`git mv`）。`docs/history/` 里已有的文件保持不动。然后重写 `docs/README.md`：只保留一张现役文档表（REBUILD、DECISIONS、tasks）和一句「旧版文档在 history/legacy-v1，仅供回溯」。
3. **重写根 `README.md`**：产品一句话、四步主流程、快速开始（照抄 `docs/REBUILD.md` 第 4 节命令）、模型配置说明（指向 `.env.example`）、目录结构、文档链接。不放截图（之后由 Claude 补）。
4. **清理 `.gitignore`**：去掉 `.novel_*` 等旧条目，保留 `.env*`、`.venv/`、缓存、`.xumai_data/`、`web/node_modules/`、`web/dist/`、`.claude/`。
5. **后端测试套件**（pytest，放在 `tests/`）：
   - `tests/conftest.py`：`fake_llm` 夹具（可按 system 提示词关键字返回预设 JSON，并记录调用）、`app`/`client` 夹具（临时数据目录）、`run_pending(app)` 帮助函数（`claim_job` + `run_job` 跑完一个任务）。
   - `test_ingest.py`：UTF-8/GB18030/UTF-16 解码；「第X章 / 第X回 / Chapter N / 序章 / 楔子」切章；无标题时按长度切；空文本与不支持的扩展名报 `IngestError`；`guess_title`。
   - `test_store.py`：建书、board 往返、卡片增删改、`patch_card` 非法值报错、`publish_analysis` 保留用户改过和手建的卡片、任务排队/认领/取消、删除作品级联。
   - `test_api.py`：每个接口的成功路径与 404/409/422；示例书不可重新拆解；导入 → 核对 → 拆解 → board 的完整流程。
   - `test_pipeline.py`：正常跑通；单章结果缓存后续跑不重复调用；模型返回坏条目时被丢弃而不是整本失败；别名映射到同一人物 id；不在原文里的 quote 不成为证据；重新拆解保留用户修改且不产生同名重复；取消后不发布结果；模型不可用时任务失败且错误信息是中文。
   - `test_llm.py`：`parse_json` 对围栏、前后闲话、非对象的处理；`OpenAICompatLLM` 对 401/429/500/畸形响应的错误分类（用 `httpx.MockTransport`，需要时给 `OpenAICompatLLM` 加一个可选的 `transport` 构造参数）；`call_with_retry` 只重试可重试错误。
   - `test_demo.py`：示例种子能通过全部 schema 校验，且所有卡片里引用的人物 id、剧情线 id、章节号都真实存在。
6. **CI**（`.github/workflows/ci.yml`）：Ubuntu + Windows，Python 3.12 + Node LTS；步骤为安装依赖 → `pytest -q` → `compileall` → `cd web && npm ci && npx tsc --noEmit && npx vite build`。新增 `requirements-dev.txt`（pytest）。
7. **更新 `AGENTS.md`** 的「技术与命令」「数据与安全硬约束」两节，使其与新结构一致（测试命令改为 pytest；本地数据目录改为 `.xumai_data`；去掉独立创作 / AI 写作相关条目；保留「不提交密钥、不调用真实模型做自动化测试、不用 skip 造通过」）。

## 可改范围

上面列出的删除/移动路径、`tests/`、`.github/`、`README.md`、`docs/README.md`、`AGENTS.md`、`.gitignore`、`requirements-dev.txt`。`server/` 里只允许为可测试性做最小改动（如注入 transport），发现的 bug 请修掉并在交付说明里列出。

## 验收

- `git ls-files` 中不再有 `app/`、`core/`、`schemas/`、`frontend/`、`design-prototypes/`。
- `python -m pytest -q` 全绿，无 skip；测试数量不少于 45。
- 删除任一被测行为的实现（自行抽查 3 处）时，对应测试会失败。
- `web/` 构建通过；CI 配置里的每条命令都在本地真实跑过。
