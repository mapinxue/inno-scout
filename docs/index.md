---
layout: home

hero:
  name: "inno-scout"
  text: "无人值守 AI Agent 运维巡查平台"
  tagline: "Projects + 多引擎（builtin / codex / claude_code）+ 有界并发沙箱队列 + Obsidian 知识 + Target Runner + Plugins — 像雇佣一名 24/7 值守员工一样管理内部服务的健康与安全。"
  actions:
    - theme: brand
      text: 快速开始
      link: /guide/getting-started
    - theme: alt
      text: 系统架构
      link: /guide/architecture
    - theme: alt
      text: GitHub 仓库
      link: https://github.com/mapinxue/inno-scout

features:
  - title: 多项目 7 步引导闭环
    details: 新建项目 → 描述目标 → AI 动态索取所需信息 → 填写配置 → AI 定制巡查行程与输出规范 → 人工限定与通知 → 启动全天候无人值守。
  - title: Control Plane + Target Runner
    details: 支持本地直连与远程内网 Target Runner 两种模式。Runner 采用单向出网 Pull 架构，目标 VPC / K8s 无需开放任何入站端口。
  - title: Python & TypeScript 插件系统
    details: 每个插件独立拥有 plugin.md 契约文档、密文/明文环境变量隔离管理，内置 Python 3.12 与 Node 22 原生 TypeScript 运行环境。
  - title: PydanticAI 底层驱动
    details: 原生 Agent + output_type 强类型结构化校验与自动重试，支持 Tool Calling，兼容 DeepSeek、OpenAI、豆包等任意 OpenAI 协议模型。
  - title: 纵深安全与 TOTP 2FA
    details: 8080 后端端口绝对不对外暴露；管理员登录采用 PBKDF2-SHA256、HttpOnly Cookie、防爆破锁定与标准 TOTP 扫码 2FA + 一次性恢复码。
  - title: 项目内统一的知识挂载
    details: 以纯文件夹树 + Markdown 笔记管理企业知识（无“知识库”实体），上传 .docx / .pdf / 文本材料由 PydanticAI 蒸馏为带 YAML frontmatter 的结构化笔记，可编辑与 AI 再蒸馏；项目通过 knowledge_mounts 挂载 ops/servers、sops、templates 等文件夹，作用于项目规划与巡查研判。
  - title: 多引擎与沙箱队列
    details: 项目可选 builtin（PydanticAI）/ codex（Codex CLI 无头）/ claude_code（Claude Code CLI 无头）执行引擎；新建项目任务进入 FIFO 有界并发队列（默认 2 个槽位 sandbox-1..X），每个任务在一次性 Docker 沙箱容器中执行 inno-scout project-sandbox，自动识别共享卷并在 Docker 不可用时回退进程内执行。
  - title: 现代控制台与自动 i18n
    details: 纯白蓝系 Sentry 风格三栏界面，内置 Issue Stream、Sparkline 趋势图、AI 修复建议抽屉及中/英自动语言切换。
---
