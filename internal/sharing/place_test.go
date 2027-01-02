package sharing

import (
	"errors"
	"path/filepath"
	"syscall"
	"testing"
)

func TestNothingGoesThroughALink(t *testing.T) {
	root, other := openFolder(t), openFolder(t)
	put(t, root, "real/a.md", "a")
	put(t, other, "a.md", "a")
	link(t, root, "real", "near")
	link(t, root, other.Name(), "far")
	link(t, root, "..", "up")
	noError(t, root.Mkdir("deep", 0o700))
	link(t, root, "../real", "deep/near")
	for _, name := range []string{
		"near/a.md", "near/new", "near/deep/new", "far/a.md", "far/new", "up/new", "deep/near/a.md", "deep/near/new",
	} {
		if file, err := Read(root, name, MaxFileBytes); !errors.Is(err, ErrChanged) {
			t.Errorf("read %s: got %v, %v", name, file, err)
		}
		for what, change := range changes {
			for _, expected := range []*string{nil, printOf("a")} {
				// An agent can make a link at any time. It must not stop the sync of all others.
				if isDone, err := change(root, name, expected); err != nil || isDone {
					t.Errorf("%s %s: got %t, %v", what, name, isDone, err)
				}
			}
		}
	}
	expectContents(t, root, "real/a.md", "a")
	expectOnly(t, root, "real", "a.md")
	expectOnly(t, other, ".", "a.md")
}

func TestABadNameIsRefusedEverywhere(t *testing.T) {
	root := openFolder(t)
	for _, name := range []string{"", ".", "..", "../a", "/etc/hosts", "a\n"} {
		if _, err := Read(root, name, MaxFileBytes); err == nil {
			t.Errorf("%q was read", name)
		}
		for what, change := range changes {
			if _, err := change(root, name, nil); err == nil {
				t.Errorf("%s: %q passed", what, name)
			}
		}
	}
}

func TestAFileIsOnlyOpenedIfNobodyReplacedIt(t *testing.T) {
	root := openFolder(t)
	put(t, root, "other", "other")
	for name, replace := range map[string]func(){
		"another file": func() { put(t, root, "draft", "b"); noError(t, root.Rename("draft", "a.md")) },
		"a link":       func() { link(t, root, "other", "a.md") },
		"a pipe":       func() { noError(t, syscall.Mkfifo(filepath.Join(root.Name(), "a.md"), 0o600)) },
		"a folder":     func() { noError(t, root.Mkdir("a.md", 0o700)) },
	} {
		put(t, root, "a.md", "a")
		seen, err := root.Lstat("a.md")
		noError(t, err)
		noError(t, root.Rename("a.md", "before")) // so that no new file gets its number
		replace()
		if contents, err := fingerprint(root, "a.md", seen); !errors.Is(err, ErrChanged) {
			t.Errorf("%s: got %q, %v", name, contents, err)
		}
		s := search{root: root, now: map[string]reading{}}
		if contents, err := s.fingerprint("a.md", seen); contents != Unsettled || err != nil || len(s.now) > 0 {
			t.Errorf("%s: a look has %q, %v and remembers %v", name, contents, err, s.now)
		}
		noError(t, root.RemoveAll("a.md"))
	}
}
