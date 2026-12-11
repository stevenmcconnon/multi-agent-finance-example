// What a close decision is, as pure functions: marks, notes, completeness, counts, separation of duties, the payload to submit.
// It holds no wording and no layout: those live in close.ts.

export type Marks = Record<string, "approve" | "reject">;
export type Notes = Record<string, string>;

/** Small, honest friction against rubber-stamping: "approve all remaining" waits until every entry was opened. */
export const allOpened = (ids: string[], opened: ReadonlySet<string>) => ids.every((id) => opened.has(id));

/** A rejection counts only with a note. */
export const isDecided = (id: string, marks: Marks, notes: Notes) =>
  marks[id] === "approve" || (marks[id] === "reject" && !!notes[id]?.trim());

export const readyToSubmit = (ids: string[], marks: Marks, notes: Notes) => ids.length > 0 && ids.every((id) => isDecided(id, marks, notes));

/** A clean month reaches the approver with no entries: confirming that is the whole decision, and it can be submitted at once. */
export const canSubmit = (ids: string[], marks: Marks, notes: Notes) => ids.length === 0 || readyToSubmit(ids, marks, notes);

export const approveRemaining = (ids: string[], marks: Marks, notes: Notes): Marks => {
  const next = { ...marks };
  for (const id of ids) if (!isDecided(id, marks, notes)) next[id] = "approve";
  return next;
};

export function buildDecision(ids: string[], marks: Marks, notes: Notes) {
  const approved = ids.filter((id) => marks[id] === "approve");
  const rejected = Object.fromEntries(ids.filter((id) => marks[id] === "reject").map((id) => [id, notes[id].trim()]));
  return { approved, rejected };
}

/** Shown before the click; the server refuses it too: close/service.py before the graph resumes, then the ledger. */
export const separationBlock = (userId: string | undefined, preparedBy: string) =>
  !userId
    ? "We could not confirm who is signed in, so approval is locked. Reload the page."
    : userId === preparedBy
      ? `${userId} prepared these entries, so someone else must approve them (separation of duties).`
      : null;

export type Counts = { total: number; decided: number; approved: number; rejected: number };
export function decisionCounts(ids: string[], marks: Marks, notes: Notes): Counts {
  const approved = ids.filter((id) => marks[id] === "approve").length;
  const rejected = ids.filter((id) => marks[id] === "reject" && isDecided(id, marks, notes)).length;
  return { total: ids.length, decided: approved + rejected, approved, rejected };
}

/** The first undecided entry after `from`, wrapping round; never `from` itself. */
export function nextUndecided(ids: string[], from: number, marks: Marks, notes: Notes): string | null {
  for (let k = 1; k < ids.length; k++) {
    const id = ids[(from + k) % ids.length];
    if (!isDecided(id, marks, notes)) return id;
  }
  return null;
}
