import { ModelSettingsView } from "@/app/components/ModelSettingsView";
import { serverFetchJson } from "@/lib/server-api";
import type { ModelConfigPublic } from "@/types/patrol";

export const dynamic = "force-dynamic";

export default async function SettingsPage() {
  const config = await serverFetchJson<ModelConfigPublic>("/api/settings/model");

  return <ModelSettingsView initialConfig={config} />;
}
