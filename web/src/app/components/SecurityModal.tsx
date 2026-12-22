"use client";

import { FormEvent, useState } from "react";
import { AlertTriangle, CheckCircle2, Copy, ShieldCheck, ShieldOff } from "lucide-react";
import { useI18n } from "@/i18n/I18nProvider";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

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
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="max-w-md p-6">
        <DialogHeader>
          <div className="flex items-center gap-2">
            <DialogTitle className="text-base font-bold">{t("sec.title")}</DialogTitle>
            <Badge variant={totpEnabled ? "success" : "warning"}>
              {totpEnabled ? "2FA ON" : "2FA OFF"}
            </Badge>
          </div>
          <DialogDescription className="text-xs">
            {t("sec.currentAdmin", { username })}
          </DialogDescription>
        </DialogHeader>

        {errorMsg && (
          <div className="flex items-center gap-2 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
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

            <div className="grid grid-cols-2 gap-2 rounded-lg border border-border bg-muted/40 p-3 font-mono text-xs text-foreground">
              {recoveryCodes.map((c) => (
                <div key={c} className="rounded border border-border bg-white px-2.5 py-1.5 text-center">
                  {c}
                </div>
              ))}
            </div>

            <div className="flex gap-2">
              <Button
                type="button"
                variant="outline"
                className="h-9 flex-1 text-xs"
                onClick={() => void handleCopyCodes()}
              >
                <Copy className="h-3.5 w-3.5" />
                {copied ? t("sec.copied") : t("sec.copyAll")}
              </Button>
              <Button
                type="button"
                className="h-9 px-4 text-xs"
                onClick={() => {
                  setRecoveryCodes(null);
                  onClose();
                }}
              >
                {t("sec.saved")}
              </Button>
            </div>
          </div>
        ) : !totpEnabled ? (
          <div className="space-y-4">
            {!setupData ? (
              <>
                <div className="rounded-lg border border-amber-200 bg-amber-50 p-3.5 text-xs text-amber-900">
                  {t("sec.notEnabledHint")}
                </div>
                <Button
                  type="button"
                  disabled={loading}
                  onClick={() => void handleStartSetup()}
                  className="h-9 w-full text-xs font-semibold"
                >
                  <ShieldCheck className="h-4 w-4" />
                  {loading ? t("sec.generating") : t("sec.startBind")}
                </Button>
              </>
            ) : (
              <form onSubmit={handleEnable} className="space-y-4">
                <div className="flex flex-col items-center rounded-lg border border-border bg-white p-4">
                  {/* eslint-disable-next-line @next/next/no-img-element */}
                  <img
                    src={setupData.qr_data_uri}
                    alt="2FA TOTP QR Code"
                    className="h-44 w-44 rounded-lg border border-border"
                  />
                  <p className="mt-2 text-xs text-muted-foreground">{t("sec.scanHint")}</p>
                  <code className="mt-1 select-all rounded bg-muted px-2.5 py-1 font-mono text-xs text-foreground">
                    {setupData.secret}
                  </code>
                </div>

                <div className="space-y-1.5">
                  <Label htmlFor="security-verify-code" className="text-xs font-medium">
                    {t("sec.enterCodeLabel")}
                  </Label>
                  <Input
                    id="security-verify-code"
                    type="text"
                    required
                    value={verifyCode}
                    onChange={(e) => setVerifyCode(e.target.value)}
                    placeholder={t("sec.enterCodePlaceholder")}
                    className="h-9 font-mono tracking-widest"
                  />
                </div>

                <div className="flex gap-2">
                  <Button
                    type="button"
                    variant="outline"
                    className="h-9 text-xs"
                    onClick={() => setSetupData(null)}
                  >
                    {t("common.cancel")}
                  </Button>
                  <Button
                    type="submit"
                    disabled={loading}
                    className="h-9 flex-1 text-xs font-semibold"
                  >
                    {loading ? t("sec.verifying") : t("sec.confirmEnable")}
                  </Button>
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

            <div className="space-y-3 border-t border-border pt-3">
              <p className="text-xs font-medium">{t("sec.disablePrompt")}</p>
              <Input
                type="password"
                required
                value={disablePassword}
                onChange={(e) => setDisablePassword(e.target.value)}
                placeholder={t("sec.currentPassword")}
                className="h-9 text-xs"
              />
              <Input
                type="text"
                required
                value={disableCode}
                onChange={(e) => setDisableCode(e.target.value)}
                placeholder={t("sec.codeOrRecovery")}
                className="h-9 font-mono text-xs"
              />
              <Button
                type="submit"
                disabled={loading}
                variant="outline"
                className="h-9 w-full border-rose-200 bg-rose-50 text-xs font-semibold text-rose-700 hover:bg-rose-100 hover:text-rose-700"
              >
                <ShieldOff className="h-3.5 w-3.5" />
                {loading ? t("sec.processing") : t("sec.disableBtn")}
              </Button>
            </div>
          </form>
        )}
      </DialogContent>
    </Dialog>
  );
}
