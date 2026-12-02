/* Who put an entry in the bank, when that is worth a chip (pure, no DOM;
   tested under Node by tests/test_kb_explorer_provenance_model.js).

   The Platform Standards bank marks an entry a platform session approved
   itself with metadata `authority = "agent_delegated"` (kanban fedf0ca5).
   Until the owner has looked at it (`owner_seen_on`) the Explorer says so on
   the entry; once he reverts it the entry is `status = retired`. Entries a
   person approved, and every other bank's entries, get no chip. */

export const AGENT_DELEGATED = 'agent_delegated';

/** Chips for an entry's metadata: [{ cls, text, title }], possibly empty. */
export function provenanceChips(meta) {
  const m = meta && typeof meta === 'object' ? meta : {};
  if (m.authority !== AGENT_DELEGATED) return [];
  const basis = m.delegated_basis ? ` Basis the agent gave: ${m.delegated_basis}` : '';
  if (m.reverted_on) {
    return [{ cls: 'danger', text: 'agent approval reverted by owner', title: `Reverted on ${m.reverted_on}; the entry is retired.` }];
  }
  if (!m.owner_seen_on) {
    return [{ cls: 'warn', text: 'agent-approved, not yet seen by owner', title: `A platform session approved this entry itself under the owner's delegation.${basis}` }];
  }
  return [{ cls: 'muted', text: 'agent-approved, seen by owner', title: `Seen by the owner on ${m.owner_seen_on}.${basis}` }];
}
