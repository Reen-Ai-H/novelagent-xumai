# T3 管线加固

## 目标

`server/pipeline/runner.py` 目前是能跑通的第一版，适合几十章的书。要让它在**上百万字、上千章的网文**上也稳定、不超上下文、失败可恢复，并提供一个评测脚本，方便之后调提示词和从 GPT 切到 DeepSeek 时对比效果。

## 先读

`docs/REBUILD.md` 第 2 节「拆解管线」、`server/pipeline/runner.py`、`server/pipeline/prompts.py`、`server/llm.py`。

## 要做的事

1. **长章切窗**：`_window` 现在是「头 70% + 尾 30%」硬截断，会丢信息。改为：章节超过 `chapter_char_limit` 时按段落边界切成多个窗口，逐窗抽取，再在代码里合并成一份单章 extraction（人物按名字合并 facts，事件按顺序拼接，summary 交给一次很短的合并调用或直接拼接后截断——选更省钱的方案并说明理由）。
2. **长书分批综合**：`_cast` / `_plot` / `_threads` 现在把全书笔记塞进一次调用。加入字符预算（新配置 `synthesis_char_budget`，默认 60000）：
   - 超预算时分批：每批综合出中间结果，再对中间结果做一次归并调用（map-reduce）。归并提示词写在 `prompts.py` 新增的常量里，风格与现有提示词一致。
   - cast 归并的关键是**跨批别名合并**：批次之间要把已确定的人物名单（含别名）传给下一批。
   - plot 分批时，事件编号保持全局唯一（现有 `E{章}-{序}` 即可），归并时只合并剧情线，不重新发明事件。
3. **单章失败隔离**：现在任何一章失败整个任务失败。改为：单章重试耗尽后记录为「未读完」，继续其他章节；失败章节数不超过总数的 5%（且不超过 10 章）时任务仍然完成，`Job.message` 写明「有 N 章未读完」，`ChapterDigest.summary` 留空；超过阈值则任务失败。不可重试错误（Key 无效等）仍然立即终止。
4. **事件数量控制**：千章书会有几千个事件，脉络图会糊。在 finalize 阶段，当事件总数超过 `max(120, 章节数 × 1.2)` 时，按 `weight` 保留高分事件，但保证每条剧情线的首尾事件、每章至少一个事件（若该章有）不被删。
5. **限流友好**：`call_with_retry` 遇到 429 时指数退避并带抖动；`OpenAICompatLLM` 复用一个 `httpx.AsyncClient`（应用关闭时释放）。
6. **费用预估接口**：`GET /api/books/{id}/estimate` 返回 `{ chapters, chars, calls, prompt_tokens_estimate }`（按 1 汉字 ≈ 0.7 token 粗估，说明是估算）。在 `server/schemas.py` 加响应模型并同步 `web/src/api.ts` 类型。
7. **评测脚本** `scripts/eval_pipeline.py`：
   - 用法：`python scripts/eval_pipeline.py <小说.txt> [--provider codex|openai|deepseek] [--out report.md]`。在临时数据目录里导入、跑完整管线、输出一份 Markdown 报告：耗时、调用次数、token、各类卡片数量、人物表（名字/别名/定位/出场章数）、剧情线及其事件数、未配对伏笔数，以及自动体检项——证据引用的原文命中率、引用了不存在人物的关系/事件数、出场章节为空的人物数、没有任何事件的剧情线数、被校验丢弃的条目数（需要 runner 把丢弃计数暴露出来）。
   - 这是手动工具，会发真实请求，不进 CI；但其统计函数要有单元测试（喂一份假的 Board）。
8. **测试**（`tests/test_pipeline_scale.py`）：用假模型模拟 300 章的书，断言综合阶段确实分批且每次调用的输入不超预算；跨批别名合并成同一人物；长章被切成多窗且结果合并；单章失败在阈值内任务完成、超阈值任务失败；事件裁剪保留规则；429 退避（把 sleep 打桩，不真等）。

## 可改范围

`server/pipeline/`、`server/llm.py`、`server/config.py`、`server/api.py`（仅 estimate 接口）、`server/schemas.py`（仅新增模型）、`web/src/api.ts`（仅类型与方法）、`scripts/`、`tests/`。提示词：允许新增归并用常量；现有四段提示词的字段名不改，措辞尽量不动。

## 验收

- 假模型下 300 章、每章 5000 字的书能跑完，综合阶段单次调用输入不超过预算。
- 现有行为不回退：短书的结果结构与改动前一致。
- 评测脚本在 `--provider codex` 下对一份 3 章的小样本真实跑通一次，把生成的报告贴在交付说明里。
