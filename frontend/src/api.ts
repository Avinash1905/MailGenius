import type {
  DraftRequest,
  DraftResponse,
  EmailMessage,
  FollowUpItem,
  ListResponse,
  SLAStatus,
  SearchResponse,
  ThreadSummary,
  TriageRule,
} from "./types";

export class ApiError extends Error {
  constructor(
    message: string,
    public readonly status: number,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

export interface ClientOptions {
  baseUrl?: string;
  token?: string;
  fetchImpl?: typeof fetch;
}

export function createApiClient(options: ClientOptions = {}) {
  const baseUrl = (options.baseUrl ?? "/api/v1").replace(/\/+$/, "");
  const doFetch = options.fetchImpl ?? globalThis.fetch;

  async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
    const headers: Record<string, string> = {
      Accept: "application/json",
      "Content-Type": "application/json",
      ...(init.headers as Record<string, string> | undefined),
    };
    if (options.token) {
      headers.Authorization = `Bearer ${options.token}`;
    }

    const response = await doFetch(`${baseUrl}${path}`, {
      ...init,
      headers,
    });

    if (!response.ok) {
      const detail = await response.text().catch(() => response.statusText);
      throw new ApiError(detail || `HTTP ${response.status}`, response.status);
    }
    return (await response.json()) as T;
  }

  return {
    listInbox(params?: { label?: string; priority?: string; unread_only?: boolean; limit?: number }) {
      const query = new URLSearchParams();
      if (params?.label) query.set("label", params.label);
      if (params?.priority) query.set("priority", params.priority);
      if (params?.unread_only) query.set("unread_only", "true");
      if (params?.limit) query.set("limit", String(params.limit));
      const suffix = query.toString() ? `?${query.toString()}` : "";
      return request<ListResponse<EmailMessage>>(`/inbox${suffix}`);
    },

    getThread(threadId: string) {
      return request<ThreadSummary>(`/threads/${encodeURIComponent(threadId)}`);
    },

    generateDraft(payload: DraftRequest) {
      return request<DraftResponse>("/drafts", {
        method: "POST",
        body: JSON.stringify(payload),
      });
    },

    search(query: string, mode = "hybrid", limit = 10) {
      return request<SearchResponse>("/search", {
        method: "POST",
        body: JSON.stringify({ query, mode, limit }),
      });
    },

    listRules() {
      return request<ListResponse<TriageRule>>("/rules");
    },

    createRule(rule: TriageRule) {
      return request<TriageRule>("/rules", {
        method: "POST",
        body: JSON.stringify(rule),
      });
    },

    deleteRule(ruleId: string) {
      return request<{ deleted: boolean; rule_id: string }>(
        `/rules/${encodeURIComponent(ruleId)}`,
        { method: "DELETE" },
      );
    },

    listFollowUps() {
      return request<ListResponse<FollowUpItem>>("/followups");
    },

    listSLA() {
      return request<ListResponse<SLAStatus>>("/sla");
    },
  };
}

export const defaultApi = createApiClient();
