// The example questions, pinned in docs/CONTRACTS.md ("Example questions"); DEMO.md and the tests use the same strings.
// `tag` is the card's one-word kind; `path` says what the question shows.
export const EXAMPLES = [
  { q: "What risks does Apple describe about its supply chain?", tag: "Risk", path: "Annual report lookup: alice gets a cited answer, bob gets none" },
  { q: "What was Apple's revenue in fiscal 2026?", tag: "Figure", path: "A number from the filing's structured data, cited to its source row" },
  { q: "How did Apple's net income change from fiscal 2024 to fiscal 2026?", tag: "Change", path: "Two figures plus the calculator tool" },
  { q: "Which Microsoft director is not standing for re-election?", tag: "Board", path: "Current report lookup: alice and bob can both read it" },
  { q: "Create a ticket to review Apple's 10-K risk section", tag: "Action", path: "A write action that waits for human approval (carol); other roles are refused" },
] as const;
