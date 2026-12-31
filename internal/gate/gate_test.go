package gate

import (
	"encoding/json/v2"
	"errors"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/dobosmarton/sleipnr/internal/fakegithub"
)

// This file has what the tests of this package share, and the tests of gate.go. The whole way
// of a push, from the agent's Git to GitHub, is tested in tests/test_gatekeeper.py.

const (
	app     = "GET /repos/me/app"
	madeUp  = "made-up"
	nothing = "0000000000000000000000000000000000000000"
)

type anything = map[string]any

// No test may reach the real GitHub. It only answers to https, so Git can't use that here.
func TestMain(m *testing.M) {
	if err := os.Setenv("GIT_ALLOW_PROTOCOL", "file:http"); err != nil {
		panic(err)
	}
	os.Exit(m.Run())
}

func TestGitCanNotReachTheRealGitHub(t *testing.T) {
	copyOf, err := openMirror(newSettings(t, "https://github.com"), "me/app")
	noError(t, err)
	expectError(t, copyOf.refresh(t.Context()), "transport 'https' not allowed")
}

// newSettings is a project with me/app and me/new, and a key for me/app. No commit may say "robot".
func newSettings(t *testing.T, address string) *settings {
	t.Helper()
	s, err := readSettings(writeSettings(t, t.TempDir(), address, address))
	noError(t, err)
	return s
}

func writeSettings(t *testing.T, root, github, api string) (path string) {
	t.Helper()
	in := func(name string) string { return filepath.Join(root, name) }
	write(t, in("keys/me@app"), madeUp+"\n")
	write(t, in("repositories"), `{"me/app": "app", "me/new": "new"}`)
	text, err := json.Marshal(anything{
		"github": github, "api": api, "state": in("state"), "keys": in("keys"), "work": in("work"),
		"shared_list": in("shared"), "repositories": in("repositories"), "banned_words": []string{"robot"},
	})
	noError(t, err)
	write(t, in("settings.json"), string(text))
	return in("settings.json")
}

func write(t *testing.T, path, contents string) {
	t.Helper()
	if err := errors.Join(
		os.MkdirAll(filepath.Dir(path), 0o700),
		os.WriteFile(path, []byte(contents), 0o600),
	); err != nil {
		t.Fatal(err)
	}
}

func expectError(t *testing.T, err error, part string) {
	t.Helper()
	if err == nil || !strings.Contains(err.Error(), part) {
		t.Errorf("got %v instead of %q", err, part)
	}
}

func noError(t *testing.T, err error) {
	t.Helper()
	if err != nil {
		t.Fatal(err)
	}
}

func TestWhatFollowsTheFirstLineIsLeftForGit(t *testing.T) {
	requests := strings.NewReader("first\nsecond\n")
	line, err := readLine(requests)
	if err != nil || string(line) != "first" || requests.Len() != len("second\n") {
		t.Errorf("got %q, %v, and %d bytes are left", line, err, requests.Len())
	}
}

func TestARequestThatNeverEndsIsRefused(t *testing.T) {
	_, err := readLine(strings.NewReader(strings.Repeat("x", maxRequestBytes+1) + "\n"))
	expectError(t, err, "too long")
	_, err = readLine(strings.NewReader("half"))
	expectError(t, err, "broke off")
}

func TestTheHookRunsThisProgramWhateverItsNameIs(t *testing.T) {
	root := t.TempDir()
	program := filepath.Join(root, "it's $HOME", "program")
	write(t, program, "")
	folder, err := Gate{Program: program}.writeHook(filepath.Join(root, "hooks"))
	noError(t, err)
	hook := filepath.Join(folder, "pre-receive")
	details, err := os.Stat(hook)
	noError(t, err)
	if details.Mode().Perm() != 0o700 {
		t.Errorf("Git can't start it: %v", details.Mode())
	}
	text, err := os.ReadFile(hook)
	noError(t, err)
	if !strings.Contains(string(text), `it'\''s $HOME/program' check-push`) {
		t.Errorf("got %s", text)
	}
	left, err := os.ReadDir(folder)
	if err != nil || len(left) != 1 {
		t.Errorf("a draft stayed: %v, %v", left, err)
	}
}

// Git would look for it in another folder, find nothing, and accept every push.
func TestThereIsNoHookWithoutAFullPath(t *testing.T) {
	folder := filepath.Join(t.TempDir(), "hooks")
	_, err := Gate{Program: "sleipnr-server"}.writeHook(folder)
	expectError(t, err, "full path")
}

func TestARequestThatMakesNoSenseIsRefused(t *testing.T) {
	site := fakegithub.Start(t)
	s := newSettings(t, site.Address)
	path := filepath.Join(filepath.Dir(s.Repositories), "settings.json")
	for _, request := range []string{
		"\n", "null\n", "[]\n", "{}\n", `{"do": "list_pull_requests"}` + "\n",
		`{"repository": "me/app"}` + "\n", `{"do": 1, "repository": "me/app"}` + "\n",
		`{"do": "merge_pull_request", "repository": "me/app"}` + "\n",
		`{"do": "upload-pack", "repository": "me/app"}` + "\n",
		`{"Do": "list_pull_requests", "Repository": "me/app"}` + "\n",
		`{"do": "list_pull_requests", "repository": "me/app", "repository": "me/new"}` + "\n",
	} {
		var answers strings.Builder
		err := Gate{Program: "/program", SettingsPath: path}.Answer(t.Context(), strings.NewReader(request), &answers)
		if err == nil || answers.Len() > 0 {
			t.Errorf("%q got %q", request, answers.String())
		}
	}
	if len(site.Asked()) > 0 {
		t.Errorf("GitHub was asked: %+v", site.Asked())
	}
}
