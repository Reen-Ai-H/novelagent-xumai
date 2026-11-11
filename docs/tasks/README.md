# Codex 任务书

每份任务书自包含：先读 `AGENTS.md` 和 `docs/REBUILD.md`，再读对应任务书即可开工。

## 共同规则

- 只改任务书「可改范围」里的路径。`server/schemas.py` 是公共契约：需要改它时，在交付说明里单独列出改了什么字段，并同步 `web/src/api.ts` 的类型（只改类型，不动界面）。
- 不动 `web/src/` 下的界面与样式（前端由 Claude 负责）；不动 `server/pipeline/prompts.py` 的措辞，除非任务书明确要求。
- 测试一律用假模型（实现 `server.llm.LLM` 协议的 fake），不发真实网络请求，不读 `.env`。用 `create_app(Settings(XUMAI_DATA_DIR=tmp, XUMAI_SEED_DEMO=False), llm=fake, worker=False)` 建隔离应用。
- 不用 skip、放宽断言或吞异常制造通过。面向用户的错误信息用中文，且不得包含 Key、提示词或模型原始输出。
- 不新增重量级依赖；能用标准库就用标准库。新增依赖必须写进 `requirements.txt` 并在交付说明里说明理由。
- 完成标准：`python -m pytest -q` 全绿、`python -m compileall -q server` 通过、`git diff --check` 干净；在自己的分支上提交，不 push、不合并。
- 交付说明（最后一条消息）写清：改了哪些文件、新增哪些测试、真实跑过的命令与结果、没做完或有疑问的地方。

## 任务

| 任务 | 分支 | 依赖 |
| --- | --- | --- |
| [T1 清理旧实现与测试基建](T1_CLEANUP_AND_TESTS.md) | `codex/stage-33-t1-cleanup-tests` | 无 |
| [T2 导入增强](T2_INGEST.md) | `codex/stage-33-t2-ingest` | 无 |
| [T3 管线加固](T3_PIPELINE_HARDENING.md) | `codex/stage-33-t3-pipeline` | 无 |
| [T4 账户与隔离](T4_ACCOUNTS.md) | `codex/stage-33-t4-accounts` | T1 |
| [T5 导出](T5_EXPORT.md) | `codex/stage-33-t5-export` | T1 |

## 本轮交付状态（2026-11-11）

T1–T3 已合入阶段分支。T4 候选 `e6d13a3`，T5 候选 `80cdebc`；T5 分支基于 T4，审查与合入顺序为 T4 → T5。两项均有独立 worktree，未 push、未合并。重构盘点、真实检查结果及界面待办见 [交付说明](../REBUILD_REVIEW.md)，Markdown 导出前 80 行见 [示例](T5_EXPORT_SAMPLE.md)。
