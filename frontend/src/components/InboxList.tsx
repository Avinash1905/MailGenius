import React from "react";
import type { EmailMessage } from "../types";

export interface InboxListProps {
  messages: EmailMessage[];
  selectedThreadId?: string | null;
  onSelectThread: (threadId: string) => void;
}

const PRIORITY_BADGE: Record<EmailMessage["priority"], string> = {
  urgent: "URGENT",
  high: "HIGH",
  normal: "NORMAL",
  low: "LOW",
};

export const InboxList: React.FC<InboxListProps> = ({
  messages,
  selectedThreadId,
  onSelectThread,
}) => {
  if (messages.length === 0) {
    return (
      <section aria-label="Inbox" className="inbox-empty">
        <p>No messages match the current view.</p>
      </section>
    );
  }

  return (
    <section aria-label="Inbox" className="inbox-list">
      <ul>
        {messages.map((msg) => {
          const isSelected = msg.thread_id === selectedThreadId;
          const suspicious = msg.phishing_score >= 0.6;
          return (
            <li key={msg.message_id} data-selected={isSelected}>
              <button
                type="button"
                onClick={() => onSelectThread(msg.thread_id)}
                aria-pressed={isSelected}
              >
                <div className="inbox-row-header">
                  <strong>{msg.subject}</strong>
                  <span className={`badge priority-${msg.priority}`}>
                    {PRIORITY_BADGE[msg.priority]}
                  </span>
                </div>
                <div className="inbox-row-meta">
                  <span>{msg.sender}</span>
                  {msg.unread && <span className="badge unread">Unread</span>}
                  {suspicious && <span className="badge warning">Phishing Risk</span>}
                </div>
                <p className="inbox-snippet">{msg.body.slice(0, 96)}</p>
                {msg.labels.length > 0 && (
                  <div className="label-row">
                    {msg.labels.map((label) => (
                      <span key={label} className="label-chip">
                        {label}
                      </span>
                    ))}
                  </div>
                )}
              </button>
            </li>
          );
        })}
      </ul>
    </section>
  );
};
