# 知识管理（Obsidian 风格 Markdown 知识库）

`inno-scout` 内置一个 **Obsidian 风格**的知识管理模块：没有独立的“知识库”实体，也不依赖数据库表或向量索引，而是直接在数据目录下维护一棵**纯文件夹树 + Markdown（`.md`）笔记**。你可以把内部规范、运维手册、合同模板、红线条款等材料上传进来，由 AI 蒸馏为结构化 Markdown，再把文件夹或单篇笔记**挂载**到巡查项目与合同审查任务中，让 Agent 在研判时自动参考这些企业知识。

代码位于 `src/inno_scout/knowledge/`：

```text
src/inno_scout/knowledge/
├── models.py      # KnowledgeNode / KnowledgeNote / KnowledgeMountSummary
├── store.py       # KnowledgeStore：目录树、笔记读写、路径守卫、挂载解析
└── extractor.py   # KnowledgeExtractor：材料文本提取 + AI 蒸馏 + 确定性兜底
```

## 设计理念

- **文件即知识**：所有内容都是真实存在于磁盘上的目录与 `.md` 文件，可用任何编辑器、Git 或同步工具直接管理，不锁定在应用内。
- **无“知识库”概念**：不提供创建/切换知识库的层级，整个 `knowledge/` 目录就是唯一的根（vault）；用文件夹（Obsidian 中的文件夹式组织）表达分类。
- **元数据写在 frontmatter 中**：标题、摘要、标签、来源文件、是否 AI 提取、更新时间都以 YAML frontmatter 保存在笔记文件头部，而不是另存一份数据库记录。
- **为 AI 消费而设计**：上传材料会被整理成带清晰分级标题、摘要和“AI 执行指引”的 Markdown，便于直接注入 Agent 上下文。
- **安全路径守卫**：所有路径都必须是相对于根目录的 POSIX 相对路径，拒绝绝对路径、反斜杠、`.` / `..`、隐藏文件/目录、首尾空白片段与空字节；写入使用临时文件 + 原子替换，避免半写文件。

### 存储位置

- 根目录 = `<data_dir>/knowledge/`，即 `STATE_DB_PATH` 所在目录下的 `knowledge/` 子目录。
  - 本地默认：`.data/knowledge/`
  - Docker Compose：`/app/data/knowledge/`（位于持久化的 `scout_data` 卷内）
- Web 控制面与合同审查服务各自以同一数据目录构造 `KnowledgeStore`，因此共享同一棵目录树。

### 目录树与笔记模型

- 目录树只展示文件夹与 `.md` 文件：文件夹在前、文件在后，按名称（不区分大小写）排序；**空文件夹也会保留**；隐藏文件/目录与符号链接会被忽略。
- 笔记路径可省略 `.md` 后缀，`KnowledgeStore` 会自动补全。
- 笔记读取时：
  - 以 `---` 或 `...` 结束的 YAML frontmatter 会被拆分解析；没有 frontmatter 或 YAML 解析失败时安全降级为纯正文。
  - `tags` 支持 YAML 列表或逗号/中文逗号/空白分隔的字符串，并自动去重。
  - `updated_at` 为空时回退为文件修改时间（UTC ISO 8601）。
  - `title` 为空时回退为文件名（不含扩展名）。

标准 frontmatter 字段：

| 字段 | 说明 |
| --- | --- |
| `title` | 笔记标题 |
| `summary` | 2–3 句核心摘要 |
| `tags` | 关键词标签列表 |
| `source_filename` | 原始上传材料文件名 |
| `ai_extracted` | 是否由 AI 蒸馏生成（确定性兜底为 `false`） |
| `updated_at` | 更新时间（ISO 8601） |

## 材料上传与 AI 提取

入口为 Web 控制台的「知识管理」视图，底层调用 `POST /api/knowledge/extract`。典型流程：

1. **上传材料**：支持 `.docx`、`.pdf` 以及纯文本类文件（`.md` / `.markdown` / `.txt` / `.yaml` / `.yml` / `.json` / `.csv` / `.log` / `.ini` / `.conf`；其他后缀按 UTF-8 文本安全解码）。也可以直接传 `raw_text` 或文件内容的 Base64（`content_base64`）。
2. **文本提取**（`KnowledgeExtractor.extract_text`）：
   - `.docx`：按文档顺序提取段落与表格（表格转为 Markdown 表格行）；
   - `.pdf`：逐页提取文本（`pypdf`）；
   - 其余：UTF-8 解码（`errors="replace"`）。
   若未提取到任何文本会直接报错。
3. **AI 蒸馏**（PydanticAI Agent）：当 `use_ai=true`、未开启 `MOCK_AI` 且配置了 `LLM_API_KEY` 时，调用 PydanticAI `Agent`（`output_type=str`，`temperature=0.2`，`retries=1`，复用 `LLM_API_KEY` / `LLM_BASE_URL` / `LLM_MODEL`）把原始文本蒸馏为一份完整 Markdown：
   - 开头必须包含 YAML frontmatter（`title` / `summary` / `tags` / `source_filename` / `ai_extracted: true` / `updated_at`）；
   - 正文建议包含 `## 核心摘要`、`## 关键实体、配置与术语`、`## 规则、红线与约束`、`## AI 执行指引` 等结构化章节；
   - 要求忠实保留事实、数值、配置项与约束条款。
   返回结果会自动剥离代码围栏、规整 frontmatter 字段（`ai_extracted` 强制为 `true`，`updated_at` 刷新为当前时间），缺失的标题/摘要/标签会从正文或用户提示中补齐。
4. **确定性兜底**：以下任一情况会跳过或回退到 `deterministic_markdown()`，把原文整理成带 YAML frontmatter 的 Markdown（`# 标题` + `## 摘要` + `## 关键要点` + `## 结构化正文`，`ai_extracted=false`）：
   - `MOCK_AI=true`，或未配置 `LLM_API_KEY`（`KnowledgeExtractor` 自动判定为 mock 模式）；
   - 请求显式传入 `use_ai=false`；
   - LLM 调用抛异常、返回空内容或只有 frontmatter 没有正文。
5. **落盘**：建议文件名由来源文件名经 slug 化生成（保留字母/数字/中文/点/连字符，合并连续连字符，最长 60 字符，兜底 `knowledge-note.md`）；请求可用 `target_name` 指定文件名、用 `folder` 指定目标文件夹（自动创建父目录），最终保存为 `folder/target_name.md`。

### 编辑与 AI 再蒸馏

- **Web UI 编辑**：在知识管理界面中直接查看/编辑 Markdown 全文（通过 `PUT /api/knowledge/notes` 保存），可同时修改 frontmatter 与正文，也支持重命名/移动笔记（`new_path`）以及新建、重命名、删除文件夹。
- **AI 再蒸馏**：对已有笔记调用 `POST /api/knowledge/refine`，可附带 `hint`（例如“突出付款与违约条款”“压缩为检查清单”）。`refine_markdown()` 会把现有正文交给同一套 PydanticAI Agent 重新蒸馏，并尽量保留原有 frontmatter 元数据（`ai_extracted=true`、`updated_at` 刷新）。
  - `MOCK_AI=true` 或未配置 API Key 时，原样返回笔记内容，不做修改；
  - AI 调用失败或输出无效时同样安全回退为原文，不会损坏笔记。

## 挂载到巡查项目与合同审查

挂载项（`knowledge_mounts`）是一组**相对 `knowledge/` 根目录的路径**：可以是文件夹（递归包含其下全部 `.md`）或单个 `.md` 笔记（可省略 `.md` 后缀）。挂载解析由 `KnowledgeStore.resolve_mounts()` 完成：

- 去重并保持挂载顺序；不存在或不合法的挂载路径会被优雅跳过，不报错；
- 文件夹递归收集 `.md` 文件并跳过任何隐藏路径片段；空文件夹不产生上下文；
- 每篇笔记以如下块格式拼接（保留完整内容，含 frontmatter）：

  ```markdown
  ### [Knowledge: 运维手册/值班规范.md]
  ...笔记内容...
  ```

- 默认上下文预算为 **24000 字符**（`max_chars`）：超出时按文件顺序截断，最后一段可被截断到剩余预算；预算耗尽后停止收集；
- 返回 `KnowledgeMountSummary`：`mounts`（实际解析到的挂载）、`file_count`、`total_chars`、`files`（实际纳入的文件列表）与 `context_markdown`（最终注入上下文）；
- 可通过 `POST /api/knowledge/preview-context` 在实际挂载前预览注入内容与字符数。

### 巡查项目（Patrol Projects）

- `ProjectRecord.knowledge_mounts`（SQLite `projects.knowledge_mounts_json`，旧库自动 `ALTER TABLE` 迁移）保存项目挂载列表；创建/更新项目时可传入 `knowledge_mounts`，并随 `ProjectRecord` 持久化。
- 注入位置：
  - **Intake Agent**（`ProjectPlanner.generate_intake_questions`）：在生成信息采集表单时附带「参考知识库」上下文；
  - **Plan Agent**（`ProjectPlanner.generate_plan`）：在定制巡查行程与输出规范时附带同一上下文；
  - **Patrol Analyzer**（本地采集与远程 Runner 上报两条路径均经 `PatrolRunner` 传入 `extra_context`）：`OpenAIAnalyzer` 在研判 prompt 中加入「项目挂载知识库（服务器信息 / 运维 Runbook / 业务约束）」段落，`MOCK_AI` 规则分析器接受该参数但不消费。
- 每次执行时实时解析挂载（读取磁盘最新内容），因此更新笔记后无需重启或重新绑定即可生效。

### 合同审查（Contract Reviews）

- `ContractReviewCreateRequest` 与外部 Webhook 请求 `ContractWebhookReviewRequest` 均支持 `knowledge_mounts`；记录持久化在 `contract_reviews.knowledge_mounts_json`（同样支持旧库迁移）。创建审查时由 `ContractReviewService` 解析并随 `ContractReviewRequest.knowledge_context` 传入 Runtime，也写入审计日志与沙箱任务请求。
- **内置 Runtime**（`builtin`）：`_knowledge_section()` 把知识上下文以「企业知识库参考（合同模板 / 特定条款 / 红线要求）」段落注入分诊、专家与仲裁 Agent 的 prompt；审计步骤记录 `knowledge_context` 注入字符数。
- **外部 CLI Runtime**（`codex` / `claude_code`）：存在知识上下文时在临时沙箱工作区写入 `KNOWLEDGE.md`，`TASK.md` 的任务步骤中要求同时通读该文件并把模板条款/红线纳入审查依据；Codex 的内联 prompt 也会追加 `===== KNOWLEDGE =====` 段落。
- **沙箱容器**：`sandbox_job.py` 的请求/结果结构携带 `knowledge_mounts` 与已解析的 `knowledge_context`，保证一次性沙箱容器内执行与进程内执行看到相同的知识上下文。
- 未挂载或挂载路径不存在时，知识上下文为空，审查行为与之前完全一致。

## API 参考

所有 `/api/knowledge/*` 接口都要求已登录管理员会话（`require_user`，通过 Web 的 `X-Session-Token` 代理访问）。错误映射：找不到 → `404`，路径冲突 → `409`，非法路径/参数 → `400`。

| 方法与路径 | 请求参数 / 请求体 | 响应 | 说明 |
| --- | --- | --- | --- |
| `GET /api/knowledge/tree` | — | `{ tree: KnowledgeNode[], total_files, total_folders }` | 返回完整目录树（文件夹在前、`.md` 文件在后，含空文件夹）与文件/文件夹总数 |
| `POST /api/knowledge/folders` | `{ "path": "运维手册/值班" }` | `{ folder: KnowledgeNode }` | 创建文件夹（自动创建父级）；同名文件已存在时报错 |
| `PATCH /api/knowledge/folders` | `{ "old_path": "...", "new_path": "..." }` | `{ folder: KnowledgeNode }` | 重命名/移动文件夹；目标已存在时报错 |
| `DELETE /api/knowledge/folders` | Query：`path`，可选 `recursive=false` | `{ "deleted": true }` | 删除文件夹；非空文件夹需 `recursive=true` |
| `GET /api/knowledge/notes` | Query：`path`（`.md` 可省略） | `{ note: KnowledgeNote }` | 读取单篇笔记（含 `content` 全文、去 frontmatter 的 `body` 与解析后的元数据） |
| `PUT /api/knowledge/notes` | `{ "path": "...", "content": "...", "new_path": null }` | `{ note: KnowledgeNote }` | 创建/覆盖保存笔记；提供 `new_path` 时同时重命名/移动（原子写入） |
| `DELETE /api/knowledge/notes` | Query：`path` | `{ "deleted": true }` | 删除笔记 |
| `POST /api/knowledge/extract` | `{ "filename": "", "content_base64": "", "raw_text": "", "folder": "", "hint": "", "use_ai": true, "target_name": "" }` | `{ note: KnowledgeNote }` | 上传材料并提取为 Markdown 后落盘；`content_base64` 与 `raw_text` 至少提供一个；`folder` 为目标文件夹，`target_name` 可覆盖建议文件名，`hint` 作为 AI 蒸馏提示/标签来源 |
| `POST /api/knowledge/refine` | `{ "path": "...", "hint": "" }` | `{ note: KnowledgeNote }` | 用 AI 重新蒸馏已有笔记并覆盖保存；mock 模式或失败时保持原文 |
| `POST /api/knowledge/preview-context` | `{ "mounts": ["运维手册", "合同模板/保密协议.md"] }` | `KnowledgeMountSummary` | 预览挂载解析结果：`mounts`、`file_count`、`total_chars`、`files`、`context_markdown`（默认 24000 字符预算） |

## 当前边界

- 知识管理仅依赖本地文件系统，不提供全文检索、双链/图谱或向量检索；上下文注入以挂载路径为单位按文件顺序拼接。
- 上传材料的文本提取仅覆盖 `.docx`、`.pdf` 与纯文本类格式；扫描版 PDF 与图片不做 OCR。
- `MOCK_AI=true` 或未配置模型 Key 时，上传走确定性兜底，AI 再蒸馏为 no-op。
- 挂载上下文按 `resolve_mounts()` 的默认 24000 字符预算截断，超大知识目录请通过文件夹拆分挂载以控制注入量。
