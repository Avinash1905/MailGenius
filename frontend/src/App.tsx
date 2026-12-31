import React, { useMemo, useState } from "react";
import { DraftComposer } from "./components/DraftComposer";
import { FollowUpPanel } from "./components/FollowUpPanel";
import { InboxList } from "./components/InboxList";
import { SearchBar } from "./components/SearchBar";
import { ThreadView } from "./components/ThreadView";
import { TriageRules } from "./components/TriageRules";
import type {
  DraftRequest,
  DraftResponse,
  EmailMessage,
  FollowUpItem,
  ThreadSummary,
  TriageRule,
} from "./types";

const INITIAL_MESSAGES: EmailMessage[] = [
  {
    message_id: "msg-101",
    thread_id: "thr-1",
    sender: "billing@acme.example",
    recipients: ["ops@mailgenius.example"],
    subject: "Invoice #4821 due Friday",
    body: "Hi team, please review invoice #4821 due this Friday and confirm payment.",
    received_at: "2026-12-30T09:15:00+00:00",
    labels: ["finance", "action-required"],
    priority: "high",
    intent: "billing",
    phishing_score: 0.04,
    unread: true,
  },
  {
    message_id: "msg-102",
    thread_id: "thr-2",
    sender: "alerts@security-check.invalid",
    recipients: ["ops@mailgenius.example"],
    subject: "URGENT: Verify your password immediately",
    body: "Click here to reset your password now or your account will be suspended.",
    received_at: "2026-12-30T10:02:00+00:00",
    labels: ["quarantine"],
    priority: "urgent",
    intent: "security_alert",
    phishing_score: 0.91,
    unread: true,
  },
];

const INITIAL_RULES: TriageRule[] = [
  {
    rule_id: "rule-1",
    name: "Flag invoices high priority",
    condition_field: "subject",
    operator: "contains",
    value: "invoice",
    action_label: "finance",
    priority_override: "high",
    enabled: true,
  },
];

const INITIAL_FOLLOWUPS: FollowUpItem[] = [
  {
    followup_id: "fu-1",
    thread_id: "thr-1",
    subject: "Confirm payment for invoice #4821",
    due_at: "2027-01-02T17:00:00+00:00",
    owner: "finance-ops",
    status: "pending",
  },
];

export interface AppProps {
  initialMessages?: EmailMessage[];
  initialRules?: TriageRule[];
  initialFollowUps?: FollowUpItem[];
  onGenerateDraft?: (request: DraftRequest) => Promise<DraftResponse>;
}

export const App: React.FC<AppProps> = ({
  initialMessages = INITIAL_MESSAGES,
  initialRules = INITIAL_RULES,
  initialFollowUps = INITIAL_FOLLOWUPS,
  onGenerateDraft,
}) => {
  const [searchQuery, setSearchQuery] = useState("");
  const [selectedThreadId, setSelectedThreadId] = useState<string | null>(
    initialMessages[0]?.thread_id ?? null,
  );
  const [rules, setRules] = useState<TriageRule[]>(initialRules);
  const [followUps, setFollowUps] = useState<FollowUpItem[]>(initialFollowUps);

  const filteredMessages = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    if (!q) return initialMessages;
    return initialMessages.filter((msg) =>
      `${msg.subject} ${msg.sender} ${msg.body}`.toLowerCase().includes(q),
    );
  }, [initialMessages, searchQuery]);

  const activeThread: ThreadSummary | null = useMemo(() => {
    if (!selectedThreadId) return null;
    const msgs = initialMessages.filter((m) => m.thread_id === selectedThreadId);
    if (msgs.length === 0) return null;
    const participants = Array.from(
      new Set(msgs.flatMap((m) => [m.sender, ...m.recipients])),
    );
    return {
      thread_id: selectedThreadId,
      subject: msgs[0].subject,
      participants,
      message_count: msgs.length,
      latest_message_at: msgs[msgs.length - 1].received_at,
      snippet: msgs[msgs.length - 1].body.slice(0, 120),
      priority: msgs[0].priority,
      unread_count: msgs.filter((m) => m.unread).length,
      messages: msgs,
    };
  }, [initialMessages, selectedThreadId]);

  const defaultDraftGenerator = async (req: DraftRequest): Promise<DraftResponse> => ({
    draft_id: "drf-local",
    thread_id: req.thread_id,
    subject: req.subject.startsWith("Re:") ? req.subject : `Re: ${req.subject}`,
    body: `Hello,\n\n${req.context || "Thank you for your email."}\n\nBest,\nMailGenius`,
    tone: req.tone,
    dlp_warnings: [],
    created_at: new Date().toISOString(),
  });

  return (
    <div className="mailgenius-app">
      <header className="app-header">
        <h1>MailGenius</h1>
        <SearchBar onSearch={setSearchQuery} />
      </header>

      <main className="app-layout">
        <aside className="sidebar">
          <InboxList
            messages={filteredMessages}
            selectedThreadId={selectedThreadId}
            onSelectThread={setSelectedThreadId}
          />
          <FollowUpPanel
            items={followUps}
            onComplete={(id) =>
              setFollowUps((prev) =>
                prev.map((item) =>
                  item.followup_id === id ? { ...item, status: "done" } : item,
                ),
              )
            }
          />
        </aside>

        <section className="workspace">
          <ThreadView thread={activeThread} />
          {activeThread && (
            <DraftComposer
              threadId={activeThread.thread_id}
              recipient={activeThread.messages[0].sender}
              subject={activeThread.subject}
              onGenerate={onGenerateDraft ?? defaultDraftGenerator}
            />
          )}
          <TriageRules
            rules={rules}
            onAddRule={(rule) => setRules((prev) => [...prev, rule])}
            onDeleteRule={(id) =>
              setRules((prev) => prev.filter((rule) => rule.rule_id !== id))
            }
          />
        </section>
      </main>
    </div>
  );
};

export default App;
