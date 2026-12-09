"use client";

import { FormEvent, useState } from "react";
import { AlertTriangle, CheckCircle2, Copy, ShieldCheck, ShieldOff, X } from "lucide-react";
import { useI18n } from "@/i18n/I18nProvider";

interface SecurityModalProps {
  username: string;
  totpEnabled: boolean;
  onClose: () => void;
  onUpdated: (totpEnabled: boolean) => void;
}

export function SecurityModal({
  username,
  totpEnabled,
  onClose,
  onUpdated,
}: SecurityModalProps) {
  const { t } = useI18n();
  const [setupData, setSetupData] = useState<{ secret: string; qr_data_uri: string } | null>(null);
  const [verifyCode, setVerifyCode] = useState("");
  const [recoveryCodes, setRecoveryCodes] = useState<string[] | null>(null);
  const [disablePassword, setDisablePassword] = useState("");
  const [disableCode, setDisableCode] = useState("");
  const [loading, setLoading] = useState(false);
  const [copied, setCopied] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const handleStartSetup = async () => {
    setLoading(true);
    setErrorMsg(null);
    try {
      const res = await fetch("/api/auth/2fa/setup", { method: "POST" });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      setSetupData({ secret: data.secret, qr_data_uri: data.qr_data_uri });
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  };

  const handleEnable = async (e: FormEvent) => {
    e.preventDefault();
    setLoading(true);
    setErrorMsg(null);
    try {
      const res = await fetch("/api/auth/2fa/enable", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ code: verifyCode }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      setRecoveryCodes(data.recovery_codes || []);
      setSetupData(null);
      setVerifyCode("");
      onUpdated(true);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  };

  const handleDisable = async (e: FormEvent) => {
    e.preventDefault();
    setLoading(true);
    setErrorMsg(null);
    try {
      const res = await fetch("/api/auth/2fa/disable", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ password: disablePassword, code: disableCode }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      setDisablePassword("");
      setDisableCode("");
      onUpdated(false);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  };

  const handleCopyCodes = async () => {
    if (!recoveryCodes) return;
    await navigator.clipboard.writeText(recoveryCodes.join("\n"));
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-[#1d1729]/30 p-4">
      <div className="w-full max-w-md rounded-xl border border-[#e2dfec] bg-white p-6 shadow-xl">
        <div className="mb-4 flex items-center justify-between">
          <div>
            <h2 className="text-base font-bold text-[#1d1729]">{t("sec.title")}</h2>
            <p className="text-xs text-[#6e6580]">{t("sec.currentAdmin", { username })}</p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-[#6e6580] hover:bg-[#f4f2f8] hover:text-[#1d1729]"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {errorMsg && (
          <div className="mb-4 flex items-center gap-2 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
            <AlertTriangle className="h-4 w-4 shrink-0" />
            <span>{errorMsg}</span>
          </div>
        )}

        {recoveryCodes ? (
          <div className="space-y-4">
            <div className="rounded-lg border border-emerald-200 bg-emerald-50 p-3.5 text-xs text-emerald-800">
              <div className="mb-1 flex items-center gap-1.5 font-semibold">
                <CheckCircle2 className="h-4 w-4" />
                {t("sec.enabledTitle")}
              </div>
              {t("sec.enabledHint")}
            </div>

            <div className="grid grid-cols-2 gap-2 rounded-lg border border-[#e2dfec] bg-[#faf9fc] p-3 font-mono text-xs text-[#1d1729]">
              {recoveryCodes.map((c) => (
                <div key={c} className="rounded border border-[#e2dfec] bg-white px-2.5 py-1.5 text-center">
                  {c}
                </div>
              ))}
            </div>

            <div className="flex gap-2">
              <button
                type="button"
                onClick={() => void handleCopyCodes()}
                className="inline-flex flex-1 items-center justify-center gap-1.5 rounded-md border border-[#d9d5e3] bg-white px-3 py-2 text-xs font-medium text-[#3e3446] hover:bg-[#faf9fc]"
              >
                <Copy className="h-3.5 w-3.5" />
                {copied ? t("sec.copied") : t("sec.copyAll")}
              </button>
              <button
                type="button"
                onClick={() => {
                  setRecoveryCodes(null);
                  onClose();
                }}
                className="rounded-md bg-[#6c5fc7] px-4 py-2 text-xs font-semibold text-white hover:bg-[#5847b5]"
              >
                {t("sec.saved")}
              </button>
            </div>
          </div>
        ) : !totpEnabled ? (
          <div className="space-y-4">
            {!setupData ? (
              <>
                <div className="rounded-lg border border-amber-200 bg-amber-50 p-3.5 text-xs text-amber-900">
                  {t("sec.notEnabledHint")}
                </div>
                <button
                  type="button"
                  disabled={loading}
                  onClick={() => void handleStartSetup()}
                  className="flex w-full items-center justify-center gap-2 rounded-md bg-[#6c5fc7] px-4 py-2.5 text-xs font-semibold text-white hover:bg-[#5847b5] disabled:opacity-60"
                >
                  <ShieldCheck className="h-4 w-4" />
                  {loading ? t("sec.generating") : t("sec.startBind")}
                </button>
              </>
            ) : (
              <form onSubmit={handleEnable} className="space-y-4">
                <div className="flex flex-col items-center rounded-lg border border-[#e2dfec] bg-white p-4">
                  {/* eslint-disable-next-line @next/next/no-img-element */}
                  <img
                    src={setupData.qr_data_uri}
                    alt="2FA TOTP QR Code"
                    className="h-44 w-44 rounded-lg border border-[#efedf5]"
                  />
                  <p className="mt-2 text-xs text-[#6e6580]">{t("sec.scanHint")}</p>
                  <code className="mt-1 select-all rounded bg-[#f4f2f8] px-2.5 py-1 font-mono text-xs text-[#1d1729]">
                    {setupData.secret}
                  </code>
                </div>

                <div>
                  <label className="mb-1.5 block text-xs font-medium text-[#3e3446]">
                    {t("sec.enterCodeLabel")}
                  </label>
                  <input
                    type="text"
                    required
                    value={verifyCode}
                    onChange={(e) => setVerifyCode(e.target.value)}
                    placeholder={t("sec.enterCodePlaceholder")}
                    className="w-full rounded-md border border-[#d9d5e3] bg-white px-3 py-2 font-mono text-sm tracking-widest text-[#1d1729] outline-none focus:border-[#6c5fc7]"
                  />
                </div>

                <div className="flex gap-2">
                  <button
                    type="button"
                    onClick={() => setSetupData(null)}
                    className="rounded-md border border-[#d9d5e3] bg-white px-3 py-2 text-xs font-medium text-[#3e3446] hover:bg-[#faf9fc]"
                  >
                    {t("common.cancel")}
                  </button>
                  <button
                    type="submit"
                    disabled={loading}
                    className="flex-1 rounded-md bg-[#6c5fc7] px-4 py-2 text-xs font-semibold text-white hover:bg-[#5847b5] disabled:opacity-60"
                  >
                    {loading ? t("sec.verifying") : t("sec.confirmEnable")}
                  </button>
                </div>
              </form>
            )}
          </div>
        ) : (
          <form onSubmit={handleDisable} className="space-y-4">
            <div className="rounded-lg border border-emerald-200 bg-emerald-50 p-3.5 text-xs text-emerald-800">
              <div className="flex items-center gap-1.5 font-semibold">
                <ShieldCheck className="h-4 w-4" />
                {t("sec.protected")}
              </div>
            </div>

            <div className="space-y-3 border-t border-[#efedf5] pt-3">
              <p className="text-xs font-medium text-[#3e3446]">{t("sec.disablePrompt")}</p>
              <input
                type="password"
                required
                value={disablePassword}
                onChange={(e) => setDisablePassword(e.target.value)}
                placeholder={t("sec.currentPassword")}
                className="w-full rounded-md border border-[#d9d5e3] bg-white px-3 py-2 text-xs text-[#1d1729] outline-none focus:border-[#6c5fc7]"
              />
              <input
                type="text"
                required
                value={disableCode}
                onChange={(e) => setDisableCode(e.target.value)}
                placeholder={t("sec.codeOrRecovery")}
                className="w-full rounded-md border border-[#d9d5e3] bg-white px-3 py-2 font-mono text-xs text-[#1d1729] outline-none focus:border-[#6c5fc7]"
              />
              <button
                type="submit"
                disabled={loading}
                className="flex w-full items-center justify-center gap-1.5 rounded-md border border-rose-200 bg-rose-50 px-4 py-2 text-xs font-semibold text-rose-700 hover:bg-rose-100 disabled:opacity-60"
              >
                <ShieldOff className="h-3.5 w-3.5" />
                {loading ? t("sec.processing") : t("sec.disableBtn")}
              </button>
            </div>
          </form>
        )}
      </div>
    </div>
  );
}
