import { defineConfig } from "vitepress";

export default defineConfig({
  title: "inno-scout",
  description: "面向内部服务的多项目无人值守 AI Agent 巡查平台",
  base: "/inno-scout/",
  lang: "zh-CN",
  lastUpdated: true,
  themeConfig: {
    search: {
      provider: "local",
    },
    nav: [
      { text: "首页", link: "/" },
      { text: "快速开始", link: "/guide/getting-started" },
      { text: "系统架构", link: "/guide/architecture" },
      { text: "知识管理", link: "/guide/knowledge" },
      { text: "合同审查", link: "/guide/contract-review-architecture" },
      { text: "Target Runner", link: "/guide/runners" },
      { text: "插件管理", link: "/guide/plugins" },
      { text: "安全设计", link: "/guide/security" },
    ],
    sidebar: [
      {
        text: "入门指南",
        items: [
          { text: "快速开始", link: "/guide/getting-started" },
          { text: "系统架构与 PydanticAI", link: "/guide/architecture" },
        ],
      },
      {
        text: "核心模块",
        items: [
          { text: "Target Runner 执行节点", link: "/guide/runners" },
          { text: "插件管理系统 (Py / TS)", link: "/guide/plugins" },
          { text: "知识管理（Obsidian 风格）", link: "/guide/knowledge" },
          { text: "合同审查智能体架构", link: "/guide/contract-review-architecture" },
          { text: "合同审查智能体 v1 实现", link: "/guide/contract-review-implementation" },
          { text: "安全隔离与 2FA 认证", link: "/guide/security" },
        ],
      },
    ],
    socialLinks: [
      { icon: "github", link: "https://github.com/mapinxue/inno-scout" },
    ],
    footer: {
      message: "Built with PydanticAI, FastAPI, Next.js & VitePress",
      copyright: "inno-scout",
    },
  },
});
