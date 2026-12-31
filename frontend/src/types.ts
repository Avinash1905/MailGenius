export type Priority = "low" | "normal" | "high" | "urgent";

export interface EmailMessage {
  message_id: string;
  thread_id: string;
  sender: string;
  recipients: string[];
  subject: string;
  body: string;
  received_at: string;
  labels: string[];
  priority: Priority;
  intent: string;
  phishing_score: number;
  unread: boolean;
}

export interface ThreadSummary {
  thread_id: string;
  subject: string;
  participants: string[];
  message_count: number;
  latest_message_at: string;
  snippet: string;
  priority: Priority;
  unread_count: number;
  messages: EmailMessage[];
}

export interface DraftRequest {
  thread_id: string;
  recipient: string;
  subject: string;
  context: string;
  tone: "professional" | "friendly" | "concise" | "formal";
  max_words?: number;
}

export interface DraftResponse {
  draft_id: string;
  thread_id: string;
  subject: string;
  body: string;
  tone: string;
  dlp_warnings: string[];
  created_at: string;
}

export interface SearchHit {
  message_id: string;
  thread_id: string;
  subject: string;
  sender: string;
  snippet: string;
  score: number;
  matched_terms: string[];
}

export interface SearchResponse {
  query: string;
  mode: string;
  total: number;
  hits: SearchHit[];
}

export interface TriageRule {
  rule_id: string;
  name: string;
  condition_field: string;
  operator: string;
  value: string;
  action_label: string;
  priority_override?: Priority | null;
  enabled: boolean;
}

export interface FollowUpItem {
  followup_id: string;
  thread_id: string;
  subject: string;
  due_at: string;
  owner: string;
  status: "pending" | "snoozed" | "done";
}

export interface SLAStatus {
  thread_id: string;
  target_minutes: number;
  elapsed_minutes: number;
  status: string;
  breached: boolean;
}

export interface ListResponse<T> {
  count: number;
  items: T[];
}
