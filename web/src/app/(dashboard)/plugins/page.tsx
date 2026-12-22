import { PluginsView } from "@/app/components/PluginsView";
import { serverFetchJson } from "@/lib/server-api";
import type { PluginRecord, RuntimeEnvStatus } from "@/types/patrol";

export const dynamic = "force-dynamic";

interface PluginsResponse {
  plugins?: PluginRecord[];
  runtime_env?: RuntimeEnvStatus | null;
}

type PluginEnvResponse =
  | (Partial<RuntimeEnvStatus> & { runtime_env?: RuntimeEnvStatus | null })
  | null;

function normalizeRuntimeEnv(
  envRaw: PluginEnvResponse,
  fallback: RuntimeEnvStatus | null | undefined,
): RuntimeEnvStatus | null {
  if (envRaw?.runtime_env) return envRaw.runtime_env;
  if (
    envRaw &&
    typeof envRaw.python_available === "boolean" &&
    typeof envRaw.typescript_available === "boolean"
  ) {
    return {
      python_available: envRaw.python_available,
      python_version: envRaw.python_version ?? "",
      typescript_available: envRaw.typescript_available,
      typescript_version: envRaw.typescript_version ?? "",
    };
  }
  return fallback ?? null;
}

export default async function PluginsPage() {
  const [pluginsRaw, envRaw] = await Promise.all([
    serverFetchJson<PluginsResponse | PluginRecord[]>("/api/plugins"),
    serverFetchJson<NonNullable<PluginEnvResponse>>("/api/plugins/env"),
  ]);

  const plugins = Array.isArray(pluginsRaw)
    ? pluginsRaw
    : Array.isArray(pluginsRaw?.plugins)
      ? pluginsRaw.plugins
      : [];
  const envFallback = Array.isArray(pluginsRaw) ? null : (pluginsRaw?.runtime_env ?? null);
  const runtimeEnv = normalizeRuntimeEnv(envRaw, envFallback);

  return <PluginsView initialPlugins={plugins} initialEnvVars={runtimeEnv} />;
}
