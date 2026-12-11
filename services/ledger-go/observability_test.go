// Request logging: the caller is named, the token never is, and the trace id comes from traceparent.

package main

import (
	"bytes"
	"encoding/json"
	"log/slog"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestRequestLogNamesTheCallerAndNeverTheToken(t *testing.T) {
	var logs bytes.Buffer
	h := newHandler(testCfg, NewStore(12), slog.New(slog.NewJSONHandler(&logs, nil)))
	token := mint(t, "acme", "alice", allScopes)
	call(h, "GET", "/v1/entries?period=2026-11", token, "")

	var line map[string]any
	if err := json.Unmarshal(logs.Bytes(), &line); err != nil {
		t.Fatalf("want one JSON log line, got %q", logs.String())
	}
	if line["method"] != "GET" || line["path"] != "/v1/entries" || line["status"] != float64(200) ||
		line["org"] != "acme" || line["sub"] != "alice" || line["actor"] != "agent:close" {
		t.Fatalf("log line: %v", line)
	}
	if strings.Contains(logs.String(), token) {
		t.Fatal("the token was logged")
	}
}

func TestTraceIDIsTakenOnlyFromAWellFormedTraceparent(t *testing.T) {
	const id = "4bf92f3577b34da6a3ce929d0e0e4736"
	good := "00-" + id + "-00f067aa0ba902b7-01"
	for header, want := range map[string]string{
		good:                             id,
		"":                               "",
		"00-" + id + "-00f067aa0ba902b7": "", // no flags
		"00-" + strings.ToUpper(id) + "-00f067aa0ba902b7-01":     "", // uppercase hex
		"00-" + id + "-00f067aa0ba902b7-0g":                      "", // not hex
		"00_" + id + "-00f067aa0ba902b7-01":                      "", // wrong separator
		"00-" + strings.Repeat("0", 32) + "-00f067aa0ba902b7-01": "", // all-zero trace id
		"00-" + id + "-" + strings.Repeat("0", 16) + "-01":       "", // all-zero span id
		"ff-" + id + "-00f067aa0ba902b7-01":                      "", // version ff is invalid
		good + "-extra":                                          "", // not 55 characters
	} {
		if got := traceID(header); got != want {
			t.Errorf("traceID(%q) = %q, want %q", header, got, want)
		}
	}
}

func TestRequestLogCarriesTheTraceID(t *testing.T) {
	var logs bytes.Buffer
	h := newHandler(testCfg, NewStore(12), slog.New(slog.NewJSONHandler(&logs, nil)))
	req := httptest.NewRequest("GET", "/healthz", nil)
	req.Header.Set("traceparent", "00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01")
	h.ServeHTTP(httptest.NewRecorder(), req)
	if !strings.Contains(logs.String(), `"trace_id":"4bf92f3577b34da6a3ce929d0e0e4736"`) {
		t.Fatalf("log line: %s", logs.String())
	}
	logs.Reset()
	h.ServeHTTP(httptest.NewRecorder(), httptest.NewRequest("GET", "/healthz", nil))
	if strings.Contains(logs.String(), "trace_id") {
		t.Fatalf("a request without a traceparent logged a trace id: %s", logs.String())
	}
}
