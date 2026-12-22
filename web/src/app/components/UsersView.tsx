"use client";

import { FormEvent, useEffect, useState } from "react";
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
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { useI18n } from "@/i18n/I18nProvider";
import type { ManagedUser, UserRole } from "@/types/patrol";

interface UsersViewProps {
  currentUserId?: number;
  currentUsername?: string;
  users?: ManagedUser[];
  initialUsers?: ManagedUser[];
  onRefresh?: () => void;
}

export function UsersView({
  currentUserId,
  currentUsername,
  users,
  initialUsers,
  onRefresh,
}: UsersViewProps) {
  const { locale } = useI18n();
  const isZh = locale === "zh";

  const [localUsers, setLocalUsers] = useState<ManagedUser[]>(
    initialUsers ?? users ?? [],
  );
  const list = users ?? localUsers;

  useEffect(() => {
    if (users === undefined && initialUsers !== undefined) {
      setLocalUsers(initialUsers);
    }
  }, [initialUsers, users]);

  const refresh = async () => {
    if (onRefresh) {
      onRefresh();
      return;
    }
    try {
      const res = await fetch("/api/users", { cache: "no-store" });
      if (!res.ok) return;
      const data = await res.json().catch(() => ({}));
      if (Array.isArray(data.users)) setLocalUsers(data.users);
    } catch {
      // Silently ignore refresh failures; mutations surface their own errors.
    }
  };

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
      setNotice(
        isZh ? `用户「${data.user.username}」已创建。` : `User "${data.user.username}" created.`,
      );
      void refresh();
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
      setNotice(
        isZh ? `已更新用户「${target.username}」。` : `Updated user "${target.username}".`,
      );
      void refresh();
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
      void refresh();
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
      void refresh();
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
      setNotice(
        isZh ? `已删除用户「${target.username}」。` : `Deleted user "${target.username}".`,
      );
      void refresh();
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
              ? `当前共 ${list.length} 个账户。管理员可新增成员、分配角色、停用账号（立即踢下线）以及重置密码或 2FA。`
              : `${list.length} accounts total. Manage roles, disable accounts (revokes active sessions), and reset passwords or 2FA.`}
          </p>
        </div>

        <Button size="sm" onClick={() => setShowCreate(true)}>
          <Plus className="h-3.5 w-3.5" />
          {isZh ? "新建用户" : "New User"}
        </Button>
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

      <Card className="overflow-hidden">
        <Table>
          <TableHeader>
            <TableRow className="bg-[#faf9fc] hover:bg-[#faf9fc]">
              <TableHead>{isZh ? "用户" : "User"}</TableHead>
              <TableHead className="w-[130px]">{isZh ? "角色" : "Role"}</TableHead>
              <TableHead className="w-[100px]">{isZh ? "状态" : "Status"}</TableHead>
              <TableHead className="w-[95px]">2FA</TableHead>
              <TableHead className="w-[120px]">{isZh ? "创建时间" : "Created"}</TableHead>
              <TableHead className="text-right">{isZh ? "管理操作" : "Actions"}</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {list.map((u) => {
              const isSelf =
                currentUserId !== undefined
                  ? u.id === currentUserId
                  : currentUsername !== undefined && u.username === currentUsername;
              return (
                <TableRow key={u.id} className="text-xs">
                  <TableCell className="min-w-0">
                    <div className="flex items-center gap-1.5">
                      <span className="truncate font-semibold text-[#1d1729]">{u.username}</span>
                      {isSelf && (
                        <Badge
                          variant="secondary"
                          className="rounded bg-[#eff6ff] px-1.5 py-0.5 text-[10px] font-semibold text-[#1e40af]"
                        >
                          {isZh ? "当前" : "You"}
                        </Badge>
                      )}
                    </div>
                    {u.display_name && (
                      <div className="truncate text-[11px] text-[#6e6580]">{u.display_name}</div>
                    )}
                  </TableCell>

                  <TableCell>
                    <Select
                      value={u.role}
                      disabled={isSelf}
                      onValueChange={(value) =>
                        void handleUpdate(u, { role: value as UserRole })
                      }
                    >
                      <SelectTrigger className="h-7 w-[104px] px-2 text-[11.5px] font-medium text-[#2b223d]">
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectItem value="admin">admin</SelectItem>
                        <SelectItem value="member">member</SelectItem>
                        <SelectItem value="viewer">viewer</SelectItem>
                      </SelectContent>
                    </Select>
                  </TableCell>

                  <TableCell>
                    <Badge
                      variant={u.is_active ? "success" : "outline"}
                      className={`gap-1 ${
                        u.is_active
                          ? ""
                          : "border-transparent bg-rose-50 text-rose-700 ring-1 ring-inset ring-rose-200"
                      }`}
                    >
                      <span
                        className={`h-1.5 w-1.5 rounded-full ${
                          u.is_active ? "bg-emerald-500" : "bg-rose-500"
                        }`}
                      />
                      {u.is_active ? (isZh ? "启用" : "Active") : isZh ? "停用" : "Disabled"}
                    </Badge>
                  </TableCell>

                  <TableCell>
                    <span
                      className={`inline-flex items-center gap-1 text-[11px] font-medium ${
                        u.totp_enabled ? "text-emerald-700" : "text-[#8b829c]"
                      }`}
                    >
                      <ShieldCheck className="h-3.5 w-3.5" />
                      {u.totp_enabled ? (isZh ? "已开启" : "On") : isZh ? "未开启" : "Off"}
                    </span>
                  </TableCell>

                  <TableCell className="text-[11px] text-[#6e6580]">
                    {new Date(u.created_at).toLocaleDateString(isZh ? "zh-CN" : "en-US")}
                  </TableCell>

                  <TableCell>
                    <div className="flex items-center justify-end gap-1">
                      <Button
                        variant="ghost"
                        size="icon"
                        onClick={() => {
                          setResetTarget(u);
                          setNewPassword("");
                        }}
                        className="h-7 w-7 text-[#5f5670] hover:bg-[#eff6ff] hover:text-[#2563eb]"
                        title={isZh ? "重置密码" : "Reset password"}
                      >
                        <KeyRound className="h-3.5 w-3.5" />
                      </Button>

                      {u.totp_enabled && (
                        <Button
                          variant="ghost"
                          size="icon"
                          onClick={() => void handleReset2FA(u)}
                          className="h-7 w-7 text-[#5f5670] hover:bg-amber-50 hover:text-amber-700"
                          title={isZh ? "重置 2FA" : "Reset 2FA"}
                        >
                          <ShieldOff className="h-3.5 w-3.5" />
                        </Button>
                      )}

                      {!isSelf && (
                        <>
                          <Button
                            variant="ghost"
                            size="icon"
                            onClick={() => void handleUpdate(u, { is_active: !u.is_active })}
                            className={`h-7 w-7 ${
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
                          </Button>

                          <Button
                            variant="ghost"
                            size="icon"
                            onClick={() => void handleDelete(u)}
                            className="h-7 w-7 text-[#9c94ad] hover:bg-rose-50 hover:text-rose-600"
                            title={isZh ? "删除用户" : "Delete user"}
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </Button>
                        </>
                      )}
                    </div>
                  </TableCell>
                </TableRow>
              );
            })}
          </TableBody>
        </Table>
      </Card>

      {/* 新建用户弹窗 */}
      <Dialog open={showCreate} onOpenChange={setShowCreate}>
        <DialogContent className="max-w-md bg-white">
          <form onSubmit={handleCreate} className="space-y-3.5">
            <DialogHeader>
              <DialogTitle className="text-sm font-bold text-[#1d1729]">
                {isZh ? "新建平台用户" : "Create User"}
              </DialogTitle>
            </DialogHeader>

            <div className="space-y-1.5">
              <Label htmlFor="new-username" className="text-xs font-semibold text-[#3e3446]">
                {isZh ? "用户名" : "Username"}
              </Label>
              <Input
                id="new-username"
                type="text"
                required
                autoFocus
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                placeholder="e.g. alice"
                className="h-9 text-xs"
              />
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="new-display-name" className="text-xs font-semibold text-[#3e3446]">
                {isZh ? "显示名称（可选）" : "Display Name (optional)"}
              </Label>
              <Input
                id="new-display-name"
                type="text"
                value={displayName}
                onChange={(e) => setDisplayName(e.target.value)}
                placeholder={isZh ? "例如：SRE 值班同学" : "e.g. SRE On-call"}
                className="h-9 text-xs"
              />
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="new-password" className="text-xs font-semibold text-[#3e3446]">
                {isZh ? "初始密码（至少 6 位）" : "Initial Password (min 6 chars)"}
              </Label>
              <Input
                id="new-password"
                type="password"
                required
                minLength={6}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="******"
                className="h-9 text-xs"
              />
            </div>

            <div className="space-y-1.5">
              <Label className="text-xs font-semibold text-[#3e3446]">
                {isZh ? "角色权限" : "Role"}
              </Label>
              <Select value={role} onValueChange={(v) => setRole(v as UserRole)}>
                <SelectTrigger className="h-9 text-xs">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="member">
                    {isZh ? "member（协作运维成员）" : "member (collaborator)"}
                  </SelectItem>
                  <SelectItem value="viewer">
                    {isZh ? "viewer（只读查看成员）" : "viewer (read-only)"}
                  </SelectItem>
                  <SelectItem value="admin">
                    {isZh ? "admin（系统管理员）" : "admin (administrator)"}
                  </SelectItem>
                </SelectContent>
              </Select>
            </div>

            <DialogFooter className="pt-1">
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => setShowCreate(false)}
              >
                {isZh ? "取消" : "Cancel"}
              </Button>
              <Button type="submit" size="sm" disabled={submitting}>
                {submitting ? "..." : isZh ? "创建用户" : "Create"}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      {/* 重置密码弹窗 */}
      <Dialog
        open={Boolean(resetTarget)}
        onOpenChange={(open) => !open && setResetTarget(null)}
      >
        <DialogContent className="max-w-sm bg-white">
          {resetTarget && (
            <form onSubmit={handleResetPassword} className="space-y-3.5">
              <DialogHeader>
                <DialogTitle className="text-sm font-bold text-[#1d1729]">
                  {isZh
                    ? `重置「${resetTarget.username}」密码`
                    : `Reset Password for ${resetTarget.username}`}
                </DialogTitle>
              </DialogHeader>

              <Input
                type="password"
                required
                minLength={6}
                autoFocus
                value={newPassword}
                onChange={(e) => setNewPassword(e.target.value)}
                placeholder={isZh ? "输入新密码（至少 6 位）" : "New password (min 6 chars)"}
                className="h-9 text-xs"
              />

              <DialogFooter>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => setResetTarget(null)}
                >
                  {isZh ? "取消" : "Cancel"}
                </Button>
                <Button type="submit" size="sm" disabled={submitting}>
                  {submitting ? "..." : isZh ? "确认重置" : "Confirm Reset"}
                </Button>
              </DialogFooter>
            </form>
          )}
        </DialogContent>
      </Dialog>
    </div>
  );
}
