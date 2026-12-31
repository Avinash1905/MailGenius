import React, { useState } from "react";
import type { DraftRequest, DraftResponse } from "../types";

export interface DraftComposerProps {
  threadId: string;
  recipient: string;
  subject: string;
  onGenerate: (request: DraftRequest) => Promise<DraftResponse>;
}

export const DraftComposer: React.FC<DraftComposerProps> = ({
  threadId,
  recipient,
  subject,
  onGenerate,
}) => {
  const [tone, setTone] = useState<DraftRequest["tone"]>("professional");
  const [context, setContext] = useState("");
  const [draft, setDraft] = useState<DraftResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleSubmit(event: React.FormEvent) {
    event.preventDefault();
    setLoading(true);
    setError(null);
    try {
      const result = await onGenerate({
        thread_id: threadId,
        recipient,
        subject,
        context,
        tone,
      });
      setDraft(result);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to generate draft");
    } finally {
      setLoading(false);
    }
  }

  return (
    <section aria-label="AI Draft Composer" className="draft-composer">
      <h3>AI Draft Composer</h3>
      <form onSubmit={handleSubmit}>
        <label>
          Tone
          <select
            value={tone}
            onChange={(e) => setTone(e.target.value as DraftRequest["tone"])}
          >
            <option value="professional">Professional</option>
            <option value="friendly">Friendly</option>
            <option value="concise">Concise</option>
            <option value="formal">Formal</option>
          </select>
        </label>

        <label>
          Reply guidance
          <textarea
            rows={3}
            value={context}
            placeholder="Key points to include in the draft..."
            onChange={(e) => setContext(e.target.value)}
          />
        </label>

        <button type="submit" disabled={loading}>
          {loading ? "Generating..." : "Generate Draft"}
        </button>
      </form>

      {error && (
        <p role="alert" className="error-text">
          {error}
        </p>
      )}

      {draft && (
        <div className="draft-preview" data-testid="draft-preview">
          <h4>{draft.subject}</h4>
          <pre>{draft.body}</pre>
          {draft.dlp_warnings.length > 0 && (
            <div role="alert" className="dlp-warning">
              DLP warnings: {draft.dlp_warnings.join(", ")}
            </div>
          )}
        </div>
      )}
    </section>
  );
};
