import { ShieldAlert } from "lucide-react";
import { UsersView } from "@/app/components/UsersView";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { serverFetchJson } from "@/lib/server-api";
import type { ManagedUser } from "@/types/patrol";

export const dynamic = "force-dynamic";

interface AuthMeUser {
  id?: number;
  username?: string;
  role?: string;
  is_admin?: boolean;
}

interface AuthMeResponse extends AuthMeUser {
  user?: AuthMeUser;
}

interface UsersResponse {
  users?: ManagedUser[];
}

export default async function UsersPage() {
  const meRaw = await serverFetchJson<AuthMeResponse>("/api/auth/me");
  const meSource = meRaw?.user ?? meRaw;
  const isAdmin =
    typeof meSource?.is_admin === "boolean"
      ? meSource.is_admin
      : meSource?.role === "admin";
  const username = typeof meSource?.username === "string" ? meSource.username : undefined;

  if (!isAdmin) {
    return (
      <div className="mx-auto max-w-5xl px-5 py-5">
        <Card className="mx-auto max-w-md">
          <CardHeader className="items-center text-center">
            <div className="mb-2 grid h-11 w-11 place-items-center rounded-xl bg-[#eff6ff] text-[#2563eb]">
              <ShieldAlert className="h-5 w-5" />
            </div>
            <CardTitle className="text-[#1d1729]">
              需要管理员权限 / Admin Access Required
            </CardTitle>
            <CardDescription className="text-xs">
              仅系统管理员可以访问用户管理页面。
              <br />
              Only system administrators can access user management.
            </CardDescription>
          </CardHeader>
          <CardContent />
        </Card>
      </div>
    );
  }

  const usersRaw = await serverFetchJson<UsersResponse | ManagedUser[]>("/api/users");
  const users = Array.isArray(usersRaw)
    ? usersRaw
    : Array.isArray(usersRaw?.users)
      ? usersRaw.users
      : [];

  return (
    <UsersView
      initialUsers={users}
      currentUsername={username}
      currentUserId={meSource?.id}
    />
  );
}
