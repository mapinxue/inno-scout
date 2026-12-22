import type { EngineInfo, ProjectRecord, SandboxQueueStatus } from "@/types/patrol";
import { serverFetchJson } from "@/lib/server-api";
import { ProjectsClient } from "./ProjectsClient";

export const dynamic = "force-dynamic";

interface ProjectsResponse {
  projects?: ProjectRecord[];
}

interface EnginesResponse {
  engines?: EngineInfo[];
}

const EMPTY_QUEUE: SandboxQueueStatus = {
  max_concurrency: 0,
  running: [],
  queued: [],
  backend: "unknown",
  docker_ready: false,
};

export default async function ProjectsPage() {
  const [projectsRaw, enginesRaw, queueRaw] = await Promise.all([
    serverFetchJson<ProjectsResponse | ProjectRecord[]>("/api/projects"),
    serverFetchJson<EnginesResponse>("/api/engines"),
    serverFetchJson<SandboxQueueStatus>("/api/sandbox/queue"),
  ]);

  const projects: ProjectRecord[] = Array.isArray(projectsRaw)
    ? (projectsRaw as ProjectRecord[])
    : Array.isArray((projectsRaw as ProjectsResponse | null)?.projects)
      ? ((projectsRaw as ProjectsResponse).projects as ProjectRecord[])
      : [];

  const engines: EngineInfo[] = Array.isArray(
    (enginesRaw as EnginesResponse | null)?.engines,
  )
    ? ((enginesRaw as EnginesResponse).engines as EngineInfo[])
    : [];

  const queue: SandboxQueueStatus =
    queueRaw && typeof queueRaw === "object"
      ? {
          max_concurrency: Number(queueRaw.max_concurrency) || 0,
          running: Array.isArray(queueRaw.running) ? queueRaw.running : [],
          queued: Array.isArray(queueRaw.queued) ? queueRaw.queued : [],
          backend: queueRaw.backend || EMPTY_QUEUE.backend,
          docker_ready: Boolean(queueRaw.docker_ready),
          idle_slots: queueRaw.idle_slots,
        }
      : EMPTY_QUEUE;

  return (
    <ProjectsClient
      initialProjects={projects}
      initialEngines={engines}
      initialQueue={queue}
    />
  );
}
