package main

import (
	"encoding/json"
	"errors"
	"io"
	"log/slog"
	"net/http"
	"strings"
)

const maxBodyBytes = 1 << 20 // 1 MiB

var ruleStatus = map[string]int{
	"invalid_entry":             http.StatusUnprocessableEntity,
	"invalid_period":            http.StatusUnprocessableEntity,
	"invalid_closing_entry":     http.StatusUnprocessableEntity,
	"not_found":                 http.StatusNotFound,
	"separation_of_duties":      http.StatusForbidden,
	"period_closed":             http.StatusConflict,
	"id_conflict":               http.StatusConflict,
	"open_drafts":               http.StatusConflict,
	"year_end_closing_required": http.StatusConflict,
}

func writeJSON(w http.ResponseWriter, status int, body any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(body)
}

func writeError(w http.ResponseWriter, status int, code, detail string) {
	writeJSON(w, status, map[string]string{"error": code, "detail": detail})
}

func writeRuleError(w http.ResponseWriter, err error) {
	var rule *ruleError
	if !errors.As(err, &rule) {
		writeError(w, http.StatusInternalServerError, "internal", "unexpected error")
		return
	}
	writeError(w, ruleStatus[rule.Code], rule.Code, rule.Detail)
}

// draftRequest lists the only fields a client may set; org, status and the prepared/approved fields come from the token.
type draftRequest struct {
	ID     string `json:"id"`
	Entity string `json:"entity"`
	Period string `json:"period"`
	Memo   string `json:"memo"`
	Source string `json:"source"`
	Lines  []Line `json:"lines"`
}

// statusWriter remembers the status code for the request log.
type statusWriter struct {
	http.ResponseWriter
	status int
}

func (w *statusWriter) WriteHeader(status int) {
	w.status = status
	w.ResponseWriter.WriteHeader(status)
}

// traceID returns the trace id of a W3C `traceparent` header (version-traceid-spanid-flags, 55 characters, lowercase
// hex), or "" for anything else, including the all-zero ids the specification forbids.
// shortcut: logs the trace id only, add the OpenTelemetry SDK when the service needs its own spans.
func traceID(header string) string {
	if len(header) != 55 || header[2] != '-' || header[35] != '-' || header[52] != '-' {
		return ""
	}
	version, id, span, flags := header[:2], header[3:35], header[36:52], header[53:]
	for _, part := range []string{version, id, span, flags} {
		for _, c := range part {
			if !(c >= '0' && c <= '9' || c >= 'a' && c <= 'f') {
				return ""
			}
		}
	}
	if version == "ff" || id == strings.Repeat("0", 32) || span == strings.Repeat("0", 16) {
		return ""
	}
	return id
}

func newHandler(cfg config, store *Store, logger *slog.Logger) http.Handler {
	mux := http.NewServeMux()

	mux.HandleFunc("GET /healthz", func(w http.ResponseWriter, _ *http.Request) {
		writeJSON(w, http.StatusOK, map[string]bool{"ok": true})
	})

	// RFC 9728 protected resource metadata: tells a client which authorization server issues tokens for this ledger.
	mux.HandleFunc("GET /.well-known/oauth-protected-resource", func(w http.ResponseWriter, _ *http.Request) {
		writeJSON(w, http.StatusOK, map[string]any{
			"resource":                 cfg.resource,
			"authorization_servers":    []string{cfg.issuer},
			"scopes_supported":         []string{"ledger:read", "ledger:draft", "ledger:post"},
			"bearer_methods_supported": []string{"header"},
		})
	})

	mux.HandleFunc("POST /v1/entries", requireScope(cfg, "ledger:draft", func(w http.ResponseWriter, r *http.Request, id identity) {
		var in draftRequest
		dec := json.NewDecoder(http.MaxBytesReader(w, r.Body, maxBodyBytes))
		dec.DisallowUnknownFields()
		if err := dec.Decode(&in); err != nil {
			var tooLarge *http.MaxBytesError
			if errors.As(err, &tooLarge) {
				writeError(w, http.StatusRequestEntityTooLarge, "body_too_large", "request body exceeds 1 MiB")
				return
			}
			writeError(w, http.StatusUnprocessableEntity, "invalid_entry", err.Error())
			return
		}
		// A second value after the entry would be silently ignored, so the body must end here.
		if _, err := dec.Token(); err != io.EOF {
			writeError(w, http.StatusUnprocessableEntity, "invalid_entry", "unexpected data after the entry")
			return
		}
		entry, created, err := store.Draft(id.Org, id.Sub, id.Actor, Entry{
			ID: in.ID, Entity: in.Entity, Period: in.Period, Memo: in.Memo, Source: in.Source, Lines: in.Lines,
		})
		if err != nil {
			writeRuleError(w, err)
			return
		}
		status := http.StatusOK
		if created {
			status = http.StatusCreated
		}
		writeJSON(w, status, entry)
	}))

	mux.HandleFunc("POST /v1/entries/{id}/post", requireScope(cfg, "ledger:post", func(w http.ResponseWriter, r *http.Request, id identity) {
		entry, err := store.Post(id.Org, r.PathValue("id"), id.Sub, id.Actor)
		if err != nil {
			writeRuleError(w, err)
			return
		}
		writeJSON(w, http.StatusOK, entry)
	}))

	mux.HandleFunc("GET /v1/entries", requireScope(cfg, "ledger:read", func(w http.ResponseWriter, r *http.Request, id identity) {
		q := r.URL.Query()
		writeJSON(w, http.StatusOK, map[string][]Entry{"entries": store.List(id.Org, q.Get("entity"), q.Get("period"))})
	}))

	mux.HandleFunc("POST /v1/periods/{entity}/{period}/close", requireScope(cfg, "ledger:post", func(w http.ResponseWriter, r *http.Request, id identity) {
		entity, period := r.PathValue("entity"), r.PathValue("period")
		if err := store.Close(id.Org, entity, period); err != nil {
			writeRuleError(w, err)
			return
		}
		writeJSON(w, http.StatusOK, map[string]string{"entity": entity, "period": period, "status": "closed"})
	}))

	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		sw := &statusWriter{ResponseWriter: w, status: http.StatusOK}
		r, id := withIdentitySlot(r)
		mux.ServeHTTP(sw, r)
		// The path excludes the query string and no header is logged, so the token never reaches the log.
		fields := []any{"method", r.Method, "path", r.URL.Path, "status", sw.status,
			"org", id.Org, "sub", id.Sub, "actor", id.Actor}
		if tid := traceID(r.Header.Get("traceparent")); tid != "" {
			fields = append(fields, "trace_id", tid)
		}
		logger.Info("request", fields...)
	})
}
