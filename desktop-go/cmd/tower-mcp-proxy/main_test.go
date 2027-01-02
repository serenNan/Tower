package main

import (
	"os"
	"path/filepath"
	"testing"
)

func TestCleanPaneFiltersPlaceholders(t *testing.T) {
	if got := cleanPane(""); got != nil {
		t.Fatalf("empty pane should be nil, got %q", *got)
	}
	if got := cleanPane("${HERDR_PANE_ID}"); got != nil {
		t.Fatalf("placeholder should be nil, got %q", *got)
	}
	got := cleanPane(" w1:p2 ")
	if got == nil || *got != "w1:p2" {
		t.Fatalf("expected w1:p2, got %v", got)
	}
}

func TestParseOptionsDefaultsAndFlags(t *testing.T) {
	t.Setenv("TOWER_MCP_SOCK", "")
	t.Setenv("TOWER_AGENT_SESSION", "")
	t.Setenv("TOWER_AGENT_MESSAGES_DB", "")

	opts := parseOptions([]string{"--repo", "/tmp/repo", "--python", "/usr/bin/python3", "--session", "s1", "--db", "/tmp/m.db"})
	if opts.repo != "/tmp/repo" || opts.python != "/usr/bin/python3" {
		t.Fatalf("unexpected repo/python: %+v", opts)
	}
	if !opts.hasSess || opts.session != "s1" || opts.db != "/tmp/m.db" {
		t.Fatalf("unexpected session/db: %+v", opts)
	}
	wantSock := filepath.Join("/tmp/repo", ".local", "tower-mcp.sock")
	if opts.sock != wantSock {
		t.Fatalf("want sock %q, got %q", wantSock, opts.sock)
	}
	if _, err := os.Stat(opts.python); err != nil {
		t.Logf("python path check skipped: %v", err)
	}
}

func TestCleanDaemonEnvStripsSessionKeys(t *testing.T) {
	in := []string{
		"PATH=/usr/bin",
		"HERDR_PANE_ID=w1:p1",
		"CLAUDE_CODE_SESSION_ID=sid-1",
		"TOWER_AGENT_SESSION=s1",
		"TOWER_AGENT_MESSAGES_DB=/tmp/m.db",
		"HOME=/tmp/home",
	}
	got := cleanDaemonEnv(in)
	if len(got) != 2 || got[0] != "PATH=/usr/bin" || got[1] != "HOME=/tmp/home" {
		t.Fatalf("unexpected cleaned env: %v", got)
	}
}
