package check

import (
	"context"
	"testing"
)

func TestWhatOnlyTheServerItselfReaches(t *testing.T) {
	for listener, expected := range map[string]bool{
		"127.0.0.1:53": true, "127.0.0.53%lo:53": true, "[::1]:323": true, "[::1%lo]:323": true, "[::1]%lo:323": true,
		"0.0.0.0:22": false, "*:22": false, "[::]:22": false, "100.64.0.5:22": false, "[fe80::1%eth0]:546": false,
		"127.0.0.1.example:22": false, "": false, ":22": false, "22": false,
	} {
		if isLocal(listener) != expected {
			t.Errorf("%q: got %v", listener, !expected)
		}
	}
}

// The host is never a part of the shell's own text.
func TestAHostCanNotRunAnything(t *testing.T) {
	folder := t.TempDir()
	here := actor{run: withoutTimeout}
	if err := here.fails(t.Context(), connection(3, "$(touch "+folder+"/a)", 1)...); err != nil {
		t.Errorf("got %v", err)
	}
	if err := here.fails(t.Context(), "test", "-e", folder+"/a"); err != nil {
		t.Errorf("got %v", err)
	}
}

// withoutTimeout is for macOS, which doesn't have this command.
func withoutTimeout(ctx context.Context, command []string) answer {
	if command[0] == "timeout" {
		command = command[2:]
	}
	return runCommand(ctx, command)
}
