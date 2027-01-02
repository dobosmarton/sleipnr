package sharing

import (
	"errors"
	"io/fs"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

var longAgo = time.Unix(1_700_000_000, 123_456_789)

func openFolder(t *testing.T) *os.Root {
	t.Helper()
	root, err := os.OpenRoot(t.TempDir())
	noError(t, err)
	t.Cleanup(func() { noError(t, root.Close()) })
	return root
}

// put writes a file as if that was a while ago.
func put(t *testing.T, root *os.Root, name, contents string) {
	t.Helper()
	noError(t, root.MkdirAll(filepath.Dir(name), 0o700))
	noError(t, root.WriteFile(name, []byte(contents), 0o600))
	noError(t, root.Chtimes(name, longAgo, longAgo))
}

func link(t *testing.T, root *os.Root, to, name string) {
	t.Helper()
	noError(t, root.Symlink(to, name))
}

func expectContents(t *testing.T, root *os.Root, name, expected string) {
	t.Helper()
	if got, err := root.ReadFile(name); err != nil || string(got) != expected {
		t.Errorf("%s has %q, %v", name, got, err)
	}
}

func expectOnly(t *testing.T, root *os.Root, folder string, names ...string) {
	t.Helper()
	entries, err := fs.ReadDir(root.FS(), folder)
	noError(t, err)
	var found []string
	for _, entry := range entries {
		found = append(found, entry.Name())
	}
	if strings.Join(found, " ") != strings.Join(names, " ") {
		t.Errorf("%s has %q", folder, found)
	}
}

func printOf(contents string) *string { return new(Fingerprint([]byte(contents))) }

func TestTheFingerprintIsTheSameEverywhere(t *testing.T) {
	// As "shasum -a 256" has it.
	if got := Fingerprint([]byte("new")); got != "11507a0e2f5e69d5dfa40a62a1bd7b6ee57e6bcd85c67c9b8431b36fff21c437" {
		t.Errorf("got %s", got)
	}
}

func TestReadHasTheContentsAndTheDate(t *testing.T) {
	root := openFolder(t)
	put(t, root, "notes/a.md", "a")
	file, err := Read(root, "notes/a.md", MaxFileBytes)
	if err != nil || string(file.Contents) != "a" || file.Modified != longAgo.UnixNano() {
		t.Errorf("got %v, %v", file, err)
	}
}

func TestWhatIsNoFileReadsAsEmpty(t *testing.T) {
	root := openFolder(t)
	put(t, root, "notes/a.md", "a")
	link(t, root, "notes/a.md", "link")
	for _, name := range []string{"none", "none/a.md", "notes", "notes/a.md/below", "link"} {
		if file, err := Read(root, name, MaxFileBytes); err != nil || len(file.Contents) > 0 || file.Modified != 0 {
			t.Errorf("%s: got %v, %v", name, file, err)
		}
	}
}

func TestReadStopsAtTheLimit(t *testing.T) {
	root := openFolder(t)
	put(t, root, "large", "")
	noError(t, os.Truncate(filepath.Join(root.Name(), "large"), MaxFileBytes+1))
	if _, err := Read(root, "large", MaxFileBytes); !errors.Is(err, ErrChanged) {
		t.Errorf("got %v", err)
	}
	if file, err := Read(root, "large", MaxOneWayBytes); err != nil || len(file.Contents) != MaxFileBytes+1 {
		t.Errorf("got %d bytes, %v", len(file.Contents), err)
	}
}

func TestWriteMakesANewFileOnlyForItsOwner(t *testing.T) {
	root := openFolder(t)
	isDone, err := Write(root, "notes/deep/a.md", File{[]byte("new"), longAgo.UnixNano()}, nil)
	if err != nil || !isDone {
		t.Fatalf("got %t, %v", isDone, err)
	}
	expectContents(t, root, "notes/deep/a.md", "new")
	expectOnly(t, root, "notes/deep", "a.md")
	file, err := root.Stat("notes/deep/a.md")
	noError(t, err)
	if file.Mode() != 0o600 || !file.ModTime().Equal(longAgo) {
		t.Errorf("got %v from %v", file.Mode(), file.ModTime())
	}
	folder, err := root.Stat("notes/deep")
	noError(t, err)
	if folder.Mode().Perm() != 0o700 {
		t.Errorf("the folder has %v", folder.Mode())
	}
}

func TestWriteKeepsWhoMayReadAFileButNotThatItCanBeStarted(t *testing.T) {
	root := openFolder(t)
	put(t, root, "a", "old")
	noError(t, root.Chmod("a", 0o755))
	if isDone, err := Write(root, "a", File{Contents: []byte("new")}, printOf("old")); err != nil || !isDone {
		t.Fatalf("got %t, %v", isDone, err)
	}
	expectContents(t, root, "a", "new")
	if file, err := root.Stat("a"); err != nil || file.Mode() != 0o644 {
		t.Errorf("got %v, %v", file.Mode(), err)
	}
}

type change func(root *os.Root, name string, expected *string) (bool, error)

var changes = map[string]change{
	"write": func(root *os.Root, name string, expected *string) (bool, error) {
		return Write(root, name, File{Contents: []byte("new")}, expected)
	},
	"delete": Delete,
}

func TestAFileThatSomebodyChangedStaysAsItIs(t *testing.T) {
	for what, change := range changes {
		root := openFolder(t)
		put(t, root, "a", "from the agent")
		put(t, root, "folder/one", "one")
		link(t, root, "a", "link")
		for _, one := range []struct {
			name     string
			expected *string
		}{
			{"a", nil},
			{"a", printOf("old")},
			{"a", new("")},
			{"none", printOf("old")},
			{"folder", nil},
			{"folder", printOf("one")},
			{"link", nil},
			{"link", printOf("from the agent")},
			// A file in the place of a folder must not stop the sync of all others.
			{"a/below", nil},
			{"a/below", printOf("old")},
		} {
			if isDone, err := change(root, one.name, one.expected); err != nil || isDone {
				t.Errorf("%s %s: got %t, %v", what, one.name, isDone, err)
			}
		}
		expectContents(t, root, "a", "from the agent")
		expectOnly(t, root, ".", "a", "folder", "link")
	}
}

// Your editor saves it while a large file from the other side is written next to it.
func TestWhatSomebodySavesInTheMeantimeIsNeverLost(t *testing.T) {
	root := openFolder(t)
	for _, name := range []string{"old.md", "new.md"} {
		var expected *string
		if name == "old.md" {
			put(t, root, name, "old")
			expected = printOf("old")
		}
		saved := make(chan error, 1)
		go func() {
			for {
				if drafts, err := fs.Glob(root.FS(), draftStart+"*"); err != nil || len(drafts) > 0 {
					saved <- errors.Join(err, root.WriteFile(name, []byte("mine"), 0o600))
					return
				}
			}
		}()
		_, err := Write(root, name, File{Contents: make([]byte, 20<<20)}, expected)
		noError(t, err)
		noError(t, <-saved)
		expectContents(t, root, name, "mine")
	}
}

func TestDelete(t *testing.T) {
	root := openFolder(t)
	put(t, root, "notes/a.md", "a")
	for _, expected := range []*string{printOf("a"), nil} {
		if isDone, err := Delete(root, "notes/a.md", expected); err != nil || !isDone {
			t.Errorf("got %t, %v", isDone, err)
		}
	}
	expectOnly(t, root, "notes")
}

// Not even to a place in the same folder.
func TestAFailedWriteLeavesNothingBehind(t *testing.T) {
	root := openFolder(t)
	put(t, root, "folder/a", "")
	if isDone, err := replace(root, "folder", File{Contents: []byte("new")}, newFile, nil); err != nil || isDone {
		t.Errorf("a file took the place of a folder: %t, %v", isDone, err)
	}
	expectOnly(t, root, ".", "folder")
	put(t, root, "closed/a", "old")
	noError(t, root.Chmod("closed", 0o500))
	t.Cleanup(func() { noError(t, root.Chmod("closed", 0o700)) })
	if isDone, err := Write(root, "closed/a", File{Contents: []byte("new")}, printOf("old")); err == nil || isDone {
		t.Errorf("got %t, %v", isDone, err)
	}
	expectContents(t, root, "closed/a", "old")
	expectOnly(t, root, "closed", "a")
}
