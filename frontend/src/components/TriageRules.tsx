import React, { useState } from "react";
import type { TriageRule } from "../types";

export interface TriageRulesProps {
  rules: TriageRule[];
  onAddRule?: (rule: TriageRule) => void;
  onDeleteRule?: (ruleId: string) => void;
}

export const TriageRules: React.FC<TriageRulesProps> = ({
  rules,
  onAddRule,
  onDeleteRule,
}) => {
  const [name, setName] = useState("");
  const [value, setValue] = useState("");
  const [actionLabel, setActionLabel] = useState("triaged");

  function handleAdd(event: React.FormEvent) {
    event.preventDefault();
    if (!name.trim() || !value.trim() || !onAddRule) return;
    onAddRule({
      rule_id: `rule-${Date.now()}`,
      name: name.trim(),
      condition_field: "subject",
      operator: "contains",
      value: value.trim(),
      action_label: actionLabel.trim() || "triaged",
      priority_override: null,
      enabled: true,
    });
    setName("");
    setValue("");
  }

  return (
    <section aria-label="Triage Rules" className="triage-rules">
      <h3>Triage Rules</h3>
      <ul>
        {rules.map((rule) => (
          <li key={rule.rule_id}>
            <span>
              <strong>{rule.name}</strong> — if {rule.condition_field} {rule.operator}{" "}
              <code>{rule.value}</code> then label <code>{rule.action_label}</code>
            </span>
            {onDeleteRule && (
              <button
                type="button"
                aria-label={`Delete ${rule.name}`}
                onClick={() => onDeleteRule(rule.rule_id)}
              >
                Delete
              </button>
            )}
          </li>
        ))}
      </ul>

      {onAddRule && (
        <form onSubmit={handleAdd} className="add-rule-form">
          <input
            aria-label="Rule name"
            placeholder="Rule name"
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
          <input
            aria-label="Match keyword"
            placeholder="Keyword"
            value={value}
            onChange={(e) => setValue(e.target.value)}
          />
          <input
            aria-label="Action label"
            placeholder="Label"
            value={actionLabel}
            onChange={(e) => setActionLabel(e.target.value)}
          />
          <button type="submit">Add Rule</button>
        </form>
      )}
    </section>
  );
};
