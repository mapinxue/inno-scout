export type KnowledgeNodeKind = "folder" | "file";

export interface KnowledgeNode {
  name: string;
  path: string;
  kind: KnowledgeNodeKind;
  title: string;
  summary: string;
  tags: string[];
  source_filename: string;
  ai_extracted: boolean;
  size_bytes: number;
  updated_at: string;
  children: KnowledgeNode[];
}

export interface KnowledgeNote {
  path: string;
  folder: string;
  name: string;
  title: string;
  summary: string;
  tags: string[];
  source_filename: string;
  ai_extracted: boolean;
  content: string;
  body: string;
  updated_at: string;
  size_bytes: number;
}

export interface KnowledgeTreeResponse {
  tree: KnowledgeNode[];
  total_files: number;
  total_folders: number;
}

export interface KnowledgeMountSummary {
  mounts: string[];
  file_count: number;
  total_chars: number;
  files: string[];
  context_markdown: string;
}
