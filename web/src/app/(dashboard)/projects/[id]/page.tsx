import Link from "next/link";
import { ArrowLeft } from "lucide-react";
import type {
  ProjectRecord,
  RunDetail,
  RunSummary,
  RunnerRecord,
} from "@/types/patrol";
import { serverFetchJson } from "@/lib/server-api";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { ProjectDetailClient } from "./ProjectDetailClient";

export const dynamic = "force-dynamic";

interface ProjectResponse {
  project?: ProjectRecord | null;
}

type RunSummaryWithProject = RunSummary & { project_id?: number | null };

interface RunsResponse {
  runs?: RunSummaryWithProject[];
}

interface RunResponse {
  run?: RunDetail | null;
}

interface RunnersResponse {
  runners?: RunnerRecord[];
}

export default async function ProjectDetailPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;

  const [projectRaw, runsRaw, runnersRaw] = await Promise.all([
    serverFetchJson<ProjectResponse>(`/api/projects/${encodeURIComponent(id)}`),
    serverFetchJson<RunsResponse>(
      `/api/runs?project_id=${encodeURIComponent(id)}&limit=20`,
    ),
    serverFetchJson<RunnersResponse>("/api/runners"),
  ]);

  const project = projectRaw?.project ?? null;

  if (!project) {
    return (
      <div className="mx-auto max-w-3xl px-5 py-10">
        <Card>
          <CardHeader>
            <CardTitle>项目不存在 / Project not found</CardTitle>
            <CardDescription>
              未找到该项目，可能已被删除或项目编号无效。
              <br />
              The requested project could not be found. It may have been deleted.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <Button asChild variant="outline" size="sm">
              <Link href="/projects">
                <ArrowLeft />
                返回项目列表 / Back to Projects
              </Link>
            </Button>
          </CardContent>
        </Card>
      </div>
    );
  }

  const rawRuns = Array.isArray(runsRaw?.runs) ? runsRaw.runs : [];
  // `/api/runs` may return runs across all projects; keep only this project's runs.
  const runs: RunSummary[] = rawRuns.filter(
    (r) => r.project_id == null || r.project_id === project.id,
  );

  const latestRun = runs.length > 0 ? runs[0] : null;
  let runDetail: RunDetail | null = null;
  if (latestRun) {
    const detailRaw = await serverFetchJson<RunResponse>(`/api/runs/${latestRun.id}`);
    runDetail = detailRaw?.run ?? null;
  }

  const runners = Array.isArray(runnersRaw?.runners) ? runnersRaw.runners : [];

  return (
    <ProjectDetailClient
      initialProject={project}
      initialRuns={runs}
      initialRunDetail={runDetail}
      initialRunners={runners}
    />
  );
}
