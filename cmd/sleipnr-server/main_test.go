package main

import "testing"

func TestWrongArgumentsStartNothing(t *testing.T) {
	for _, arguments := range [][]string{
		{},
		{"unknown"},
		{"gate"},
		{"gate", "one", "two"},
		{"check-push", "one"},
		{"saved-keys", "one"},
		{"git-rules"},
		{"git-remote", "one"},
		{"agent-tools", "one"},
		{"file-door", "one"},
		{"exchange-files", "one"},
		{"check", "one"},
		{"setup", "one", "two"},
		{"prepare-home", "one"},
	} {
		if code := run(t.Context(), "/program", arguments); code != wrongUse {
			t.Errorf("%q: got %d instead of %d", arguments, code, wrongUse)
		}
	}
}
