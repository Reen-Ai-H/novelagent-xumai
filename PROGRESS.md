# 当前任务进度

## 本地项目清理（2026-12-16）

- 删除 `docs/history/`（21 份旧版文档）、已被整体替代的旧决定、阶段 28–32 的进度与阻塞流水；均可从提交 `9e049a9` 找回。
- 删除无引用代码：`styles.css` 旧页头样式、`scenes.ts` 未用参数、`main.py` 未用导入、`runner.py` 未用变量。
- 更新 README（导入格式、在线演示）、REBUILD（接口列表、T4/T5 状态）、任务表与 BLOCKED。
- 验证：`python -m pytest -q` → 319 passed；`compileall`、`npx tsc --noEmit`、`npx vite build`、`npm run build:tencent` 通过；Markdown 本地链接无断链；真实后端下实看书架与作品页，控制台无报错。
- 未动：`.xumai_data/`、各任务 worktree。线上两个演示站未重新发布（本次改动不影响显示）。

## 腾讯云静态演示站与分支同步（2026-12-16）

- 腾讯云 CloudBase：https://xvmai-d1grww3kw98852ee1-1327945068.tcloudbaseapp.com/xumai/ ，内容同 GitHub Pages 演示站。新增 `npm run build:tencent`，并为 `/shelf`、`/book/b_demo_hlm` 生成入口文件，直接打开或刷新不再 404。
- 验证：`npm run build:tencent` 通过；上传 401 个文件全部成功；线上 HTML / JS / CSS 与本地逐项 SHA-256 一致；浏览器实看首页、书架、作品页，无资源加载失败；同一环境根路径的内容部署前后一致。
- 已推送此前只在本地的 `codex/stage-33-t4-accounts`、`codex/stage-33-t5-export`（尚未合入本分支）。
- 未做：本轮未跑 pytest（后端未改动）；GitHub Pages 未重新发布；未绑定自定义域名；未开 PR。

## 路演版前端与在线演示站（2026-11-29）

- 分支：`claude/roadshow-demo`（基于阶段 33 分支，已推送）。
- 首页重做为滚动叙事（字粒场五幕 + 可当场修改的人物卡 + 管线说明 + 书架），书架移到 `/shelf`；作品页加搜索面板、拆解回放、标签动效与快捷键。
- 在线演示站：GitHub Pages `gh-pages` 分支，https://reen-ai-h.github.io/novelagent-xumai/ ，纯静态、无后端，只能浏览与修改示例。
- 真实命令结果：`python -m pytest -q` → 319 passed；`compileall` 通过；`npx tsc --noEmit`、`npx vite build`、`npx vite build --mode pages` 通过；`git diff --check` 通过。浏览器实看 1440×900 与 375×812：首页五幕、改卡片、管线、书架、作品页、回放、搜索，控制台无报错。
- 未做：未在真实后端模式下用新导入的书跑一遍完整拆解（后端代码未改动）；未开 PR。

## 阶段 33：收缩为「拆书」并整体重构（进行中，2026-11-11）

- 决策：范围收缩为小说拆解与设定管理，不做 AI 写正文；旧实现整体替代。见 `docs/DECISIONS.md` 最后一节与 `docs/REBUILD.md`。
- 诊断：旧拆解引擎（`app/core/deconstruction_depth.py` 等约 3300 行）是纯正则规则，从未调用大模型，是效果不达预期的根因；另有大量为 AI 写作服务的事务/锁复杂度。
- 分支：`codex/stage-33-deconstruction-rebuild`（其提交已随 `claude/roadshow-demo` 推送到 GitHub）。
- 已完成（Claude）：
  - 新后端骨架 `server/`：数据契约、SQLite 存储、导入切章、三通道模型客户端（openai / deepseek / codex）、五阶段拆解管线、HTTP 接口、示例作品（《红楼梦》前十八回）。
  - 新前端 `web/`：书架、导入、分章确认、进度、总览（故事脉络图）、人物、关系图、剧情、伏笔、设定、章节、阅读器、六种卡片的编辑抽屉。
  - 文档：`docs/REBUILD.md`、`docs/tasks/` 五份任务书、`AGENTS.md`。
- 真实命令结果：
  - 假模型端到端冒烟（导入 → 拆解 → 编辑 → 重新拆解保留用户修改 → 删除）通过。
  - `cd web && npx tsc --noEmit && npx vite build` 通过。
  - 浏览器 1440×900 实看书架、总览、人物、关系、剧情、伏笔、人物档案与编辑表单、导入确认页，控制台无报错。
  - 真实模型：经本机 Codex CLI（`gpt-6.1-sol`）对 3 章原创小样本跑通完整管线，226 秒；6 人物 / 9 关系 / 4 剧情线 / 12 事件 / 6 伏笔 / 10 设定，别名合并与伏笔配对正确。
- Codex 交付（`gpt-6.1-sol`，各自独立 worktree）：T1 清理旧实现 + pytest 套件 + CI、T2 DOCX/EPUB 与分章修正接口、T3 长书管线加固与评测脚本，均已审查合入。Codex 沙箱无法启动 Python，三项的测试都由 Claude 复跑；复跑发现并修正 1 条错误断言、3 处合并后的行为不一致。
- 之后由 Claude 追加：PDF 导入（pypdf，含折行还原与扫描版提示）；视觉整体改为「墨夜」（夜山页头、发光脉络图、关系星图、进度格子）。
- 最新真实命令结果：`python -m pytest -q` → 314 passed；`cd web && npx tsc --noEmit && npx vite build` 通过；浏览器实看书架、页头、总览、人物、关系，控制台无报错。
- 尚未完成：T4 账户、T5 导出的后端候选已完成，待审查合入，界面未接；未用 DeepSeek 实测；未用真实 DOCX/PDF 小说文件实测（只有自造夹具）；T3 的评测脚本未用真实模型跑过；移动端只做了基本退化。

阶段 28–32 属于已移除的旧实现，记录见 Git 历史：`git show 9e049a9:PROGRESS.md`。
