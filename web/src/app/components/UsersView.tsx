"use client";

import { FormEvent, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  KeyRound,
  Plus,
  ShieldCheck,
  ShieldOff,
  Trash2,
  UserCheck,
  UserX,
  X,
} from "lucide-react";
import { useI18n } from "@/i18n/I18nProvider";
import type { ManagedUser, UserRole } from "@/types/patrol";

interface UsersViewProps {
  currentUserId: number;
  users: ManagedUser[];
  onRefresh: () => void;
}

export function UsersView({ currentUserId, users, onRefresh }: UsersViewProps) {
  const { locale } = useI18n();
  const isZh = locale === "zh";

  const [showCreate, setShowCreate] = useState(false);
  const [username, setUsername] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [password, setPassword] = useState("");
  const [role, setRole] = useState<UserRole>("member");
  const [submitting, setSubmitting] = useState(false);

  const [resetTarget, setResetTarget] = useState<ManagedUser | null>(null);
  const [newPassword, setNewPassword] = useState("");

  const [notice, setNotice] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const handleCreate = async (e: FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    setErrorMsg(null);
    setNotice(null);
    try {
      const res = await fetch("/api/users", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          username: username.trim(),
          display_name: displayName.trim(),
          password,
          role,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      setShowCreate(false);
      setUsername("");
      setDisplayName("");
      setPassword("");
      setRole("member");
      setNotice(isZh ? `用户「${data.user.username}」已创建。` : `User "${data.user.username}" created.`);
      onRefresh();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setSubmitting(false);
    }
  };

  const handleUpdate = async (
    target: ManagedUser,
    patch: { role?: UserRole; is_active?: boolean },
  ) => {
    setErrorMsg(null);
    setNotice(null);
    try {
      const res = await fetch(`/api/users/${target.id}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(patch),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      setNotice(isZh ? `已更新用户「${target.username}」。` : `Updated user "${target.username}".`);
      onRefresh();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    }
  };

  const handleResetPassword = async (e: FormEvent) => {
    e.preventDefault();
    if (!resetTarget) return;
    setSubmitting(true);
    setErrorMsg(null);
    setNotice(null);
    try {
      const res = await fetch(`/api/users/${resetTarget.id}/reset-password`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ new_password: newPassword }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      setNotice(
        isZh
          ? `已重置「${resetTarget.username}」的密码并强制重新登录。`
          : `Password reset for "${resetTarget.username}".`,
      );
      setResetTarget(null);
      setNewPassword("");
      onRefresh();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setSubmitting(false);
    }
  };

  const handleReset2FA = async (target: ManagedUser) => {
    setErrorMsg(null);
    setNotice(null);
    try {
      const res = await fetch(`/api/users/${target.id}/reset-2fa`, { method: "POST" });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      setNotice(
        isZh
          ? `已重置「${target.username}」的 2FA 绑定。`
          : `2FA reset for "${target.username}".`,
      );
      onRefresh();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    }
  };

  const handleDelete = async (target: ManagedUser) => {
    setErrorMsg(null);
    setNotice(null);
    try {
      const res = await fetch(`/api/users/${target.id}`, { method: "DELETE" });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      setNotice(isZh ? `已删除用户「${target.username}」。` : `Deleted user "${target.username}".`);
      onRefresh();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    }
  };

  return (
    <div className="mx-auto max-w-5xl px-5 py-5">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-sm font-bold text-[#1d1729]">
            {isZh ? "用户管理系统（仅管理员可见）" : "User Management (Admin Only)"}
          </h2>
          <p className="mt-0.5 text-xs text-[#6e6580]">
            {isZh
              ? `当前共 ${users.length} 个账户。管理员可新增成员、分配角色、停用账号（立即踢下线）以及重置密码或 2FA。`
              : `${users.length} accounts total. Manage roles, disable accounts (revokes active sessions), and reset passwords or 2FA.`}
          </p>
        </div>

        <button
          type="button"
          onClick={() => setShowCreate(true)}
          className="inline-flex h-8 items-center gap-1.5 rounded-md bg-[#2563eb] px-3.5 text-xs font-semibold text-white shadow-xs hover:bg-[#1d4ed8]"
        >
          <Plus className="h-3.5 w-3.5" />
          {isZh ? "新建用户" : "New User"}
        </button>
      </div>

      {errorMsg && (
        <div className="mb-3 flex items-center gap-2 rounded-md border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
          <AlertTriangle className="h-4 w-4 shrink-0" />
          <span>{errorMsg}</span>
        </div>
      )}

      {notice && (
        <div className="mb-3 flex items-center gap-2 rounded-md border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-700">
          <CheckCircle2 className="h-4 w-4 shrink-0" />
          <span>{notice}</span>
        </div>
      )}

      <div className="overflow-hidden rounded-md border border-[#e2dfec] bg-white">
        <div className="grid grid-cols-[1.2fr_120px_90px_95px_140px_180px] border-b border-[#e6e4ec] bg-[#faf9fc] px-4 py-2 text-[11px] font-semibold text-[#6e6580]">
          <div>{isZh ? "用户" : "User"}</div>
          <div>{isZh ? "角色" : "Role"}</div>
          <div>{isZh ? "状态" : "Status"}</div>
          <div>2FA</div>
          <div>{isZh ? "创建时间" : "Created"}</div>
          <div className="text-right">{isZh ? "管理操作" : "Actions"}</div>
        </div>

        <div className="divide-y divide-[#efedf5]">
          {users.map((u) => {
            const isSelf = u.id === currentUserId;
            return (
              <div
                key={u.id}
                className="grid grid-cols-[1.2fr_120px_90px_95px_140px_180px] items-center px-4 py-3 text-xs hover:bg-[#faf9fc]"
              >
                <div className="min-w-0 pr-3">
                  <div className="flex items-center gap-1.5">
                    <span className="truncate font-semibold text-[#1d1729]">{u.username}</span>
                    {isSelf && (
                      <span className="rounded bg-[#eff6ff] px-1.5 py-0.5 text-[10px] font-semibold text-[#1e40af]">
                        {isZh ? "当前" : "You"}
                      </span>
                    )}
                  </div>
                  {u.display_name && (
                    <div className="truncate text-[11px] text-[#6e6580]">{u.display_name}</div>
                  )}
                </div>

                <div>
                  <select
                    value={u.role}
                    disabled={isSelf}
                    onChange={(e) => void handleUpdate(u, { role: e.target.value as UserRole })}
                    className="rounded border border-[#d9d5e3] bg-white px-2 py-1 text-[11.5px] font-medium text-[#2b223d] outline-none focus:border-[#2563eb] disabled:cursor-not-allowed disabled:bg-[#f6f5f9] disabled:text-[#8b829c]"
                  >
                    <option value="admin">admin</option>
                    <option value="member">member</option>
                    <option value="viewer">viewer</option>
                  </select>
                </div>

                <div>
                  <span
                    className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-semibold ${
                      u.is_active
                        ? "bg-emerald-50 text-emerald-700"
                        : "bg-rose-50 text-rose-700"
                    }`}
                  >
                    <span
                      className={`h-1.5 w-1.5 rounded-full ${
                        u.is_active ? "bg-emerald-500" : "bg-rose-500"
                      }`}
                    />
                    {u.is_active ? (isZh ? "启用" : "Active") : isZh ? "停用" : "Disabled"}
                  </span>
                </div>

                <div>
                  <span
                    className={`inline-flex items-center gap-1 text-[11px] font-medium ${
                      u.totp_enabled ? "text-emerald-700" : "text-[#8b829c]"
                    }`}
                  >
                    <ShieldCheck className="h-3.5 w-3.5" />
                    {u.totp_enabled ? (isZh ? "已开启" : "On") : isZh ? "未开启" : "Off"}
                  </span>
                </div>

                <div className="text-[11px] text-[#6e6580]">
                  {new Date(u.created_at).toLocaleDateString(isZh ? "zh-CN" : "en-US")}
                </div>

                <div className="flex items-center justify-end gap-1">
                  <button
                    type="button"
                    onClick={() => {
                      setResetTarget(u);
                      setNewPassword("");
                    }}
                    className="rounded p-1.5 text-[#5f5670] hover:bg-[#eff6ff] hover:text-[#2563eb]"
                    title={isZh ? "重置密码" : "Reset password"}
                  >
                    <KeyRound className="h-3.5 w-3.5" />
                  </button>

                  {u.totp_enabled && (
                    <button
                      type="button"
                      onClick={() => void handleReset2FA(u)}
                      className="rounded p-1.5 text-[#5f5670] hover:bg-amber-50 hover:text-amber-700"
                      title={isZh ? "重置 2FA" : "Reset 2FA"}
                    >
                      <ShieldOff className="h-3.5 w-3.5" />
                    </button>
                  )}

                  {!isSelf && (
                    <>
                      <button
                        type="button"
                        onClick={() => void handleUpdate(u, { is_active: !u.is_active })}
                        className={`rounded p-1.5 ${
                          u.is_active
                            ? "text-[#5f5670] hover:bg-amber-50 hover:text-amber-700"
                            : "text-emerald-600 hover:bg-emerald-50"
                        }`}
                        title={
                          u.is_active
                            ? isZh
                              ? "停用账号"
                              : "Disable account"
                            : isZh
                              ? "启用账号"
                              : "Enable account"
                        }
                      >
                        {u.is_active ? (
                          <UserX className="h-3.5 w-3.5" />
                        ) : (
                          <UserCheck className="h-3.5 w-3.5" />
                        )}
                      </button>

                      <button
                        type="button"
                        onClick={() => void handleDelete(u)}
                        className="rounded p-1.5 text-[#9c94ad] hover:bg-rose-50 hover:text-rose-600"
                        title={isZh ? "删除用户" : "Delete user"}
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      </div>

      {/* 新建用户弹窗 */}
      {showCreate && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-[#1d1729]/30 p-4"
          onClick={() => setShowCreate(false)}
        >
          <form
            onSubmit={handleCreate}
            onClick={(e) => e.stopPropagation()}
            className="w-full max-w-md space-y-3.5 rounded-xl border border-[#e2dfec] bg-white p-5 shadow-xl"
          >
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-bold text-[#1d1729]">
                {isZh ? "新建平台用户" : "Create User"}
              </h3>
              <button
                type="button"
                onClick={() => setShowCreate(false)}
                className="rounded p-1 text-[#6e6580] hover:bg-[#f4f2f8]"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div>
              <label className="mb-1 block text-xs font-semibold text-[#3e3446]">
                {isZh ? "用户名" : "Username"}
              </label>
              <input
                type="text"
                required
                autoFocus
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                placeholder="e.g. alice"
                className="w-full rounded-md border border-[#d9d5e3] px-3 py-2 text-xs outline-none focus:border-[#2563eb]"
              />
            </div>

            <div>
              <label className="mb-1 block text-xs font-semibold text-[#3e3446]">
                {isZh ? "显示名称（可选）" : "Display Name (optional)"}
              </label>
              <input
                type="text"
                value={displayName}
                onChange={(e) => setDisplayName(e.target.value)}
                placeholder={isZh ? "例如：SRE 值班同学" : "e.g. SRE On-call"}
                className="w-full rounded-md border border-[#d9d5e3] px-3 py-2 text-xs outline-none focus:border-[#2563eb]"
              />
            </div>

            <div>
              <label className="mb-1 block text-xs font-semibold text-[#3e3446]">
                {isZh ? "初始密码（至少 6 位）" : "Initial Password (min 6 chars)"}
              </label>
              <input
                type="password"
                required
                minLength={6}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="******"
                className="w-full rounded-md border border-[#d9d5e3] px-3 py-2 text-xs outline-none focus:border-[#2563eb]"
              />
            </div>

            <div>
              <label className="mb-1 block text-xs font-semibold text-[#3e3446]">
                {isZh ? "角色权限" : "Role"}
              </label>
              <select
                value={role}
                onChange={(e) => setRole(e.target.value as UserRole)}
                className="w-full rounded-md border border-[#d9d5e3] bg-white px-3 py-2 text-xs outline-none focus:border-[#2563eb]"
              >
                <option value="member">member（协作运维成员）</option>
                <option value="viewer">viewer（只读查看成员）</option>
                <option value="admin">admin（系统管理员）</option>
              </select>
            </div>

            <div className="flex justify-end gap-2 pt-1">
              <button
                type="button"
                onClick={() => setShowCreate(false)}
                className="rounded-md border border-[#d9d5e3] bg-white px-3 py-1.5 text-xs font-medium text-[#3e3446]"
              >
                {isZh ? "取消" : "Cancel"}
              </button>
              <button
                type="submit"
                disabled={submitting}
                className="rounded-md bg-[#2563eb] px-4 py-1.5 text-xs font-semibold text-white hover:bg-[#1d4ed8] disabled:opacity-60"
              >
                {submitting ? "..." : isZh ? "创建用户" : "Create"}
              </button>
            </div>
          </form>
        </div>
      )}

      {/* 重置密码弹窗 */}
      {resetTarget && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-[#1d1729]/30 p-4"
          onClick={() => setResetTarget(null)}
        >
          <form
            onSubmit={handleResetPassword}
            onClick={(e) => e.stopPropagation()}
            className="w-full max-w-sm space-y-3.5 rounded-xl border border-[#e2dfec] bg-white p-5 shadow-xl"
          >
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-bold text-[#1d1729]">
                {isZh ? `重置「${resetTarget.username}」密码` : `Reset Password for ${resetTarget.username}`}
              </h3>
              <button
                type="button"
                onClick={() => setResetTarget(null)}
                className="rounded p-1 text-[#6e6580] hover:bg-[#f4f2f8]"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <input
              type="password"
              required
              minLength={6}
              autoFocus
              value={newPassword}
              onChange={(e) => setNewPassword(e.target.value)}
              placeholder={isZh ? "输入新密码（至少 6 位）" : "New password (min 6 chars)"}
              className="w-full rounded-md border border-[#d9d5e3] px-3 py-2 text-xs outline-none focus:border-[#2563eb]"
            />

            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setResetTarget(null)}
                className="rounded-md border border-[#d9d5e3] bg-white px-3 py-1.5 text-xs font-medium text-[#3e3446]"
              >
                {isZh ? "取消" : "Cancel"}
              </button>
              <button
                type="submit"
                disabled={submitting}
                className="rounded-md bg-[#2563eb] px-4 py-1.5 text-xs font-semibold text-white hover:bg-[#1d4ed8] disabled:opacity-60"
              >
                {submitting ? "..." : isZh ? "确认重置" : "Confirm Reset"}
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}
