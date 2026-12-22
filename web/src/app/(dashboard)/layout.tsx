import { Suspense } from "react";
import { AppShell } from "@/app/components/AppShell";
import { getDashboardShellData } from "@/lib/server-api";

export const dynamic = "force-dynamic";

export default async function DashboardLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  const { user, projects } = await getDashboardShellData();

  return (
    <Suspense fallback={null}>
      <AppShell user={user} initialProjects={projects}>
        {children}
      </AppShell>
    </Suspense>
  );
}
