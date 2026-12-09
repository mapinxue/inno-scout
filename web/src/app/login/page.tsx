"use client";

import { FormEvent, useState } from "react";
import { useRouter } from "next/navigation";
import { AlertTriangle, KeyRound, Lock, ShieldCheck } from "lucide-react";
import { useI18n } from "@/i18n/I18nProvider";
import { LanguageSwitcher } from "../components/LanguageSwitcher";

export default function LoginPage() {
  const router = useRouter();
  const { t } = useI18n();
  const [step, setStep] = useState<"password" | "totp">("password");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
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
    <main className="relative flex min-h-screen items-center justify-center bg-white px-4 py-12 text-[#1d1729]">
      <div className="absolute right-5 top-5">
        <LanguageSwitcher />
      </div>

      <div className="w-full max-w-sm rounded-xl border border-[#e2dfec] bg-white p-7 shadow-sm">
        <div className="mb-6 flex items-center gap-3">
          <div className="grid h-9 w-9 place-items-center rounded-lg bg-[#2da44e] text-base font-extrabold text-white">
            S
          </div>
          <div>
            <h1 className="text-base font-bold tracking-tight text-[#1d1729]">inno-scout</h1>
            <p className="text-xs text-[#6e6580]">{t("login.subtitle")}</p>
          </div>
        </div>

        {errorMsg && (
          <div className="mb-4 flex items-center gap-2 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2.5 text-xs text-rose-700">
            <AlertTriangle className="h-4 w-4 shrink-0" />
            <span>{errorMsg}</span>
          </div>
        )}

        {step === "password" ? (
          <form onSubmit={handlePasswordSubmit} className="space-y-4">
            <div>
              <label className="mb-1.5 block text-xs font-medium text-[#3e3446]">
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
                className="w-full rounded-md border border-[#d9d5e3] bg-white px-3 py-2 text-sm text-[#1d1729] outline-none transition focus:border-[#6c5fc7]"
              />
            </div>

            <div>
              <label className="mb-1.5 block text-xs font-medium text-[#3e3446]">
                {t("login.password")}
              </label>
              <input
                type="password"
                required
                autoComplete="current-password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder={t("login.passwordPlaceholder")}
                className="w-full rounded-md border border-[#d9d5e3] bg-white px-3 py-2 text-sm text-[#1d1729] outline-none transition focus:border-[#6c5fc7]"
              />
            </div>

            <button
              type="submit"
              disabled={loading}
              className="flex w-full items-center justify-center gap-2 rounded-md bg-[#6c5fc7] px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-[#5847b5] disabled:opacity-60"
            >
              <Lock className="h-4 w-4" />
              {loading ? t("login.submitting") : t("login.submit")}
            </button>
          </form>
        ) : (
          <form onSubmit={handleTotpSubmit} className="space-y-4">
            <div className="rounded-lg border border-[#e2dfec] bg-[#faf9fc] px-3.5 py-3 text-xs text-[#4b4259]">
              <div className="mb-1 flex items-center gap-1.5 font-semibold text-[#1d1729]">
                <ShieldCheck className="h-4 w-4 text-emerald-600" />
                {t("login.2faTitle")}
              </div>
              {t("login.2faHint")}
            </div>

            <div>
              <label className="mb-1.5 block text-xs font-medium text-[#3e3446]">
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
                className="w-full rounded-md border border-[#d9d5e3] bg-white px-3 py-2 font-mono text-sm tracking-widest text-[#1d1729] outline-none transition focus:border-[#6c5fc7]"
              />
            </div>

            <div className="flex gap-2">
              <button
                type="button"
                onClick={() => {
                  setStep("password");
                  setChallengeToken("");
                  setErrorMsg(null);
                }}
                className="rounded-md border border-[#d9d5e3] bg-white px-3 py-2.5 text-xs font-medium text-[#3e3446] hover:bg-[#faf9fc]"
              >
                {t("common.back")}
              </button>
              <button
                type="submit"
                disabled={loading}
                className="flex flex-1 items-center justify-center gap-2 rounded-md bg-[#6c5fc7] px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-[#5847b5] disabled:opacity-60"
              >
                <KeyRound className="h-4 w-4" />
                {loading ? t("login.verifying") : t("login.verify")}
              </button>
            </div>
          </form>
        )}
      </div>
    </main>
  );
}
