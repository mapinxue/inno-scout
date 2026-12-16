"use client";

import { FormEvent, useState } from "react";
import { useRouter } from "next/navigation";
import {
  AlertTriangle,
  Eye,
  EyeOff,
  KeyRound,
  ShieldCheck,
} from "lucide-react";
import { useI18n } from "@/i18n/I18nProvider";
import { LanguageSwitcher } from "../components/LanguageSwitcher";

export default function LoginPage() {
  const router = useRouter();
  const { locale, t } = useI18n();
  const isZh = locale === "zh";

  const [step, setStep] = useState<"password" | "totp">("password");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [rememberMe, setRememberMe] = useState(true);
  const [challengeToken, setChallengeToken] = useState("");
  const [code, setCode] = useState("");
  const [loading, setLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const handlePasswordSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setLoading(true);
    setErrorMsg(null);

    try {
      const res = await fetch("/api/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username, password }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(data.detail || t("login.failed", { status: res.status }));
      }

      if (data.requires_2fa) {
        setChallengeToken(data.challenge_token || "");
        setStep("totp");
        setCode("");
      } else {
        router.replace("/");
        router.refresh();
      }
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  };

  const handleTotpSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setLoading(true);
    setErrorMsg(null);

    try {
      const res = await fetch("/api/auth/verify-2fa", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ challenge_token: challengeToken, code }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(data.detail || t("login.verifyFailed", { status: res.status }));
      }

      router.replace("/");
      router.refresh();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  };

  return (
    <main className="grid min-h-screen w-full grid-cols-1 bg-white text-[#0f172a] lg:grid-cols-2">
      {/* === 左侧：纯白极简登录表单区 === */}
      <section className="flex flex-col justify-between px-6 py-7 sm:px-12 lg:px-16">
        {/* 顶部 Brand + 语言切换 */}
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2.5">
            <div className="grid h-8 w-8 place-items-center rounded-lg bg-[#2563eb] text-sm font-extrabold text-white shadow-sm shadow-blue-500/25">
              S
            </div>
            <span className="text-[16px] font-bold tracking-tight text-[#0f172a]">
              inno-scout
            </span>
          </div>
          <LanguageSwitcher />
        </div>

        {/* 中央表单 */}
        <div className="mx-auto my-10 w-full max-w-[390px]">
          <div className="mb-8 text-center">
            <h1 className="text-[28px] font-bold tracking-tight text-[#0f172a]">
              {step === "password"
                ? isZh
                  ? "欢迎回来"
                  : "Welcome Back"
                : t("login.2faTitle")}
            </h1>
            <p className="mt-2 text-[13px] text-[#64748b]">
              {step === "password"
                ? isZh
                  ? "输入你的账号与密码，进入无人值守 AI 巡查控制台。"
                  : "Enter your username and password to access your patrol console."
                : t("login.2faHint")}
            </p>
          </div>

          {errorMsg && (
            <div className="mb-5 flex items-center gap-2 rounded-lg border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-xs text-rose-700">
              <AlertTriangle className="h-4 w-4 shrink-0" />
              <span>{errorMsg}</span>
            </div>
          )}

          {step === "password" ? (
            <form onSubmit={handlePasswordSubmit} className="space-y-4">
              <div>
                <label className="mb-1.5 block text-xs font-medium text-[#334155]">
                  {t("login.username")}
                </label>
                <input
                  type="text"
                  required
                  autoFocus
                  autoComplete="username"
                  value={username}
                  onChange={(e) => setUsername(e.target.value)}
                  placeholder="admin"
                  className="h-11 w-full rounded-lg border border-[#e2e8f0] bg-white px-3.5 text-sm text-[#0f172a] placeholder-[#94a3b8] outline-none transition focus:border-[#2563eb] focus:ring-3 focus:ring-blue-500/10"
                />
              </div>

              <div>
                <label className="mb-1.5 block text-xs font-medium text-[#334155]">
                  {t("login.password")}
                </label>
                <div className="relative">
                  <input
                    type={showPassword ? "text" : "password"}
                    required
                    autoComplete="current-password"
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    placeholder={t("login.passwordPlaceholder")}
                    className="h-11 w-full rounded-lg border border-[#e2e8f0] bg-white pl-3.5 pr-10 text-sm text-[#0f172a] placeholder-[#94a3b8] outline-none transition focus:border-[#2563eb] focus:ring-3 focus:ring-blue-500/10"
                  />
                  <button
                    type="button"
                    onClick={() => setShowPassword((v) => !v)}
                    className="absolute right-3 top-1/2 -translate-y-1/2 text-[#94a3b8] transition hover:text-[#475569]"
                    aria-label={showPassword ? "Hide password" : "Show password"}
                  >
                    {showPassword ? (
                      <EyeOff className="h-4 w-4" />
                    ) : (
                      <Eye className="h-4 w-4" />
                    )}
                  </button>
                </div>
              </div>

              <div className="flex items-center justify-between pt-0.5 text-xs">
                <label className="inline-flex cursor-pointer select-none items-center gap-2 text-[#64748b]">
                  <input
                    type="checkbox"
                    checked={rememberMe}
                    onChange={(e) => setRememberMe(e.target.checked)}
                    className="h-3.5 w-3.5 rounded border-[#cbd5e1] text-[#2563eb]"
                  />
                  {isZh ? "保持登录状态" : "Remember Me"}
                </label>
                <span className="inline-flex items-center gap-1 font-medium text-[#2563eb]">
                  <ShieldCheck className="h-3.5 w-3.5" />
                  {isZh ? "支持 TOTP 2FA" : "TOTP 2FA Ready"}
                </span>
              </div>

              <button
                type="submit"
                disabled={loading}
                className="mt-2 flex h-11 w-full items-center justify-center rounded-lg bg-[#2563eb] text-sm font-semibold text-white shadow-sm shadow-blue-600/25 transition hover:bg-[#1d4ed8] disabled:cursor-not-allowed disabled:opacity-60"
              >
                {loading ? t("login.submitting") : t("login.submit")}
              </button>

              <div className="relative py-2">
                <div className="absolute inset-0 flex items-center">
                  <div className="w-full border-t border-[#f1f5f9]" />
                </div>
                <div className="relative flex justify-center text-[11px] text-[#94a3b8]">
                  <span className="bg-white px-3">
                    {isZh ? "内网零信任隔离保护" : "Protected by Zero-Trust Isolation"}
                  </span>
                </div>
              </div>

              <div className="grid grid-cols-2 gap-2.5 text-[11.5px] text-[#475569]">
                <div className="flex items-center justify-center gap-1.5 rounded-lg border border-[#e2e8f0] bg-[#fafbff] py-2">
                  <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" />
                  {isZh ? "HttpOnly 安全会话" : "HttpOnly Session"}
                </div>
                <div className="flex items-center justify-center gap-1.5 rounded-lg border border-[#e2e8f0] bg-[#fafbff] py-2">
                  <span className="h-1.5 w-1.5 rounded-full bg-[#2563eb]" />
                  {isZh ? "8080 内网严格隔离" : "Isolated Backend"}
                </div>
              </div>
            </form>
          ) : (
            <form onSubmit={handleTotpSubmit} className="space-y-4">
              <div>
                <label className="mb-1.5 block text-xs font-medium text-[#334155]">
                  {t("login.codeLabel")}
                </label>
                <input
                  type="text"
                  required
                  autoFocus
                  autoComplete="one-time-code"
                  value={code}
                  onChange={(e) => setCode(e.target.value)}
                  placeholder={t("login.codePlaceholder")}
                  className="h-11 w-full rounded-lg border border-[#e2e8f0] bg-white px-3.5 text-center font-mono text-base tracking-[0.22em] text-[#0f172a] outline-none transition focus:border-[#2563eb] focus:ring-3 focus:ring-blue-500/10"
                />
              </div>

              <div className="flex gap-2.5 pt-1">
                <button
                  type="button"
                  onClick={() => {
                    setStep("password");
                    setChallengeToken("");
                    setErrorMsg(null);
                  }}
                  className="h-11 rounded-lg border border-[#e2e8f0] bg-white px-4 text-xs font-medium text-[#475569] transition hover:bg-[#f8fafc]"
                >
                  {t("common.back")}
                </button>
                <button
                  type="submit"
                  disabled={loading}
                  className="flex h-11 flex-1 items-center justify-center gap-2 rounded-lg bg-[#2563eb] text-sm font-semibold text-white shadow-sm shadow-blue-600/25 transition hover:bg-[#1d4ed8] disabled:opacity-60"
                >
                  <KeyRound className="h-4 w-4" />
                  {loading ? t("login.verifying") : t("login.verify")}
                </button>
              </div>
            </form>
          )}
        </div>

        {/* 底部版权栏 */}
        <footer className="flex items-center justify-between text-[11.5px] text-[#94a3b8]">
          <span>Copyright © 2026 inno-scout</span>
          <span>{isZh ? "无人值守 AI Agent 平台" : "Autonomous AI Agent Platform"}</span>
        </footer>
      </section>

      {/* === 右侧：圆角现代蓝视觉展示面板 === */}
      <section className="hidden p-4 lg:flex">
        <div className="relative flex h-full w-full flex-col justify-center overflow-hidden rounded-[22px] bg-gradient-to-br from-[#2b59f5] via-[#2563eb] to-[#1d4ed8] px-12 py-12 text-white shadow-xl shadow-blue-900/10">
          {/* 背景装饰几何纹理 */}
          <div className="pointer-events-none absolute -right-24 -top-24 h-80 w-80 rounded-full bg-white/10 blur-3xl" />
          <div className="pointer-events-none absolute -bottom-24 -left-20 h-72 w-72 rounded-full bg-sky-300/15 blur-3xl" />
          <svg
            className="pointer-events-none absolute inset-0 h-full w-full opacity-[0.08]"
            xmlns="http://www.w3.org/2000/svg"
          >
            <defs>
              <pattern id="login-grid" width="56" height="56" patternUnits="userSpaceOnUse">
                <path d="M 56 0 L 0 0 0 56" fill="none" stroke="white" strokeWidth="1" />
              </pattern>
            </defs>
            <rect width="100%" height="100%" fill="url(#login-grid)" />
          </svg>

          {/* 顶部 Slogan */}
          <div className="relative z-10 mb-10 max-w-md">
            <h2 className="text-[30px] font-semibold leading-[1.22] tracking-tight text-white">
              {isZh
                ? "全天候无人值守，轻松掌控服务健康与安全。"
                : "Effortlessly run autonomous AI ops & security patrols."}
            </h2>
            <p className="mt-3 text-[13.5px] leading-relaxed text-blue-100/85">
              {isZh
                ? "登录控制台，统一编排多项目巡查行程、远程 Target Runners 与 Py/TS 自定义插件。"
                : "Log in to manage multi-project patrol schedules, private Target Runners, and Py/TS plugins."}
            </p>
          </div>

          {/* 控制台预览白卡 + 右下角悬浮半圆仪表盘（1:1 复刻参考图构图） */}
          <div className="relative z-10 max-w-[520px]">
            {/* 主预览白卡 */}
            <div className="rounded-2xl border border-white/20 bg-white p-4 text-[#0f172a] shadow-2xl shadow-blue-950/30">
              {/* 顶部 3 张迷你 KPI 卡片 */}
              <div className="grid grid-cols-3 gap-2.5">
                <div className="rounded-xl bg-gradient-to-br from-[#2563eb] to-[#1d4ed8] p-3 text-white">
                  <div className="text-[10px] font-medium text-blue-100">
                    {isZh ? "值守服务" : "Active Services"}
                  </div>
                  <div className="mt-1.5 text-lg font-bold leading-none">24</div>
                  <div className="mt-2 inline-flex rounded bg-white/15 px-1.5 py-0.5 text-[9.5px] font-medium">
                    99.98% SLA
                  </div>
                </div>

                <div className="rounded-xl border border-[#eef2f6] bg-[#fafcff] p-3">
                  <div className="text-[10px] font-medium text-[#64748b]">
                    {isZh ? "平均延迟" : "Avg Latency"}
                  </div>
                  <div className="mt-1 text-base font-bold text-[#0f172a]">64 ms</div>
                  <svg viewBox="0 0 80 22" className="mt-1.5 h-5 w-full">
                    <path
                      d="M 2 18 Q 16 8, 28 13 T 54 7 T 78 10"
                      fill="none"
                      stroke="#2563eb"
                      strokeWidth="2"
                      strokeLinecap="round"
                    />
                    <path
                      d="M 2 18 Q 16 8, 28 13 T 54 7 T 78 10 L 78 22 L 2 22 Z"
                      fill="#2563eb"
                      fillOpacity="0.1"
                    />
                  </svg>
                </div>

                <div className="rounded-xl border border-[#eef2f6] bg-[#fafcff] p-3">
                  <div className="text-[10px] font-medium text-[#64748b]">
                    {isZh ? "累计巡查" : "Patrol Runs"}
                  </div>
                  <div className="mt-1 text-base font-bold text-[#0f172a]">1,428</div>
                  <div className="mt-2 flex items-end gap-1">
                    {[6, 11, 8, 14, 10, 16, 13].map((h, i) => (
                      <span
                        key={i}
                        className="w-2 rounded-t bg-[#93c5fd]"
                        style={{
                          height: `${h}px`,
                          backgroundColor: i === 5 ? "#2563eb" : "#bfdbfe",
                        }}
                      />
                    ))}
                  </div>
                </div>
              </div>

              {/* 下方迷你巡查流表格 */}
              <div className="mt-3.5 rounded-xl border border-[#f1f5f9] bg-white p-3">
                <div className="mb-2 flex items-center justify-between text-[10.5px] font-semibold text-[#64748b]">
                  <span>{isZh ? "实时巡查流" : "Live Patrol Stream"}</span>
                  <span className="font-normal text-[#94a3b8]">PydanticAI · DeepSeek</span>
                </div>
                <div className="space-y-2 text-[11px]">
                  {[
                    { name: "user-api", check: "HTTP 200 · 42ms", tag: "OK", color: "bg-emerald-50 text-emerald-700" },
                    { name: "tls-gateway", check: "Cert 84d left", tag: "OK", color: "bg-emerald-50 text-emerald-700" },
                    { name: "order-service", check: "Latency 1,820ms", tag: "WARN", color: "bg-amber-50 text-amber-700" },
                    { name: "vpc-runner-01", check: "Heartbeat 3s ago", tag: "ONLINE", color: "bg-blue-50 text-[#2563eb]" },
                  ].map((row) => (
                    <div
                      key={row.name}
                      className="flex items-center justify-between border-t border-[#f8fafc] pt-1.5 first:border-0 first:pt-0"
                    >
                      <div className="flex items-center gap-2">
                        <span className="h-1.5 w-1.5 rounded-full bg-[#2563eb]" />
                        <span className="font-mono font-semibold text-[#1e293b]">{row.name}</span>
                        <span className="text-[#64748b]">{row.check}</span>
                      </div>
                      <span className={`rounded-full px-2 py-0.5 text-[9.5px] font-bold ${row.color}`}>
                        {row.tag}
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            </div>

            {/* 右下角悬浮半圆仪表盘白卡 */}
            <div className="absolute -bottom-6 -right-5 w-[190px] rounded-2xl border border-[#e2e8f0] bg-white p-3.5 text-[#0f172a] shadow-xl shadow-blue-950/20">
              <div className="text-[10.5px] font-semibold text-[#475569]">
                {isZh ? "服务健康指数" : "Health Score"}
              </div>
              <div className="relative mx-auto mt-1 flex h-[74px] w-[132px] items-end justify-center">
                <svg viewBox="0 0 120 68" className="h-full w-full">
                  <path
                    d="M 12 60 A 48 48 0 0 1 108 60"
                    fill="none"
                    stroke="#e2e8f0"
                    strokeWidth="10"
                    strokeLinecap="round"
                  />
                  <path
                    d="M 12 60 A 48 48 0 0 1 104 44"
                    fill="none"
                    stroke="#2563eb"
                    strokeWidth="10"
                    strokeLinecap="round"
                  />
                </svg>
                <div className="absolute bottom-1 text-center">
                  <div className="text-base font-extrabold leading-none text-[#0f172a]">98.4%</div>
                  <div className="mt-0.5 text-[9.5px] text-[#64748b]">
                    {isZh ? "全链路健康" : "All Systems"}
                  </div>
                </div>
              </div>
              <div className="mt-2 flex items-center justify-between border-t border-[#f1f5f9] pt-2 text-[9.5px] text-[#64748b]">
                <span className="flex items-center gap-1">
                  <span className="h-1.5 w-1.5 rounded-full bg-[#2563eb]" />
                  Health
                </span>
                <span className="flex items-center gap-1">
                  <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" />
                  TLS
                </span>
                <span className="flex items-center gap-1">
                  <span className="h-1.5 w-1.5 rounded-full bg-sky-400" />
                  Runners
                </span>
              </div>
            </div>
          </div>
        </div>
      </section>
    </main>
  );
}
