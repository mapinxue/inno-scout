import { RunnersView } from "@/app/components/RunnersView";
import { serverFetchJson } from "@/lib/server-api";
import type { RunnerRecord } from "@/types/patrol";

export const dynamic = "force-dynamic";

interface RunnersResponse {
  runners?: RunnerRecord[];
}

export default async function RunnersPage() {
  const data = await serverFetchJson<RunnersResponse | RunnerRecord[]>("/api/runners");
  const runners = Array.isArray(data)
    ? data
    : Array.isArray(data?.runners)
      ? data.runners
      : [];

  return <RunnersView initialRunners={runners} />;
}
