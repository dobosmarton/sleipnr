package exchange

import (
	"errors"
	"fmt"
	"io"
	"io/fs"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"

	"github.com/dobosmarton/sleipnr/internal/sharing"
)

const longAgo = 1_700_000_000_123_456_789

func noError(t *testing.T, err error) {
	t.Helper()
	if err != nil {
		t.Fatal(err)
	}
}

func write(t *testing.T, path, contents string) {
	t.Helper()
	noError(t, os.MkdirAll(filepath.Dir(path), 0o700))
	noError(t, os.WriteFile(path, []byte(contents), 0o600))
}

func expectContents(t *testing.T, path, expected string) {
	t.Helper()
	if got, err := os.ReadFile(path); err != nil || string(got) != expected {
		t.Errorf("%s has %q, %v", path, got, err)
	}
}

// home is that of a project with one repository. Its .bashrc is what nobody may reach.
func home(t *testing.T, list string) string {
	t.Helper()
	home := t.TempDir()
	write(t, filepath.Join(home, ".bashrc"), "start")
	write(t, filepath.Join(home, "list.json"), list)
	write(t, filepath.Join(home, "work/app/.git/config"), "")
	write(t, filepath.Join(home, "work/app/.env"), "secret")
	write(t, filepath.Join(home, "work/app/notes/a.md"), "a")
	write(t, filepath.Join(home, "work/app/kept.txt"), "kept")
	return home
}

const appOnly = `{"app": {"to_server": [".env"], "both_ways": ["notes"]}}`

// ask has everything that it answers after the greeting.
func ask(home, requests string) (string, error) {
	var answers strings.Builder
	exchange := New(filepath.Join(home, "work"), filepath.Join(home, "list.json"))
	err := exchange.Serve(strings.NewReader(requests), &answers)
	return strings.TrimPrefix(answers.String(), `{"sleipnr": "shared files"}`+"\n"), err
}

func expectAnswer(t *testing.T, home, requests, expected string) {
	t.Helper()
	if got, err := ask(home, requests); err != nil || got != expected {
		t.Errorf("%s\ngot  %q, %v\nnot  %q", requests, got, err, expected)
	}
}

func expectRefusal(t *testing.T, home, requests, reason string) {
	t.Helper()
	if got, err := ask(home, requests); err == nil || !strings.Contains(err.Error(), reason) || got != "" {
		t.Errorf("%s\ngot %q, %v", requests, got, err)
	}
}

func TestItGreetsBeforeAnybodyAsks(t *testing.T) {
	var answers strings.Builder
	noError(t, New("", "").Serve(strings.NewReader(""), &answers))
	if answers.String() != `{"sleipnr": "shared files"}`+"\n" {
		t.Errorf("got %q", answers.String())
	}
}

func TestSeveralRequestsInOneConnection(t *testing.T) {
	home := home(t, appOnly)
	expectAnswer(t, home,
		fmt.Sprintf(`{"do":"put","folder":"app","name":"notes/b.md","expected":null,"size":3,"modified":%d}`+"\nnew", longAgo)+
			`{"do":"get","folder":"app","name":"notes/b.md"}`+"\n"+
			`{"do":"put","folder":"app","name":"notes/b.md","expected":"old","size":4,"modified":0}`+"\nlate"+
			`{"do":"delete","folder":"app","name":"notes/b.md","expected":"11507a0e2f5e69d5dfa40a62a1bd7b6ee57e6bcd85c67c9b8431b36fff21c437"}`+"\n"+
			`{"do":"get","folder":"app","name":"notes/b.md"}`+"\n",
		`{"done":true}`+"\n"+fmt.Sprintf(`{"size":3,"modified":%d}`+"\nnew", longAgo)+
			`{"done":false}`+"\n"+`{"done":true}`+"\n"+`{"size":0,"modified":0}`+"\n")
}

func TestEverythingElseIsRefused(t *testing.T) {
	home := home(t, appOnly)
	for _, place := range [][2]string{
		{"app", "kept.txt"},
		{"app", ".git/config"},
		{"app", "../../.bashrc"},
		{"app", "notes/../../../.bashrc"},
		{"app", "/etc/hosts"},
		{"app", ""},
		{"../work/app", "notes/a.md"},
		{"other", "notes/a.md"},
		{"", "app/notes/a.md"},
	} {
		for _, do := range []string{"get", "put", "delete"} {
			request := fmt.Sprintf(`{"do":%q,"folder":%q,"name":%q,"size":0,"modified":0}`+"\n", do, place[0], place[1])
			expectRefusal(t, home, request, "isn't shared")
		}
	}
	expectContents(t, filepath.Join(home, ".bashrc"), "start")
	expectContents(t, filepath.Join(home, "work/app/kept.txt"), "kept")
}

// Whatever arrives here, it changes only what is shared, and no key leaves.
func FuzzRequestsStayWithTheSharedFiles(f *testing.F) {
	for _, requests := range []string{
		`{"do":"look"}` + "\n" + `{"do":"get","folder":"app","name":"notes/a.md"}` + "\n",
		`{"do":"get","folder":"app","name":".env"}` + "\n",
		`{"do":"put","folder":"app","name":"notes/b.md","size":3,"modified":5}` + "\nnew",
		`{"do":"put","folder":"app","name":"notes/../kept.txt","size":1,"modified":5}` + "\nb",
		`{"do":"delete","folder":"app/..","name":"notes/a.md","expected":"a"}` + "\n",
	} {
		f.Add(requests)
	}
	f.Fuzz(func(t *testing.T, requests string) {
		if strings.Contains(requests, "secret") {
			t.Skip("it may send back what it brought itself")
		}
		home := home(t, appOnly)
		answers, _ := ask(home, requests) // most of it is refused
		if strings.Contains(answers, "secret") {
			t.Errorf("the key came back: %q", answers)
		}
		expectContents(t, filepath.Join(home, ".bashrc"), "start")
		expectContents(t, filepath.Join(home, "work/app/kept.txt"), "kept")
		expectContents(t, filepath.Join(home, "work/app/.git/config"), "")
		expectNoFileBeside(t, home, ".bashrc", "list.json", "work/app/kept.txt", "work/app/.env", "work/app/notes/", "work/app/.git/")
	})
}

// expectNoFileBeside takes names of files, and of folders with a slash at the end.
func expectNoFileBeside(t *testing.T, home string, known ...string) {
	t.Helper()
	noError(t, fs.WalkDir(os.DirFS(home), ".", func(name string, entry fs.DirEntry, err error) error {
		isKnown := slices.ContainsFunc(known, func(one string) bool {
			return name == one || strings.HasSuffix(one, "/") && strings.HasPrefix(name, one)
		})
		if err == nil && !entry.IsDir() && !isKnown {
			t.Errorf("there is a new file: %s", name)
		}
		return err
	}))
}

func TestAWholeFolderEndsWhereItEnds(t *testing.T) {
	home := home(t, `{"data": {"to_server": [], "both_ways": ["."]}}`)
	if _, err := ask(home, `{"do":"look"}`+"\n"); err != nil {
		t.Fatal(err)
	}
	for _, name := range []string{"../.bashrc", "/etc/hosts", ".", "", ".env", "a/../../.bashrc", "a/.x"} {
		for _, do := range []string{"get", "put", "delete"} {
			request := fmt.Sprintf(`{"do":%q,"folder":"data","name":%q,"size":0,"modified":0}`+"\n", do, name)
			expectRefusal(t, home, request, "isn't shared")
		}
	}
	expectContents(t, filepath.Join(home, ".bashrc"), "start")
}

func TestAKeyCanNotBeRead(t *testing.T) {
	expectRefusal(t, home(t, appOnly), `{"do":"get","folder":"app","name":".env"}`+"\n", "only to the server")
}

func TestThereIsNothingElseToAskFor(t *testing.T) {
	home := home(t, appOnly)
	for _, request := range []string{`{"do":"run","folder":"app","name":".env"}`, `{"folder":"app","name":".env"}`} {
		expectRefusal(t, home, request+"\n", "no such request")
	}
}

func TestANumberHasItsLimits(t *testing.T) {
	home := home(t, appOnly)
	put := `{"do":"put","folder":"app","name":%q,"expected":"other"%s}` + "\n"
	for _, one := range []struct{ name, numbers string }{
		{".env", fmt.Sprintf(`,"modified":0,"size":%d`, sharing.MaxOneWayBytes+1)},
		{"notes/a.md", fmt.Sprintf(`,"modified":0,"size":%d`, sharing.MaxFileBytes+1)},
		{"notes/a.md", `,"modified":0,"size":-1`},
		{"notes/a.md", `,"modified":0`},
		{"notes/a.md", `,"size":0`},
		{"notes/a.md", `,"size":0,"modified":-1`},
		{"notes/a.md", `,"size":0,"modified":4611686018427387905`},
	} {
		expectRefusal(t, home, fmt.Sprintf(put, one.name, one.numbers), "not allowed")
	}
	size := sharing.MaxFileBytes + 1
	large := fmt.Sprintf(put, ".env", fmt.Sprintf(`,"modified":4611686018427387904,"size":%d`, size))
	expectAnswer(t, home, large+strings.Repeat("x", size), `{"done":false}`+"\n")
}

// The Mac looks every few seconds. Without this, every look would read every file.
func TestAConnectionRemembersWhatItHasRead(t *testing.T) {
	exchange := New(filepath.Join(home(t, appOnly), "work"), "")
	list := sharing.List{"app": {BothWays: []string{"notes"}}}
	_, err := exchange.look(list)
	noError(t, err)
	first := exchange.watches["app"]
	_, err = exchange.look(list)
	noError(t, err)
	if first == nil || exchange.watches["app"] != first {
		t.Errorf("got %p after %p", exchange.watches["app"], first)
	}
}

func TestADamagedListStopsEverything(t *testing.T) {
	home := home(t, `{"app": `)
	for _, request := range []string{`{"do":"look"}`, `{"do":"get","folder":"app","name":"notes/a.md"}`} {
		expectRefusal(t, home, request+"\n", "is damaged")
	}
}

// The Mac could otherwise fill a folder where the code comes in later, and Git wants an empty one.
func TestAFolderThatIsGoneIsNotMadeAgain(t *testing.T) {
	home := home(t, `{"new": {"to_server": [".env"], "both_ways": []}}`)
	expectRefusal(t, home, `{"do":"put","folder":"new","name":".env","size":0,"modified":0}`+"\n", "")
	if _, err := os.Lstat(filepath.Join(home, "work/new")); err == nil {
		t.Error("it is there now")
	}
}

func TestWhatBreaksOffIsAnError(t *testing.T) {
	home := home(t, appOnly)
	for _, requests := range []string{
		`{"do":"look"}`,
		`{"do":"look"`,
		"\n",
		"[]\n",
		"{\"do\":\"\xff\"}\n",
		`{"do":"put","folder":"app","name":"notes/a.md","size":3,"modified":0}` + "\nne",
		`{"do":"put","folder":"app","name":"notes/a.md","size":3,"modified":0}` + "\n",
	} {
		if got, err := ask(home, requests); err == nil || errors.Is(err, io.EOF) || got != "" {
			t.Errorf("%q: got %q, %v", requests, got, err)
		}
	}
	expectContents(t, home+"/work/app/notes/a.md", "a")
}

func TestALineHasItsLimit(t *testing.T) {
	home := home(t, `{}`)
	start, end := `{"do":"look","name":"`, `"}`+"\n"
	longest := start + strings.Repeat("x", 4<<20-len(start)-len(end)) + end
	expectAnswer(t, home, longest, `{"folders":{}}`+"\n")
	expectRefusal(t, home, "{ "+longest[1:], "too long")
}

func TestAnAnswerSaysNothingAsAnEmptyList(t *testing.T) {
	home := home(t, `{"app": {"to_server": [], "both_ways": []}}`)
	write(t, home+"/work/app/.git/sleipnr-id", "1")
	expectAnswer(t, home, `{"do":"look"}`+"\n", `{"folders":{"app":{"id":"1","to_server":[],"both_ways":[],`+
		`"files":{},"missing":[],"links":[],"left_out":{}}}}`+"\n")
}

// An agent can make a link in a shared folder at any time.
func TestALinkOnTheWayOnlyStopsWhatIsBehindIt(t *testing.T) {
	home := home(t, appOnly)
	noError(t, os.Symlink(filepath.Join(home, "work"), filepath.Join(home, "work/app/notes/link")))
	expectAnswer(t, home,
		`{"do":"put","folder":"app","name":"notes/link/new","size":1,"modified":0}`+"\nx"+
			`{"do":"delete","folder":"app","name":"notes/link/app/kept.txt","expected":"1"}`+"\n"+
			`{"do":"put","folder":"app","name":"notes/b.md","size":1,"modified":0}`+"\nb",
		`{"done":false}`+"\n"+`{"done":false}`+"\n"+`{"done":true}`+"\n")
	expectRefusal(t, home, `{"do":"get","folder":"app","name":"notes/link/app/kept.txt"}`+"\n", "behind a link")
	expectNoFileBeside(t, home, ".bashrc", "list.json", "work/app/")
}
