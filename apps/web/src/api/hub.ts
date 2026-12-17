const BASE = "/api/hub";

export type HubItem = {
  id: number;
  service: string;
  kind: string;
  author: string | null;
  title: string | null;
  body: string | null;
  url: string | null;
  occurred_at: string;
};

export type ServiceStatus = {
  service: string;
  enabled: boolean;
  ok: boolean | null;
  error: string | null;
  item_count: number;
  last_synced_at: string | null;
};

export type Digest = {
  id: number;
  created_at: string;
  period_start: string;
  period_end: string;
  content: string;
};

export type ChatMessage = {
  id: number;
  role: string;
  content: string;
  created_at: string;
};

export type ChatAction = {
  kind: "gmail.send" | "slack.send" | "discord.send" | "instagram.comment";
  summary: string;
  payload: Record<string, unknown>;
};

export type ChatReply = {
  answer: string;
  actions: ChatAction[];
};

export type ActionDraft = {
  id: number;
  service: string;
  kind: string;
  payload: Record<string, unknown>;
  status: string;
  result: string | null;
  created_at: string;
};

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${BASE}${path}`, {
    headers: { "Content-Type": "application/json" },
    ...init,
  });
  if (!response.ok) {
    throw new Error(`API ${path} failed: ${response.status}`);
  }
  return (await response.json()) as T;
}

export const hubApi = {
  items: (service: string | null, limit: number) =>
    request<HubItem[]>("/items" + qs({ service, limit })),
  services: () => request<ServiceStatus[]>("/services"),
  latestDigest: () => request<Digest | null>("/digest/latest"),
  generateDigest: () => request<Digest>("/digest/generate", { method: "POST" }),
  startSync: () => request<{ started: boolean }>("/sync", { method: "POST" }),
  chatHistory: () => request<ChatMessage[]>("/chat"),
  chat: (message: string) =>
    request<ChatReply>("/chat", { method: "POST", body: JSON.stringify({ message }) }),
  actions: (status: string | null) => request<ActionDraft[]>("/actions" + qs({ status })),
  approve: (id: number) => request<ActionDraft>(`/actions/${id}/approve`, { method: "POST" }),
  reject: (id: number) => request<ActionDraft>(`/actions/${id}/reject`, { method: "POST" }),
};

function qs(params: Record<string, string | number | null | undefined>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== null && value !== undefined && value !== "") {
      search.set(key, String(value));
    }
  }
  const query = search.toString();
  return query ? `?${query}` : "";
}
