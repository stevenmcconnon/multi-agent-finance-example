// The documents the signed-in person may read, as the server filters them per document; refetched on a person switch
// so the previous person's list never sits under the new name.
import { useNavigate } from "react-router-dom";
import { useEffect, useState } from "react";
import { ControlHint, TermHint, TERM } from "@/components/Hint";
import Icon from "@/components/Icon";
import { errorMessage, getMe, getToken, listDocuments } from "@/lib/api";
import { useEngineering } from "@/lib/engineering";
import { displayName, filingTitle, readableDate } from "@/lib/present";
import type { Document } from "@/lib/schemas";

const FORM_NAME: Record<string, string> = { "10-K": "Annual report", "8-K": "Current report", policy: "Policy" };

const filed = (d: Document) => (typeof d.metadata.filed_at === "string" && readableDate(d.metadata.filed_at)) || filingTitle(d.title).filed;

export default function DocumentsPage() {
  const navigate = useNavigate();
  const engineering = useEngineering();
  const [docs, setDocs] = useState<Document[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [user, setUser] = useState("");

  useEffect(() => {
    if (!getToken()) {
      navigate("/", { replace: true });
      return;
    }
    const load = () => {
      setDocs(null);
      setUser("");
      setError(null);
      Promise.all([getMe(), listDocuments()]).then(
        ([me, list]) => {
          setUser(me.user_id);
          setDocs(list);
        },
        (e) => setError(errorMessage(e)),
      );
    };
    load();
    window.addEventListener("hr-persona", load);
    return () => window.removeEventListener("hr-persona", load);
  }, [navigate]);

  return (
    <div className="mx-auto w-full max-w-5xl space-y-6 px-4 py-6 sm:px-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Documents</h1>
        <p className="mt-1 text-sm text-fg-muted">
          {user ? `What ${displayName(user)} may read. ` : ""}The server filters this list for each person: alice reads annual reports (10-K) and current reports (8-K), bob reads current reports (8-K) only, carol reads no filings.
        </p>
      </div>

      {error && <p role="alert" className="flex gap-2 rounded-card border border-bad/30 bg-bad-soft p-3 text-sm"><Icon name="alert" className="mt-0.5 h-4 w-4 text-bad" />{error}</p>}

      {(docs === null && !error) || (docs && docs.length > 0) ? (
        <div className="overflow-hidden rounded-card border border-rule bg-surface shadow-card">
          <table className="w-full table-fixed text-sm" aria-busy={docs === null}>
            <thead className="border-b border-rule bg-surface-muted text-left text-xs font-semibold text-fg-muted">
              <tr>
                <th className="px-4 py-2.5">Document</th>
                <th className="hidden w-40 px-4 py-2.5 sm:table-cell"><TermHint k="documents.form" className={TERM}>Type</TermHint></th>
                <th className="hidden w-32 px-4 py-2.5 md:table-cell">Filed</th>
                {engineering && <th className="hidden w-48 px-4 py-2.5 lg:table-cell"><TermHint k="documents.version" className={TERM}>Version</TermHint></th>}
                <th className="w-24 px-4 py-2.5 text-right"><TermHint k="documents.source" className={TERM}>Source</TermHint></th>
              </tr>
            </thead>
            <tbody className="divide-y divide-rule">
              {docs === null
                ? [0, 1, 2, 3].map((i) => (
                    <tr key={i}>
                      <td colSpan={5} className="px-4 py-3.5"><span className="block h-3 w-2/3 animate-pulse rounded bg-surface-muted" /></td>
                    </tr>
                  ))
                : docs.map((d) => {
                    const form = typeof d.metadata.form === "string" ? d.metadata.form : "";
                    const date = filed(d);
                    return (
                      <tr key={d.id} className="hover:bg-surface-muted/60">
                        <td className="px-4 py-3 align-top">
                          <span className="block font-medium [overflow-wrap:anywhere]">{filingTitle(d.title).name}</span>
                          <span className="block text-xs text-fg-muted sm:hidden">{[FORM_NAME[form] ?? form, date].filter(Boolean).join(" · ")}</span>
                        </td>
                        <td className="hidden px-4 py-3 align-top sm:table-cell">
                          {form && (
                            <TermHint k="documents.formChip"><span className="inline-flex items-center gap-1.5 text-fg-muted">
                              {form === "policy" ? <span className="text-xs">Internal policy</span> : (
                                <>
                                  <span className="rounded bg-surface-muted px-1.5 py-0.5 font-mono text-xs text-fg ring-1 ring-rule">{form}</span>
                                  <span className="text-xs">{FORM_NAME[form]}</span>
                                </>
                              )}
                            </span></TermHint>
                          )}
                        </td>
                        <td className="hidden px-4 py-3 align-top text-fg-muted tabular md:table-cell">{date || "—"}</td>
                        {engineering && <td className="hidden truncate px-4 py-3 align-top font-mono text-xs text-fg-muted lg:table-cell">{d.version ?? "—"}</td>}
                        <td className="px-4 py-3 text-right align-top">
                          {/^https?:/.test(d.uri) ? (
                            <ControlHint k="documents.open"><a href={d.uri} target="_blank" rel="noreferrer" aria-label={`Open ${d.title} in a new tab`} className="inline-flex items-center gap-1 font-medium text-accent hover:underline">
                              Open <Icon name="external" className="h-3.5 w-3.5" />
                            </a></ControlHint>
                          ) : (
                            <span className="text-xs text-fg-muted">Internal</span>
                          )}
                        </td>
                      </tr>
                    );
                  })}
            </tbody>
          </table>
        </div>
      ) : (
        docs && (
          <div className="rounded-card border border-dashed border-rule bg-surface px-6 py-12 text-center">
            <span className="mx-auto flex h-11 w-11 items-center justify-center rounded-card bg-surface-muted text-fg-muted"><Icon name="docs" className="h-6 w-6" /></span>
            <p className="mt-3 font-semibold">{displayName(user)} may read no documents</p>
            <p className="mt-1 text-sm text-fg-muted">This role belongs to no reader group. Someone with an analyst or viewer role can read filings.</p>
          </div>
        )
      )}
    </div>
  );
}
