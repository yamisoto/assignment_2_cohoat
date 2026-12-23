export type Me = { username: string; display_name: string; role: string; collections: string[]; matters: string[] };
export type Source = { citation_id: string; source_document: string; section_title: string; collection: string };
export type ChatAnswer = { answer: string; sources: Source[]; retrieval_type: "hybrid_rag" | "sql_rag"; role: string; access_status: "ok" | "role_restricted" | "no_accessible_results" };

export function isMe(value: unknown): value is Me {
  if (!value || typeof value !== "object") return false;
  const x = value as Record<string, unknown>;
  return typeof x.username === "string" && typeof x.display_name === "string" && typeof x.role === "string" && Array.isArray(x.collections) && x.collections.every((v) => typeof v === "string") && Array.isArray(x.matters) && x.matters.every((v) => typeof v === "string");
}

export function isChatAnswer(value: unknown): value is ChatAnswer {
  if (!value || typeof value !== "object") return false;
  const x = value as Record<string, unknown>;
  const seen = new Set<string>();
  return Object.keys(x).sort().join(",") === "access_status,answer,retrieval_type,role,sources" && typeof x.answer === "string" && x.answer.length <= 100_000 && ["hybrid_rag", "sql_rag"].includes(String(x.retrieval_type)) && ["ok", "role_restricted", "no_accessible_results"].includes(String(x.access_status)) && typeof x.role === "string" && Array.isArray(x.sources) && x.sources.length <= 100 && x.sources.every((source) => {
    if (!source || typeof source !== "object") return false;
    const s = source as Record<string, unknown>;
    if (Object.keys(s).sort().join(",") !== "citation_id,collection,section_title,source_document" || typeof s.citation_id !== "string" || !/^E[1-9][0-9]*$/.test(s.citation_id) || seen.has(s.citation_id)) return false;
    seen.add(s.citation_id);
    return typeof s.source_document === "string" && typeof s.section_title === "string" && typeof s.collection === "string";
  });
}
