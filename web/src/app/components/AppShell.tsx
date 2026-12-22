"use client";

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import {
  BookOpen,
  ChevronsLeft,
  ChevronsRight,
  Compass,
  Cpu,
  FolderKanban,
  ListChecks,
  LogOut,
  Plus,
  Puzzle,
  Radio,
  Settings,
  SlidersHorizontal,
  Sparkles,
  User,
  Users,
} from "lucide-react";
import { useI18n } from "@/i18n/I18nProvider";
import type { AuthMe } from "@/lib/server-api";
import type { ProjectRecord } from "@/types/patrol";
import { cn } from "@/lib/utils";
import { Badge } from "@/components/ui/badge";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { LanguageSwitcher } from "./LanguageSwitcher";
import { SecurityModal } from "./SecurityModal";

interface RailItem {
  href: string;
  labelEn: string;
  labelZh: string;
  icon: typeof FolderKanban;
  adminOnly?: boolean;
}

const RAIL_ITEMS: RailItem[] = [
  { href: "/projects", labelEn: "Projects", labelZh: "项目", icon: FolderKanban },
  { href: "/knowledge", labelEn: "Knowledge", labelZh: "知识", icon: BookOpen },
  { href: "/runners", labelEn: "Runners", labelZh: "节点", icon: Cpu },
  { href: "/plugins", labelEn: "Plugins", labelZh: "插件", icon: Puzzle },
  { href: "/settings", labelEn: "Models", labelZh: "模型", icon: Sparkles },
  { href: "/users", labelEn: "Users", labelZh: "用户", icon: Users, adminOnly: true },
];

const PROJECT_TABS: {
  tab: string;
  labelEn: string;
  labelZh: string;
  icon?: typeof FolderKanban;
}[] = [
  { tab: "setup", labelEn: "AI Setup & Schedule", labelZh: "AI 引导与行程配置", icon: SlidersHorizontal },
  { tab: "issues", labelEn: "Issues", labelZh: "问题", icon: ListChecks },
  { tab: "explore", labelEn: "Explore", labelZh: "探索", icon: Compass },
  { tab: "monitors", labelEn: "Monitors", labelZh: "巡查", icon: Radio },
];

interface AppShellProps {
  user: AuthMe | null;
  initialProjects: ProjectRecord[];
  children: React.ReactNode;
}

function AppShellInner({ user, initialProjects, children }: AppShellProps) {
  const pathname = usePathname() || "/projects";
  const searchParams = useSearchParams();
  const router = useRouter();
  const { locale, t } = useI18n();
  const isZh = locale === "zh";

  const [projects, setProjects] = useState<ProjectRecord[]>(initialProjects);
  const [sidebarOpen, setSidebarOpen] = useState(true);
  const [securityOpen, setSecurityOpen] = useState(false);
  const [totpEnabled, setTotpEnabled] = useState(Boolean(user?.totp_enabled));

  useEffect(() => {
    setProjects(initialProjects);
  }, [initialProjects]);

  useEffect(() => {
    setTotpEnabled(Boolean(user?.totp_enabled));
  }, [user?.totp_enabled]);

  const username = user?.username || "admin";
  const isAdmin = Boolean(user?.is_admin || user?.role === "admin");
  const avatarLetter = username.slice(0, 1).toUpperCase();

  const isKnowledge = pathname === "/knowledge" || pathname.startsWith("/knowledge/");
  const isSettings = pathname === "/settings" || pathname.startsWith("/settings/");
  const projectMatch = /^\/projects\/(\d+)/.exec(pathname);
  const activeProjectId = projectMatch ? Number(projectMatch[1]) : null;
  const activeProject = useMemo(
    () => projects.find((p) => p.id === activeProjectId) ?? null,
    [projects, activeProjectId],
  );
  const activeTab = searchParams.get("tab") || "";

  const activeRailHref = useMemo(() => {
    const match = RAIL_ITEMS.find(
      (item) => pathname === item.href || pathname.startsWith(`${item.href}/`),
    );
    return match?.href ?? "/projects";
  }, [pathname]);

  const pageTitle = useMemo(() => {
    if (pathname.startsWith("/knowledge")) return isZh ? "知识" : "Knowledge";
    if (pathname.startsWith("/runners")) return isZh ? "节点" : "Runners";
    if (pathname.startsWith("/plugins")) return isZh ? "插件" : "Plugins";
    if (pathname.startsWith("/settings")) return isZh ? "模型配置" : "Model Settings";
    if (pathname.startsWith("/users")) return isZh ? "用户" : "Users";
    if (activeProject) return activeProject.name;
    return isZh ? "项目" : "Projects";
  }, [pathname, isZh, activeProject]);

  const sidebarTitle = useMemo(() => {
    if (pathname.startsWith("/runners")) return isZh ? "执行节点" : "Runners";
    if (pathname.startsWith("/plugins")) return isZh ? "插件管理" : "Plugins";
    if (pathname.startsWith("/settings")) return isZh ? "模型配置" : "Model Settings";
    if (pathname.startsWith("/users")) return isZh ? "用户管理" : "Users";
    if (activeProject) return activeProject.name;
    return isZh ? "项目管理" : "Projects";
  }, [pathname, isZh, activeProject]);

  const showSidebar = sidebarOpen && !isKnowledge && !isSettings;

  const handleLogout = async () => {
    await fetch("/api/auth/logout", { method: "POST" }).catch(() => {});
    router.push("/login");
    router.refresh();
  };

  return (
    <div className="flex h-screen w-screen overflow-hidden bg-white text-foreground">
      {/* 1. 最左侧图标 Rail */}
      <aside className="flex w-[58px] shrink-0 select-none flex-col items-center justify-between border-r border-border bg-white py-2.5">
        <div className="flex w-full flex-col items-center gap-3">
          <Link
            href="/projects"
            className="grid h-8 w-8 place-items-center rounded-md bg-primary text-sm font-extrabold text-primary-foreground shadow-sm transition hover:bg-primary/90"
            title="inno-scout"
          >
            S
          </Link>

          <nav className="mt-1 flex w-full flex-col items-center gap-1.5 px-1">
            {RAIL_ITEMS.filter((item) => !item.adminOnly || isAdmin).map((item) => {
              const Icon = item.icon;
              const active = activeRailHref === item.href;
              return (
                <Link
                  key={item.href}
                  href={item.href}
                  className={cn(
                    "flex w-full flex-col items-center justify-center gap-0.5 rounded-md py-1.5 transition",
                    active
                      ? "bg-primary/10 text-primary"
                      : "text-slate-500 hover:bg-slate-100 hover:text-slate-900",
                  )}
                >
                  <Icon className="h-[17px] w-[17px]" strokeWidth={1.9} />
                  <span className="text-[10px] font-medium leading-tight">
                    {isZh ? item.labelZh : item.labelEn}
                  </span>
                </Link>
              );
            })}
          </nav>
        </div>

        <div className="flex w-full flex-col items-center gap-1.5 px-1">
          <Link
            href="/settings"
            className={cn(
              "grid h-8 w-8 place-items-center rounded-md transition",
              isSettings
                ? "bg-primary/10 text-primary"
                : "text-slate-500 hover:bg-slate-100 hover:text-slate-900",
            )}
            title={isZh ? "模型配置" : "Model Settings"}
          >
            <Settings className="h-[17px] w-[17px]" strokeWidth={1.9} />
          </Link>
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <button
                type="button"
                className="grid h-8 w-8 place-items-center rounded-full bg-primary text-xs font-bold text-primary-foreground shadow-sm transition hover:bg-primary/90 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2"
                title={`${t("menu.account")} (${username})`}
              >
                {avatarLetter}
              </button>
            </DropdownMenuTrigger>
            <DropdownMenuContent side="right" align="end" className="w-52">
              <DropdownMenuLabel className="font-normal">
                <div className="flex flex-col gap-0.5">
                  <span className="truncate text-sm font-semibold text-foreground">{username}</span>
                  <span className="text-xs text-muted-foreground">
                    {totpEnabled ? t("menu.2faOn") : t("menu.2faOff")}
                  </span>
                </div>
              </DropdownMenuLabel>
              <DropdownMenuSeparator />
              <DropdownMenuItem onSelect={() => setSecurityOpen(true)}>
                <User />
                {t("menu.account")}
              </DropdownMenuItem>
              <DropdownMenuItem onSelect={() => setSecurityOpen(true)}>
                <Settings />
                {t("menu.settings")}
              </DropdownMenuItem>
              <DropdownMenuSeparator />
              <DropdownMenuItem
                onSelect={() => void handleLogout()}
                className="text-destructive focus:bg-red-50 focus:text-destructive"
              >
                <LogOut />
                {t("menu.logout")}
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        </div>
      </aside>

      {/* 2. 次级侧边栏（知识视图自带文件夹树，不展示） */}
      {showSidebar && (
        <aside className="hidden w-[220px] shrink-0 flex-col border-r border-border bg-slate-50/60 md:flex">
          <div className="flex h-[44px] items-center justify-between border-b border-border px-3.5">
            <span className="truncate text-[13px] font-semibold text-foreground">
              {sidebarTitle}
            </span>
            <button
              type="button"
              onClick={() => setSidebarOpen(false)}
              className="grid h-6 w-6 shrink-0 place-items-center rounded text-slate-500 transition hover:bg-slate-200/70 hover:text-slate-900"
              title={t("rail.collapseSidebar")}
            >
              <ChevronsLeft className="h-3.5 w-3.5" />
            </button>
          </div>

          <div className="flex-1 overflow-y-auto px-2.5 py-2.5">
            {/* 项目列表 */}
            <div className="mb-3 border-b border-border pb-3">
              <div className="mb-1.5 flex items-center justify-between px-1.5">
                <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                  {isZh ? "AI 值守项目" : "AI Projects"}
                </span>
                <Link
                  href="/projects?new=1"
                  className="inline-flex items-center gap-0.5 rounded px-1.5 py-0.5 text-[11px] font-semibold text-primary transition hover:bg-primary/10"
                  title={isZh ? "新建项目" : "New Project"}
                >
                  <Plus className="h-3 w-3" />
                  {isZh ? "新建" : "New"}
                </Link>
              </div>

              <div className="space-y-0.5">
                {projects.length === 0 ? (
                  <div className="px-2 py-1.5 text-[11.5px] text-muted-foreground">
                    {isZh ? "暂无项目，点击右上角新建" : "No projects yet"}
                  </div>
                ) : (
                  projects.map((p) => {
                    const selected = activeProjectId === p.id;
                    const dotColor =
                      p.status === "active"
                        ? "bg-emerald-500"
                        : p.status === "paused"
                          ? "bg-amber-400"
                          : "bg-slate-300";
                    return (
                      <Link
                        key={p.id}
                        href={`/projects/${p.id}`}
                        className={cn(
                          "flex w-full items-center justify-between gap-2 rounded-md border px-2 py-1.5 text-left text-[12px] transition",
                          selected
                            ? "border-primary/30 bg-primary/10 font-semibold text-primary"
                            : "border-transparent text-slate-600 hover:bg-slate-200/60 hover:text-slate-900",
                        )}
                      >
                        <span className="flex min-w-0 items-center gap-1.5">
                          <span className={cn("h-2 w-2 shrink-0 rounded-full", dotColor)} />
                          <span className="truncate">{p.name}</span>
                        </span>
                      </Link>
                    );
                  })
                )}
              </div>
            </div>

            {/* 当前项目内导航 */}
            {activeProject && (
              <div className="space-y-0.5">
                {PROJECT_TABS.map((item) => {
                  const Icon = item.icon;
                  const active = activeTab === item.tab;
                  return (
                    <Link
                      key={item.tab}
                      href={`/projects/${activeProject.id}?tab=${item.tab}`}
                      className={cn(
                        "flex w-full items-center gap-2 rounded-md border px-2.5 py-1.5 text-left text-[12.5px] transition",
                        active
                          ? "border-primary/30 bg-primary/10 font-semibold text-primary"
                          : "border-transparent text-slate-600 hover:bg-slate-200/60 hover:text-slate-900",
                      )}
                    >
                      {Icon && <Icon className="h-3.5 w-3.5 text-primary" />}
                      {isZh ? item.labelZh : item.labelEn}
                    </Link>
                  );
                })}
              </div>
            )}
          </div>
        </aside>
      )}

      {/* 3. 右侧主内容区 */}
      <div className="flex min-w-0 flex-1 flex-col bg-white">
        <header className="flex h-[44px] shrink-0 items-center justify-between border-b border-border bg-white px-4">
          <div className="flex items-center gap-2">
            {!showSidebar && !isKnowledge && !isSettings && (
              <button
                type="button"
                onClick={() => setSidebarOpen(true)}
                className="grid h-6 w-6 place-items-center rounded text-slate-500 transition hover:bg-slate-100 hover:text-slate-900"
                title={t("rail.expandSidebar")}
              >
                <ChevronsRight className="h-3.5 w-3.5" />
              </button>
            )}
            <h1 className="text-[14px] font-semibold text-foreground">{pageTitle}</h1>
            {activeProject && activeProject.status && (
              <Badge
                variant={
                  activeProject.status === "active"
                    ? "success"
                    : activeProject.status === "paused"
                      ? "warning"
                      : "secondary"
                }
                className="px-2 py-0 text-[10.5px]"
              >
                {activeProject.status}
              </Badge>
            )}
          </div>

          <div className="flex items-center gap-2">
            <LanguageSwitcher />
          </div>
        </header>

        <div className="flex-1 overflow-y-auto bg-white">{children}</div>
      </div>

      {securityOpen && (
        <SecurityModal
          username={username}
          totpEnabled={totpEnabled}
          onClose={() => setSecurityOpen(false)}
          onUpdated={setTotpEnabled}
        />
      )}
    </div>
  );
}

export function AppShell(props: AppShellProps) {
  return <AppShellInner {...props} />;
}
