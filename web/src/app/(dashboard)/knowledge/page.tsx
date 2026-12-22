import { KnowledgeView } from "@/app/components/KnowledgeView";
import { serverFetchJson } from "@/lib/server-api";
import type { KnowledgeTreeResponse } from "@/types/knowledge";

export const dynamic = "force-dynamic";

export default async function KnowledgePage() {
  const treeData = await serverFetchJson<KnowledgeTreeResponse>("/api/knowledge/tree");

  return <KnowledgeView initialTree={treeData} />;
}
