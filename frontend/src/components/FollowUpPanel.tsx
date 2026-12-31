import React from "react";
import type { FollowUpItem } from "../types";

export interface FollowUpPanelProps {
  items: FollowUpItem[];
  onComplete?: (followupId: string) => void;
}

export const FollowUpPanel: React.FC<FollowUpPanelProps> = ({ items, onComplete }) => {
  return (
    <section aria-label="Follow-Up Tracker" className="followup-panel">
      <h3>Follow-Ups</h3>
      {items.length === 0 ? (
        <p>All follow-ups are complete.</p>
      ) : (
        <ul>
          {items.map((item) => (
            <li key={item.followup_id}>
              <div>
                <strong>{item.subject}</strong>
                <span>
                  {" "}
                  &middot; Due <time dateTime={item.due_at}>{item.due_at}</time> ({item.status})
                </span>
              </div>
              {onComplete && item.status !== "done" && (
                <button type="button" onClick={() => onComplete(item.followup_id)}>
                  Mark Done
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
};
