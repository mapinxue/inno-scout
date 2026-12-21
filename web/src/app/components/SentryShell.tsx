"use client";

import { useEffect, useRef, useState } from "react";
import {
  Bell,
  BookOpen,
  ChevronDown,
  ChevronsLeft,
  ChevronsRight,
  Compass,
  Cpu,
  FolderKanban,
  HelpCircle,
  LayoutDashboard,
  ListChecks,
  LogOut,
  MoreHorizontal,
  Pause,
  Play,
  Plus,
  Puzzle,
  Radio,
  Scale,
  Search,
  Settings,
  SlidersHorizontal,
  Sparkles,
  User,
  Users,
} from "lucide-react";
import { useI18n } from "@/i18n/I18nProvider";
import type { MessageKey } from "@/i18n/messages";
import type { ProjectRecord } from "@/types/patrol";
import { LanguageSwitcher } from "./LanguageSwitcher";

export type RailSection =
  | "projects"
  | "runners"
  | "plugins"
  | "contracts"
  | "knowledge"
  | "users"
  | "issues"
  | "explore"
  | "dashboards"
  | "monitors";
export type IssueView =
  | "feed"
  | "outages"
  | "security"
  | "warnings"
  | "info"
  | "overview"
  | "recent"
  | "setup"
  | "all";

interface SentryShellProps {
  projects: ProjectRecord[];
  activeProject: ProjectRecord | null;
  onSelectProject: (project: ProjectRecord | null) => void;
  onOpenNewProject: () => void;
  railSection: RailSection;
  onSelectRail: (section: RailSection) => void;
  issueView: IssueView;
  onSelectIssueView: (view: IssueView) => void;
  pageTitle: string;
  isBusy: boolean;
  dryRun: boolean;
  onToggleDryRun: () => void;
  onTriggerPatrol: () => void;
  onToggleProjectActive?: () => void;
  onOpenAiSummary: () => void;
  username: string;
  isAdmin: boolean;
  totpEnabled: boolean;
  onOpenAccount: () => void;
  onOpenSettings: () => void;
  onLogout: () => void;
  children: React.ReactNode;
}

const RAIL_ITEMS: { id: RailSection; labelKey: MessageKey; fallbackEn: string; fallbackZh: string; icon: typeof ListChecks; adminOnly?: boolean }[] = [
  { id: "projects", labelKey: "rail.issues", fallbackEn: "Projects", fallbackZh: "项目", icon: FolderKanban },
  { id: "runners", labelKey: "rail.issues", fallbackEn: "Runners", fallbackZh: "节点", icon: Cpu },
  { id: "plugins", labelKey: "rail.issues", fallbackEn: "Plugins", fallbackZh: "插件", icon: Puzzle },
  { id: "contracts", labelKey: "rail.issues", fallbackEn: "Contracts", fallbackZh: "合同审查", icon: Scale },
  { id: "knowledge", labelKey: "rail.issues", fallbackEn: "Knowledge", fallbackZh: "知识", icon: BookOpen },
  { id: "users", labelKey: "rail.issues", fallbackEn: "Users", fallbackZh: "用户", icon: Users, adminOnly: true },
  { id: "issues", labelKey: "rail.issues", fallbackEn: "Issues", fallbackZh: "问题", icon: ListChecks },
  { id: "explore", labelKey: "rail.explore", fallbackEn: "Explore", fallbackZh: "探索", icon: Compass },
  { id: "dashboards", labelKey: "rail.dashboards", fallbackEn: "Dashboards", fallbackZh: "看板", icon: LayoutDashboard },
  { id: "monitors", labelKey: "rail.monitors", fallbackEn: "Monitors", fallbackZh: "巡查", icon: Radio },
];

const PRIMARY_VIEWS: { id: IssueView; labelKey: MessageKey }[] = [
  { id: "feed", labelKey: "view.feed" },
  { id: "outages", labelKey: "view.outages" },
  { id: "security", labelKey: "view.security" },
  { id: "warnings", labelKey: "view.warnings" },
  { id: "info", labelKey: "view.info" },
];

export function SentryShell({
  projects,
  activeProject,
  onSelectProject,
  onOpenNewProject,
  railSection,
  onSelectRail,
  issueView,
  onSelectIssueView,
  pageTitle,
  isBusy,
  dryRun,
  onToggleDryRun,
  onTriggerPatrol,
  onToggleProjectActive,
  onOpenAiSummary,
  username,
  isAdmin,
  totpEnabled,
  onOpenAccount,
  onOpenSettings,
  onLogout,
  children,
}: SentryShellProps) {
  const { locale, t } = useI18n();
  const isZh = locale === "zh";
  const [sidebarOpen, setSidebarOpen] = useState(true);
  const [autofixOpen, setAutofixOpen] = useState(true);
  const [menuOpen, setMenuOpen] = useState(false);
  const menuRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const handleClickOutside = (event: MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(event.target as Node)) {
        setMenuOpen(false);
      }
    };
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") setMenuOpen(false);
    };
    document.addEventListener("mousedown", handleClickOutside);
    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("mousedown", handleClickOutside);
      document.removeEventListener("keydown", handleKeyDown);
    };
  }, []);

  const avatarLetter = (username || "A").slice(0, 1).toUpperCase();
  const sidebarTitle =
    railSection === "projects"
      ? isZh
        ? "项目管理"
        : "Projects"
      : railSection === "runners"
        ? isZh
          ? "执行节点"
          : "Runners"
        : railSection === "plugins"
          ? isZh
            ? "插件管理"
            : "Plugins"
          : railSection === "contracts"
            ? isZh
              ? "合同审查"
              : "Contract Review"
            : railSection === "knowledge"
              ? isZh
                ? "知识管理"
                : "Knowledge"
              : railSection === "users"
            ? isZh
              ? "用户管理"
              : "Users"
            : activeProject
              ? activeProject.name
              : t("rail.issues");

  return (
    <div className="flex h-screen w-screen overflow-hidden bg-white text-[#1d1729]">
      {/* 1. 最左侧窄图标 Rail */}
      <aside className="flex w-[58px] shrink-0 flex-col items-center justify-between border-r border-[#e6e4ec] bg-white py-2.5 select-none">
        <div className="flex w-full flex-col items-center gap-3">
          <button
            type="button"
            onClick={() => onSelectRail("projects")}
            className="grid h-8 w-8 place-items-center rounded-md bg-[#2da44e] text-sm font-extrabold text-white shadow-xs transition hover:brightness-95"
            title="inno-scout"
          >
            S
          </button>

          <nav className="mt-1 flex w-full flex-col items-center gap-1.5 px-1">
            {RAIL_ITEMS.filter((item) => !item.adminOnly || isAdmin).map((item) => {
              const Icon = item.icon;
              const active = railSection === item.id;
              const label =
                item.id === "projects" ||
                item.id === "runners" ||
                item.id === "plugins" ||
                item.id === "contracts" ||
                item.id === "knowledge" ||
                item.id === "users"
                  ? isZh
                    ? item.fallbackZh
                    : item.fallbackEn
                  : t(item.labelKey);
              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => onSelectRail(item.id)}
                  className={`flex w-full flex-col items-center justify-center gap-0.5 rounded-md py-1.5 transition ${
                    active
                      ? "bg-[#eff6ff] text-[#2563eb]"
                      : "text-[#5f5670] hover:bg-[#f6f5f9] hover:text-[#1d1729]"
                  }`}
                >
                  <Icon className="h-[17px] w-[17px]" strokeWidth={1.9} />
                  <span className="text-[10px] font-medium leading-tight">{label}</span>
                </button>
              );
            })}
          </nav>
        </div>

        <div className="flex w-full flex-col items-center gap-1.5 px-1">
          <button
            type="button"
            onClick={() => {
              onSelectRail("issues");
              onSelectIssueView("feed");
            }}
            className="grid h-7 w-7 place-items-center rounded-md text-[#6e6580] hover:bg-[#f6f5f9] hover:text-[#1d1729]"
            title={t("rail.search")}
          >
            <Search className="h-4 w-4" />
          </button>
          <button
            type="button"
            onClick={onOpenSettings}
            className="grid h-7 w-7 place-items-center rounded-md text-[#6e6580] hover:bg-[#f6f5f9] hover:text-[#1d1729]"
            title={t("rail.settings")}
          >
            <Settings className="h-4 w-4" />
          </button>
          <button
            type="button"
            onClick={onOpenAiSummary}
            className="relative grid h-7 w-7 place-items-center rounded-md text-[#6e6580] hover:bg-[#f6f5f9] hover:text-[#1d1729]"
            title={t("rail.aiSummary")}
          >
            <Bell className="h-4 w-4" />
            <span className="absolute right-1.5 top-1.5 h-1.5 w-1.5 rounded-full bg-[#e5484d]" />
          </button>
          <button
            type="button"
            onClick={onOpenAccount}
            className="grid h-7 w-7 place-items-center rounded-md text-[#6e6580] hover:bg-[#f6f5f9] hover:text-[#1d1729]"
            title={t("rail.accountInfo")}
          >
            <HelpCircle className="h-4 w-4" />
          </button>
          <button
            type="button"
            onClick={() => setSidebarOpen((v) => !v)}
            className="grid h-7 w-7 place-items-center rounded-md text-[#6e6580] hover:bg-[#f6f5f9] hover:text-[#1d1729]"
            title={t("rail.toggleSidebar")}
          >
            <MoreHorizontal className="h-4 w-4" />
          </button>

          <div className="relative mt-1" ref={menuRef}>
            <button
              type="button"
              onClick={() => setMenuOpen((prev) => !prev)}
              aria-expanded={menuOpen}
              aria-haspopup="menu"
              className="grid h-7 w-7 place-items-center rounded-md bg-[#e0483e] text-xs font-bold text-white shadow-xs transition hover:brightness-95"
              title={`${t("menu.account")} (${username})`}
            >
              {avatarLetter}
            </button>

            {menuOpen && (
              <div
                role="menu"
                className="absolute bottom-0 left-10 z-50 w-44 rounded-lg border border-[#e6e4ec] bg-white p-1.5 shadow-xl"
              >
                <div className="border-b border-[#f0eef5] px-2.5 py-2">
                  <div className="truncate text-xs font-semibold text-[#1d1729]">
                    {username || "admin"}
                  </div>
                  <div className="mt-0.5 text-[11px] text-[#6e6580]">
                    {totpEnabled ? t("menu.2faOn") : t("menu.2faOff")}
                  </div>
                </div>
                <div className="py-1">
                  <button
                    type="button"
                    role="menuitem"
                    onClick={() => {
                      setMenuOpen(false);
                      onOpenAccount();
                    }}
                    className="flex w-full items-center gap-2 rounded-md px-2.5 py-1.5 text-left text-xs font-medium text-[#3e3446] hover:bg-[#f6f5f9]"
                  >
                    <User className="h-3.5 w-3.5 text-[#6e6580]" />
                    {t("menu.account")}
                  </button>
                  <button
                    type="button"
                    role="menuitem"
                    onClick={() => {
                      setMenuOpen(false);
                      onOpenSettings();
                    }}
                    className="flex w-full items-center gap-2 rounded-md px-2.5 py-1.5 text-left text-xs font-medium text-[#3e3446] hover:bg-[#f6f5f9]"
                  >
                    <Settings className="h-3.5 w-3.5 text-[#6e6580]" />
                    {t("menu.settings")}
                  </button>
                </div>
                <div className="border-t border-[#f0eef5] pt-1">
                  <button
                    type="button"
                    role="menuitem"
                    onClick={() => {
                      setMenuOpen(false);
                      onLogout();
                    }}
                    className="flex w-full items-center gap-2 rounded-md px-2.5 py-1.5 text-left text-xs font-medium text-[#e03e3e] hover:bg-rose-50"
                  >
                    <LogOut className="h-3.5 w-3.5" />
                    {t("menu.logout")}
                  </button>
                </div>
              </div>
            )}
          </div>
        </div>
      </aside>

      {/* 2. 可折叠次级侧边栏 */}
      {sidebarOpen && (
        <aside className="hidden w-[220px] shrink-0 flex-col border-r border-[#e6e4ec] bg-[#fbfafc] md:flex">
          <div className="flex h-[44px] items-center justify-between border-b border-[#e6e4ec] px-3.5">
            <span className="truncate text-[13px] font-semibold text-[#1d1729]">{sidebarTitle}</span>
            <button
              type="button"
              onClick={() => setSidebarOpen(false)}
              className="grid h-6 w-6 shrink-0 place-items-center rounded text-[#6e6580] hover:bg-[#efedf5] hover:text-[#1d1729]"
              title={t("rail.collapseSidebar")}
            >
              <ChevronsLeft className="h-3.5 w-3.5" />
            </button>
          </div>

          <div className="flex-1 overflow-y-auto px-2.5 py-2.5">
            {/* 项目快速切换器 */}
            <div className="mb-3 border-b border-[#eceaf2] pb-3">
              <div className="mb-1.5 flex items-center justify-between px-1.5">
                <span className="text-[11px] font-semibold uppercase tracking-wider text-[#8b829c]">
                  {isZh ? "AI 值守项目" : "AI Projects"}
                </span>
                <button
                  type="button"
                  onClick={onOpenNewProject}
                  className="inline-flex items-center gap-0.5 rounded px-1.5 py-0.5 text-[11px] font-semibold text-[#2563eb] hover:bg-[#eff6ff]"
                  title={isZh ? "新建项目" : "New Project"}
                >
                  <Plus className="h-3 w-3" />
                  {isZh ? "新建" : "New"}
                </button>
              </div>

              <div className="space-y-0.5">
                {projects.length === 0 ? (
                  <div className="px-2 py-1.5 text-[11.5px] text-[#8b829c]">
                    {isZh ? "暂无项目，点击右上角新建" : "No projects yet"}
                  </div>
                ) : (
                  projects.map((p) => {
                    const selected = activeProject?.id === p.id && railSection !== "projects";
                    const dotColor =
                      p.status === "active"
                        ? "bg-emerald-500"
                        : p.status === "paused"
                          ? "bg-amber-400"
                          : "bg-slate-300";
                    return (
                      <button
                        key={p.id}
                        type="button"
                        onClick={() => onSelectProject(p)}
                        className={`flex w-full items-center justify-between gap-2 rounded-md px-2 py-1.5 text-left text-[12px] transition ${
                          selected
                            ? "border border-[#bfdbfe] bg-[#eff6ff] font-semibold text-[#1e40af]"
                            : "border border-transparent text-[#4b4259] hover:bg-[#f2f0f7]"
                        }`}
                      >
                        <span className="flex min-w-0 items-center gap-1.5">
                          <span className={`h-2 w-2 shrink-0 rounded-full ${dotColor}`} />
                          <span className="truncate">{p.name}</span>
                        </span>
                      </button>
                    );
                  })
                )}
              </div>
            </div>

            {/* 当前项目内导航 */}
            {activeProject && (
              <>
                <div className="space-y-0.5">
                  <button
                    type="button"
                    onClick={() => {
                      onSelectRail("issues");
                      onSelectIssueView("setup");
                    }}
                    className={`flex w-full items-center gap-2 rounded-md px-2.5 py-1.5 text-left text-[12.5px] transition ${
                      railSection === "issues" && issueView === "setup"
                        ? "border border-[#bfdbfe] bg-[#eff6ff] font-semibold text-[#1e40af]"
                        : "border border-transparent text-[#4b4259] hover:bg-[#f2f0f7]"
                    }`}
                  >
                    <SlidersHorizontal className="h-3.5 w-3.5 text-[#2563eb]" />
                    {isZh ? "AI 引导与行程配置" : "AI Setup & Schedule"}
                  </button>

                  {PRIMARY_VIEWS.map((v) => {
                    const active = railSection === "issues" && issueView === v.id;
                    return (
                      <button
                        key={v.id}
                        type="button"
                        onClick={() => {
                          onSelectRail("issues");
                          onSelectIssueView(v.id);
                        }}
                        className={`flex w-full items-center rounded-md px-2.5 py-1.5 text-left text-[12.5px] transition ${
                          active
                            ? "border border-[#bfdbfe] bg-[#eff6ff] font-semibold text-[#1e40af]"
                            : "border border-transparent text-[#4b4259] hover:bg-[#f2f0f7] hover:text-[#1d1729]"
                        }`}
                      >
                        {t(v.labelKey)}
                      </button>
                    );
                  })}
                </div>

                <div className="mt-4">
                  <button
                    type="button"
                    onClick={() => setAutofixOpen((v) => !v)}
                    className="flex w-full items-center gap-1 px-2 py-1 text-[11.5px] font-semibold text-[#5f5670] hover:text-[#1d1729]"
                  >
                    <ChevronDown
                      className={`h-3 w-3 transition-transform ${autofixOpen ? "" : "-rotate-90"}`}
                    />
                    <span>{t("view.aiPatrol")}</span>
                  </button>

                  {autofixOpen && (
                    <div className="mt-0.5 space-y-0.5">
                      <button
                        type="button"
                        onClick={() => {
                          onSelectRail("explore");
                          onSelectIssueView("overview");
                        }}
                        className={`flex w-full items-center gap-2 rounded-md px-2.5 py-1.5 text-left text-[12.5px] transition ${
                          railSection === "explore"
                            ? "border border-[#bfdbfe] bg-[#eff6ff] font-semibold text-[#1e40af]"
                            : "border border-transparent text-[#4b4259] hover:bg-[#f2f0f7]"
                        }`}
                      >
                        <span className="h-2.5 w-2.5 rounded-full bg-emerald-500/80 ring-2 ring-emerald-200" />
                        {t("view.overview")}
                      </button>

                      <button
                        type="button"
                        onClick={() => {
                          onSelectRail("monitors");
                          onSelectIssueView("recent");
                        }}
                        className={`flex w-full items-center rounded-md pl-7 pr-2.5 py-1.5 text-left text-[12.5px] transition ${
                          railSection === "monitors"
                            ? "border border-[#bfdbfe] bg-[#eff6ff] font-semibold text-[#1e40af]"
                            : "border border-transparent text-[#4b4259] hover:bg-[#f2f0f7]"
                        }`}
                      >
                        {t("view.recent")}
                      </button>
                    </div>
                  )}
                </div>
              </>
            )}
          </div>
        </aside>
      )}

      {/* 3. 右侧主内容区 */}
      <div className="flex min-w-0 flex-1 flex-col bg-white">
        <header className="flex h-[44px] shrink-0 items-center justify-between border-b border-[#e6e4ec] bg-white px-4">
          <div className="flex items-center gap-2">
            {!sidebarOpen && (
              <button
                type="button"
                onClick={() => setSidebarOpen(true)}
                className="grid h-6 w-6 place-items-center rounded text-[#6e6580] hover:bg-[#f4f2f8] hover:text-[#1d1729]"
                title={t("rail.expandSidebar")}
              >
                <ChevronsRight className="h-3.5 w-3.5" />
              </button>
            )}
            <h1 className="text-[14px] font-semibold text-[#1d1729]">{pageTitle}</h1>
            {activeProject && railSection !== "projects" && (
              <span
                className={`rounded-full px-2 py-0.5 text-[10.5px] font-semibold ${
                  activeProject.status === "active"
                    ? "bg-emerald-50 text-emerald-700"
                    : activeProject.status === "paused"
                      ? "bg-amber-50 text-amber-700"
                      : "bg-[#eff6ff] text-[#1d4ed8]"
                }`}
              >
                {activeProject.status}
              </span>
            )}
          </div>

          <div className="flex items-center gap-2">
            {activeProject && activeProject.plan && onToggleProjectActive && (
              <button
                type="button"
                disabled={isBusy}
                onClick={onToggleProjectActive}
                className="inline-flex h-7 items-center gap-1 rounded-md border border-[#dcd8e6] bg-white px-2.5 text-[12px] font-medium text-[#2b223d] hover:bg-[#f7f6fa] disabled:opacity-50"
              >
                {activeProject.status === "active" ? (
                  <>
                    <Pause className="h-3 w-3 text-amber-600" />
                    {isZh ? "暂停值守" : "Pause"}
                  </>
                ) : (
                  <>
                    <Play className="h-3 w-3 text-emerald-600" />
                    {isZh ? "启动值守" : "Resume"}
                  </>
                )}
              </button>
            )}

            {activeProject && activeProject.plan && (
              <button
                type="button"
                disabled={isBusy}
                onClick={onTriggerPatrol}
                className="grid h-7 w-7 place-items-center rounded-md border border-[#dcd8e6] bg-white text-[#4b4259] transition hover:bg-[#f7f6fa] disabled:opacity-50"
                title={isBusy ? t("header.running") : t("header.runNow")}
              >
                <Play className="h-3.5 w-3.5" />
              </button>
            )}

            <button
              type="button"
              onClick={onOpenAiSummary}
              className="inline-flex h-7 items-center gap-1.5 rounded-md border border-[#dcd8e6] bg-white px-2.5 text-[12px] font-medium text-[#2b223d] transition hover:bg-[#f7f6fa]"
            >
              <Sparkles className="h-3.5 w-3.5 text-[#2563eb]" />
              {t("header.askAi")}
            </button>

            <button
              type="button"
              onClick={onToggleDryRun}
              className={`inline-flex h-7 items-center gap-1.5 rounded-md border px-2.5 text-[12px] font-medium transition ${
                dryRun
                  ? "border-[#93c5fd] bg-[#eff6ff] text-[#1e40af]"
                  : "border-[#dcd8e6] bg-white text-[#4b4259] hover:bg-[#f7f6fa]"
              }`}
              title={t("header.dryRunTip")}
            >
              {dryRun ? t("header.dryRunOn") : t("header.dryRunOff")}
            </button>

            <LanguageSwitcher />
          </div>
        </header>

        <div className="flex-1 overflow-y-auto bg-white">{children}</div>
      </div>
    </div>
  );
}
