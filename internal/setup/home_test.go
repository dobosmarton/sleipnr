package setup

import (
	"encoding/json/v2"
	"os"
	"os/exec"
	"path/filepath"
	"reflect"
	"strings"
	"syscall"
	"testing"
	"time"
)

const settingsFile = ".claude/settings.json"

// prepared is a home after the setup was there. The file has these contents before, if any.
func prepared(t *testing.T, file, before string) (home string, err error) {
	t.Helper()
	home = t.TempDir()
	if before != "" {
		place := filepath.Join(home, file)
		if err := os.MkdirAll(filepath.Dir(place), 0o700); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(place, []byte(before), 0o600); err != nil {
			t.Fatal(err)
		}
	}
	return home, prepareHome(t.Context(), machine{disk: home, run: func(*exec.Cmd) error { return nil }})
}

func read(t *testing.T, home, file string) string {
	t.Helper()
	text, err := os.ReadFile(filepath.Join(home, file))
	if err != nil {
		t.Fatal(err)
	}
	return string(text)
}

func TestTheSettingsOfTheAgent(t *testing.T) {
	const ours = `"permissions": {"allow": ["mcp__sleipnr__*"]}, "attribution": {"commit": "", "pr": "", "sessionUrl": false}`
	for name, one := range map[string]struct{ before, after string }{
		"a new project": {"", `{"disableClaudeAiConnectors": true, ` + ours + `}`},
		"what a project chose stays": {
			`{"model": "opus", "zoo": {"b": [1.50, null], "a": "é<"}, "permissions": {"deny": ["Read(x)"], "allow": ["Bash(ls:*)"]},
				"attribution": {"commit": "Made with help"}}`,
			`{"model": "opus", "zoo": {"b": [1.50, null], "a": "é<"}, "attribution": {"commit": "Made with help"},
				"permissions": {"deny": ["Read(x)"], "allow": ["Bash(ls:*)", "mcp__sleipnr__*"]}, "disableClaudeAiConnectors": true}`,
		},
		"connectors are on":           {`{"disableClaudeAiConnectors": false, ` + ours + `}`, `{"disableClaudeAiConnectors": true, ` + ours + `}`},
		"connectors are on by a word": {`{"disableClaudeAiConnectors": "no", ` + ours + `}`, `{"disableClaudeAiConnectors": true, ` + ours + `}`},
		"no permissions yet":          {`{"permissions": null}`, `{"disableClaudeAiConnectors": true, ` + ours + `}`},
	} {
		home, err := prepared(t, settingsFile, one.before)
		if err != nil {
			t.Errorf("%s: %v", name, err)
			continue
		}
		var got, expected any
		if err := json.Unmarshal([]byte(read(t, home, settingsFile)), &got); err != nil {
			t.Errorf("%s: %v", name, err)
		}
		if err := json.Unmarshal([]byte(one.after), &expected); err != nil {
			t.Fatal(err)
		}
		if !reflect.DeepEqual(got, expected) {
			t.Errorf("%s: got %v", name, got)
		}
	}
}

func TestSettingsThatAreRightStayAsTheyAre(t *testing.T) {
	const right = `{"attribution":{},  "permissions":{"allow":["mcp__sleipnr__*"]}, "disableClaudeAiConnectors":true}`
	home, err := prepared(t, settingsFile, right)
	if got := read(t, home, settingsFile); err != nil || got != right {
		t.Errorf("got %q and %v", got, err)
	}
}

// Somebody may be able to repair them.
func TestDamagedSettingsStayAsTheyAre(t *testing.T) {
	for _, damaged := range []string{"{", "[]", `{"permissions": {"allow": 5}}`} {
		home, err := prepared(t, settingsFile, damaged)
		if err == nil || !strings.HasPrefix(err.Error(), "settings.json: ") {
			t.Errorf("%s: got %v", damaged, err)
		}
		if got := read(t, home, settingsFile); got != damaged {
			t.Errorf("%s became %s", damaged, got)
		}
	}
}

func TestTheShellUsesTheProjectsOwnToken(t *testing.T) {
	home, err := prepared(t, ".bashrc", "alias ll='ls -l'\n")
	if err != nil {
		t.Fatal(err)
	}
	got := read(t, home, ".bashrc")
	if !strings.HasPrefix(got, "alias ll='ls -l'\n\n# Sleipnr: ") || !strings.HasSuffix(got, "\nunset ANTHROPIC_API_KEY\n") {
		t.Errorf("got %q", got)
	}
}

// A file that is written again would look like a change of the project.
func TestASecondSetupWritesNothingInAHome(t *testing.T) {
	home, err := prepared(t, ".bashrc", "# mine\n")
	if err != nil {
		t.Fatal(err)
	}
	longAgo := time.Now().Add(-time.Hour).Truncate(time.Second)
	for _, file := range []string{settingsFile, ".bashrc"} {
		if err := os.Chtimes(filepath.Join(home, file), longAgo, longAgo); err != nil {
			t.Fatal(err)
		}
	}
	if err := prepareHome(t.Context(), machine{disk: home, run: func(*exec.Cmd) error { return nil }}); err != nil {
		t.Fatal(err)
	}
	for _, file := range []string{settingsFile, ".bashrc"} {
		found, err := os.Stat(filepath.Join(home, file))
		if err != nil || !found.ModTime().Equal(longAgo) {
			t.Errorf("%s was written again: %v", file, err)
		}
	}
}

// This one runs as on a server, only with a made-up Rex.
func TestWhatAHomeGetsIsPrivate(t *testing.T) {
	defer syscall.Umask(syscall.Umask(0o022))
	home, programs := t.TempDir(), t.TempDir()
	t.Chdir(t.TempDir()) // for a mistake that uses the folder it runs in
	rex := "#!/bin/sh\necho \"$REX_AUTOSTART $*\" > said-by-rex\n"
	if err := os.WriteFile(filepath.Join(programs, "rex"), []byte(rex), 0o755); err != nil {
		t.Fatal(err)
	}
	t.Setenv("PATH", programs+":/usr/bin:/bin")
	if err := PrepareHome(t.Context(), home, t.Output()); err != nil {
		t.Fatal(err)
	}
	if got := read(t, home, "said-by-rex"); got != "0 skill setup --agent claude\n" {
		t.Errorf("rex was asked for %q", got)
	}
	for name, mode := range map[string]os.FileMode{
		".claude": 0o700, ".config": 0o700, ".config/sleipnr": 0o700, "work": 0o700, settingsFile: 0o600, ".bashrc": 0o600,
	} {
		found, err := os.Stat(filepath.Join(home, name))
		if err != nil || found.Mode().Perm() != mode {
			t.Errorf("%s: got %v, %v", name, found, err)
		}
	}
}

// It would change the folder that it runs in. Here that is an empty one, and there are no programs.
func TestAnAccountWithoutAHomeIsRefused(t *testing.T) {
	here := t.TempDir()
	t.Chdir(here)
	t.Setenv("PATH", here)
	err := PrepareHome(t.Context(), "", t.Output())
	left, lookErr := os.ReadDir(here)
	if err == nil || lookErr != nil || len(left) > 0 {
		t.Errorf("got %v, and %v is left", err, left)
	}
}
