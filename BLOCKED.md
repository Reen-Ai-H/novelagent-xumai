# 当前阻塞与待定事项

更新于 2026-12-16。实现阻塞：无。

## 待处理

- **T4 账户、T5 导出**：后端候选在 `codex/stage-33-t4-accounts`、`codex/stage-33-t5-export`（T5 已包含 T4），待 Claude 审查合入；登录、导出和 JSON 导入的界面还没接。交付说明见 T5 分支的 `docs/REBUILD_REVIEW.md`。
- **效果验收**：未用 DeepSeek 实测；未用真实 DOCX / PDF 小说实测；`scripts/eval_pipeline.py` 未用真实模型跑过。
- **合入主线**：`main` 仍是旧实现，`claude/roadshow-demo` 尚未开 PR。

## 待用户确认

- 调效果期间用哪种方式接 GPT：填 `OPENAI_API_KEY`（快，按量计费），或继续借用本机 Codex CLI 登录态（零配置，单次调用约 40–70 秒）。
- 腾讯云演示站是否绑定已备案的自定义域名；不绑定则首次访问有「风险提醒」确认页。

阶段 32 及以前的阻塞记录见 Git 历史：`git show 9e049a9:BLOCKED.md`。
