import React from "react";
import type { ThreadSummary } from "../types";

export interface ThreadViewProps {
  thread: ThreadSummary | null;
  onStartDraft?: (thread: ThreadSummary) => void;
}

export const ThreadView: React.FC<ThreadViewProps> = ({ thread, onStartDraft }) => {
  if (!thread) {
    return (
      <section aria-label="Thread reader" className="thread-empty">
        <p>Select a message to inspect the thread.</p>
      </section>
    );
  }

  return (
    <article aria-label="Thread reader" className="thread-view">
      <header className="thread-header">
        <div>
          <h2>{thread.subject}</h2>
          <p className="thread-meta">
            {thread.message_count} message{thread.message_count === 1 ? "" : "s"} &middot;{" "}
            Participants: {thread.participants.join(", ")}
          </p>
        </div>
        {onStartDraft && (
          <button type="button" onClick={() => onStartDraft(thread)}>
            Draft Reply
          </button>
        )}
      </header>

      <div className="thread-messages">
        {thread.messages.map((msg) => (
          <div key={msg.message_id} className="thread-message">
            <div className="message-header">
              <strong>{msg.sender}</strong>
              <time dateTime={msg.received_at}>{msg.received_at}</time>
            </div>
            <p className="message-body">{msg.body}</p>
            {msg.phishing_score >= 0.6 && (
              <div role="alert" className="phishing-alert">
                Warning: elevated phishing risk ({Math.round(msg.phishing_score * 100)}%).
              </div>
            )}
          </div>
        ))}
      </div>
    </article>
  );
};
