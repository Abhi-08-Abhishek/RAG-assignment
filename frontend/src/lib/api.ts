type Chat = {
  id: string;
  title: string;
  count: number;
};

export type Workspace = {
  username: string;
  window: number;
  chats: Chat[];
};

export type IndexState = {
  active_version: string | null;
  job: {
    id: string;
    stage: string;
    operation: string;
    status: "running" | "queued" | "failed";
    attempt: number;
    completed: number;
    total: number;
    page: number | null;
    error: string | null;
  } | null;
  index_state: "local" | "indexing" | "ready" | "failed";
  chunk_count: number;
  image_count: number;
  configured: boolean;
};

export type Citation = { id: number; page: number; quote: string };

type Turn = {
  route: "excerpt" | "text" | "vision" | "insufficient";
  citations: Citation[];
  fallback: boolean;
  text_unavailable: boolean;
  unverified: boolean;
  number: number;
  question: string;
  answer: string;
  page: number | null;
};

export type Conversation = Chat & IndexState & {
  summary: string;
  page_count: number;
  visual_pages: number[];
  has_passages: boolean;
  vision_enabled: boolean;
  text_enabled: boolean;
  turns: Turn[];
};

export type Memories = {
  semantic: boolean;
  pending_deletes: number;
  items: { id: string; text: string; indexed: boolean }[];
};

export type Answer = {
  search: "hybrid" | "local" | "fallback";
  recall_status: "unconfigured" | "empty" | "unavailable" | "searched";
  matches: string[];
};

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

export async function api<T>(path: string, method = "GET", data?: FormData | object): Promise<T> {
  const multipart = data instanceof FormData;
  const headers = new Headers({ "x-polaris": "1" });
  if (multipart && path === "/conversations") headers.set("Idempotency-Key", crypto.randomUUID());
  if (data && !multipart) headers.set("Content-Type", "application/json");

  const response = await fetch("/api/v1" + path, {
    method,
    headers,
    cache: "no-store",
    credentials: "same-origin",
    body: multipart ? data : JSON.stringify(data),
  });

  const result = await response.json().catch(() => null);
  if (!response.ok) {
    throw new ApiError(response.status, result?.detail || "Couldn’t reach Polaris. Please try again.");
  }
  return result;
}
