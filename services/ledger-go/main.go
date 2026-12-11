// Command ledger-go is a general-ledger journal service: the stand-in for an
// accounting system's journal application programming interface (API).
package main

import (
	"context"
	"errors"
	"log/slog"
	"net/http"
	"os"
	"os/signal"
	"syscall"
	"time"
)

type config struct {
	addr     string
	resource string // this server's resource identifier; tokens must carry it as audience
	secret   string
	issuer   string
}

func env(key, fallback string) string {
	if v := os.Getenv(key); v != "" {
		return v
	}
	return fallback
}

func main() {
	cfg := config{
		addr:     env("LEDGER_ADDR", ":8090"),
		resource: env("LEDGER_RESOURCE", "http://localhost:8090"),
		// In production: tokens are RS256 and verified against the authorization server's JSON Web Key Set.
		// In this demo: an HS256 secret shared with the token issuer, because the demo runs no key server.
		secret: env("HR_JWT_SECRET", "dev-only-change-me"),
		issuer: env("LEDGER_ISSUER", "multi-agent-finance-example-local"),
	}
	logger := slog.New(slog.NewJSONHandler(os.Stdout, nil))

	srv := &http.Server{
		Addr:              cfg.addr,
		Handler:           newHandler(cfg, NewStore(), logger),
		ReadHeaderTimeout: 10 * time.Second,
		// shortcut: fixed timeouts, tune when a request legitimately runs longer
		ReadTimeout:  30 * time.Second, // a client that never sends its body must not hold a connection
		WriteTimeout: 30 * time.Second,
		IdleTimeout:  60 * time.Second,
	}

	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	go func() {
		<-ctx.Done()
		// Give in-flight requests a bounded time to finish before the process exits.
		shutdownCtx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
		defer cancel()
		_ = srv.Shutdown(shutdownCtx)
	}()

	logger.Info("ledger listening", "addr", cfg.addr, "resource", cfg.resource)
	if err := srv.ListenAndServe(); !errors.Is(err, http.ErrServerClosed) {
		logger.Error("server stopped", "error", err)
		os.Exit(1)
	}
}
