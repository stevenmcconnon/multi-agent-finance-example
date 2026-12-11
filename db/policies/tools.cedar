// search_documents is retrieval behind the tool door: any role in its own org (same as org_read).
@id("search_tool_any_role")
permit (
  principal is FinanceAgents::User,
  action == FinanceAgents::Action::"tool:search_documents",
  resource is FinanceAgents::Org
) when {
  resource.org == principal.org &&
  principal.roles.containsAny(["viewer", "analyst", "admin"])
};

// Read tools (facts_sql, calculator and the close's read-risk tools: bank_reconciliation, subledger_tieout,
// flux_analysis, score_anomalies, propose_journal_entry) need analyst or admin, in the caller's own org.
@id("read_tools_analyst_or_admin")
permit (
  principal is FinanceAgents::User,
  action in FinanceAgents::Action::"ReadTools",
  resource is FinanceAgents::Org
) when {
  resource.org == principal.org &&
  principal.roles.containsAny(["analyst", "admin"])
};

// Write / money tools need admin. Money also needs a person's approval (human in the loop) and the
// domain's own deterministic validation (the ledger's double-entry and separation-of-duties checks),
// on top of this decision, never instead of it.
@id("write_tools_admin")
permit (
  principal is FinanceAgents::User,
  action in FinanceAgents::Action::"WriteTools",
  resource is FinanceAgents::Org
) when {
  resource.org == principal.org &&
  principal.roles.contains("admin")
};

// Deciding a close package (approve or reject its entries) is its own action, admin only, asked by
// close/service.py `decide` before the approval is resumed. A rejection is a decision too: it ends the run.
// The graph also refuses the package's preparer; Cedar's request has no context to hold that rule.
@id("close_decide_admin")
permit (
  principal is FinanceAgents::User,
  action == FinanceAgents::Action::"tool:close_decide",
  resource is FinanceAgents::Org
) when {
  resource.org == principal.org &&
  principal.roles.contains("admin")
};

// Belt and braces: an explicit forbid for anyone outside the resource's org.
@id("cross_org_forbid")
forbid (principal is FinanceAgents::User, action, resource)
when { resource has org && resource.org != principal.org };
