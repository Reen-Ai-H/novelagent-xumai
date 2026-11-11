# T2 导入增强

## 目标

用户手里的小说文件五花八门。导入这一步要做到：常见格式都能进、章节切得准、切错了能在开始拆解前改正。分章错了，后面的拆解全错，所以这一步的准确度直接决定产品口碑。

## 现状

`server/ingest.py` 只支持 TXT / Markdown，切章是一条正则；`POST /api/books` 导入后状态为 `draft`，用户在确认页看到章节列表，但不能改。

## 要做的事

1. **DOCX 与 EPUB**：在 `decode_upload` 里按扩展名分派。两者都是 zip + XML，**只用标准库**（`zipfile`、`xml.etree.ElementTree`、`html.parser`）解析，不引入第三方包。
   - DOCX：读 `word/document.xml`，按段落输出；样式为 Heading/标题 的段落要保留为独立一行，便于切章。
   - EPUB：读 `META-INF/container.xml` → OPF → 按 spine 顺序取 XHTML，去标签转纯文本；`h1`–`h3` 保留为独立行。若 EPUB 本身章节结构清晰（每个 spine 文件一章且有标题），优先直接用它的章节划分，而不是合并后再用正则切。
   - 损坏的压缩包、加密文件、解压后超过 200MB（zip 炸弹）都要报清楚的中文 `IngestError`。
2. **切章规则加固**（`split_chapters`）：
   - 补充常见写法：`第一卷 xxx` 与 `第一章 xxx` 并存时以「章」为切分单位、卷名并入其后第一章的标题前缀；`001 标题`、`1. 标题`、`【第一章】`、`Chapter One`、`卷一`、`正文 第一章`；标题行前后带 `=`、`-`、`*` 装饰。
   - 防误判：正文里的「第一次」「第二天」不是标题；标题行长度上限；连续两个标题之间正文过短（<30 字）时视为目录页并丢弃目录。
   - 去除常见广告尾巴与网站水印行（如「本书由…整理」「更多精彩…」），规则保守，只删整行匹配的。
   - 超长章节（>3 万字）不强行再切，但在返回里标记，供前端提示。
3. **分章修正接口**（只在 `draft` 状态可用，其余状态返回 409）：
   - `PATCH /api/books/{id}/chapters/{n}`：改标题。
   - `POST /api/books/{id}/chapters/{n}/merge`：与下一章合并。
   - `POST /api/books/{id}/chapters/{n}/split`：body `{ "offset": int }`，在正文第 offset 个字符处拆成两章，新章标题可选。
   - `DELETE /api/books/{id}/chapters/{n}`：删除（如误识别的目录页）。
   - 操作后章节序号重新连续编号，`books.chapter_count / word_count` 同步。在 `server/store.py` 加对应方法，单事务完成。
4. **导入响应补充**：`Book` 增加可选字段 `warnings: list[str]`（如「未识别到章节标题，已按长度切分」「第 12 章超过 3 万字」），只在导入响应里填。同步 `web/src/api.ts` 的类型。
5. **测试**（`tests/test_ingest_formats.py`、`tests/test_chapter_edit.py`）：在测试里用 `zipfile` 现场构造最小 DOCX/EPUB 夹具，不提交二进制文件；切章规则每条正例和反例都有用例；四个修正接口的成功与 409/404/422 路径。

## 可改范围

`server/ingest.py`、`server/store.py`（新增章节编辑方法）、`server/api.py`（新增接口与导入响应）、`server/schemas.py`（`Book.warnings` 与请求体模型）、`web/src/api.ts`（仅类型与 `api` 对象里的新方法）、`tests/`。

## 验收

- 用自造的 TXT（GBK）、DOCX、EPUB 三种夹具各导入一次，章节数与标题符合预期。
- 给出一份至少 20 条的切章用例表（输入片段 → 期望章节标题列表），全部通过。
- 上传 zip 炸弹和改了扩展名的非法文件，接口返回 422 与可读的中文提示，服务不崩。
