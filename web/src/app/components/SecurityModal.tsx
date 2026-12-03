"use client";

import { FormEvent, useState } from "react";
import { AlertTriangle, CheckCircle2, Copy, ShieldCheck, ShieldOff, X } from "lucide-react";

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
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4 backdrop-blur-xs">
      <div className="w-full max-w-md rounded-2xl border border-slate-200 bg-white p-6 shadow-xl">
        <div className="mb-4 flex items-center justify-between">
          <div>
            <h2 className="text-base font-bold text-slate-900">账号安全与 2FA 设置</h2>
            <p className="text-xs text-slate-500">当前管理员：{username}</p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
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

        {/* 刚开启 2FA：一次性展示恢复码 */}
        {recoveryCodes ? (
          <div className="space-y-4">
            <div className="rounded-xl border border-emerald-200 bg-emerald-50 p-3.5 text-xs text-emerald-800">
              <div className="mb-1 flex items-center gap-1.5 font-semibold">
                <CheckCircle2 className="h-4 w-4" />
                2FA 已成功开启！请立即妥善保存以下一次性恢复码
              </div>
              每个恢复码仅可使用一次，关闭弹窗后将无法再次查看。
            </div>

            <div className="grid grid-cols-2 gap-2 rounded-xl border border-slate-200 bg-slate-50 p-3 font-mono text-xs text-slate-800">
              {recoveryCodes.map((c) => (
                <div key={c} className="rounded bg-white px-2.5 py-1.5 text-center border border-slate-200">
                  {c}
                </div>
              ))}
            </div>

            <div className="flex gap-2">
              <button
                type="button"
                onClick={() => void handleCopyCodes()}
                className="inline-flex flex-1 items-center justify-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
              >
                <Copy className="h-3.5 w-3.5" />
                {copied ? "已复制全部恢复码" : "复制全部恢复码"}
              </button>
              <button
                type="button"
                onClick={() => {
                  setRecoveryCodes(null);
                  onClose();
                }}
                className="rounded-lg bg-slate-900 px-4 py-2 text-xs font-semibold text-white hover:bg-slate-800"
              >
                我已保存
              </button>
            </div>
          </div>
        ) : !totpEnabled ? (
          /* 未开启 2FA */
          <div className="space-y-4">
            {!setupData ? (
              <>
                <div className="rounded-xl border border-amber-200 bg-amber-50 p-3.5 text-xs text-amber-900">
                  当前尚未开启两步验证（2FA）。建议绑定 Google Authenticator / 1Password / 飞书安全中心，防止密码泄露导致巡查台被未授权访问。
                </div>
                <button
                  type="button"
                  disabled={loading}
                  onClick={() => void handleStartSetup()}
                  className="flex w-full items-center justify-center gap-2 rounded-lg bg-slate-900 px-4 py-2.5 text-xs font-semibold text-white hover:bg-slate-800 disabled:opacity-60"
                >
                  <ShieldCheck className="h-4 w-4" />
                  {loading ? "生成密钥中..." : "开始绑定 TOTP 认证器"}
                </button>
              </>
            ) : (
              <form onSubmit={handleEnable} className="space-y-4">
                <div className="flex flex-col items-center rounded-xl border border-slate-200 bg-white p-4">
                  {/* eslint-disable-next-line @next/next/no-img-element */}
                  <img
                    src={setupData.qr_data_uri}
                    alt="2FA TOTP QR Code"
                    className="h-44 w-44 rounded-lg border border-slate-100"
                  />
                  <p className="mt-2 text-xs text-slate-500">
                    使用认证器 App 扫描上方二维码，或手动输入密钥：
                  </p>
                  <code className="mt-1 rounded bg-slate-100 px-2.5 py-1 font-mono text-xs text-slate-800 select-all">
                    {setupData.secret}
                  </code>
                </div>

                <div>
                  <label className="mb-1.5 block text-xs font-medium text-slate-700">
                    输入认证器生成的 6 位验证码确认绑定
                  </label>
                  <input
                    type="text"
                    required
                    value={verifyCode}
                    onChange={(e) => setVerifyCode(e.target.value)}
                    placeholder="6 位数字验证码"
                    className="w-full rounded-lg border border-slate-200 bg-white px-3 py-2 font-mono text-sm tracking-widest text-slate-900 outline-none focus:border-slate-900"
                  />
                </div>

                <div className="flex gap-2">
                  <button
                    type="button"
                    onClick={() => setSetupData(null)}
                    className="rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
                  >
                    取消
                  </button>
                  <button
                    type="submit"
                    disabled={loading}
                    className="flex-1 rounded-lg bg-slate-900 px-4 py-2 text-xs font-semibold text-white hover:bg-slate-800 disabled:opacity-60"
                  >
                    {loading ? "校验中..." : "确认开启 2FA"}
                  </button>
                </div>
              </form>
            )}
          </div>
        ) : (
          /* 已开启 2FA */
          <form onSubmit={handleDisable} className="space-y-4">
            <div className="rounded-xl border border-emerald-200 bg-emerald-50 p-3.5 text-xs text-emerald-800">
              <div className="flex items-center gap-1.5 font-semibold">
                <ShieldCheck className="h-4 w-4" />
                两步验证（TOTP 2FA）已开启保护
              </div>
            </div>

            <div className="space-y-3 border-t border-slate-100 pt-3">
              <p className="text-xs font-medium text-slate-700">如需关闭 2FA，请验证当前密码与动态码：</p>
              <input
                type="password"
                required
                value={disablePassword}
                onChange={(e) => setDisablePassword(e.target.value)}
                placeholder="当前管理员密码"
                className="w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs text-slate-900 outline-none focus:border-slate-900"
              />
              <input
                type="text"
                required
                value={disableCode}
                onChange={(e) => setDisableCode(e.target.value)}
                placeholder="6 位动态码或恢复码"
                className="w-full rounded-lg border border-slate-200 bg-white px-3 py-2 font-mono text-xs text-slate-900 outline-none focus:border-slate-900"
              />
              <button
                type="submit"
                disabled={loading}
                className="flex w-full items-center justify-center gap-1.5 rounded-lg border border-rose-200 bg-rose-50 px-4 py-2 text-xs font-semibold text-rose-700 hover:bg-rose-100 disabled:opacity-60"
              >
                <ShieldOff className="h-3.5 w-3.5" />
                {loading ? "处理中..." : "关闭 2FA"}
              </button>
            </div>
          </form>
        )}
      </div>
    </div>
  );
}
