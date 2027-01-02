package sharing

import (
	"errors"
	"io/fs"
	"maps"
	"os"
	"path/filepath"
	"slices"
	"strconv"
	"strings"
	"testing"
	"time"
)

var app = Folder{ToServer: []string{".env", "keys"}, BothWays: []string{"notes", "list.yaml"}}

func look(t *testing.T, root *os.Root, shared Folder) Look {
	t.Helper()
	found, err := new(Watch).Look(root, shared)
	noError(t, err)
	return found
}

func expectFiles(t *testing.T, found Look, names ...string) {
	t.Helper()
	if got := slices.Sorted(maps.Keys(found.Files)); !slices.Equal(got, names) {
		t.Errorf("found %q", got)
	}
}

func TestLookFindsOnlyWhatIsShared(t *testing.T) {
	root := openFolder(t)
	for _, name := range []string{
		".env", "keys/.hidden", "keys/one", "list.yaml", "notes/a.md", "notes/deep/b.md",
		"notes/.env", "notes/.git/config", "keys/.DS_Store", "keys/" + draftStart + "1", "other.txt", ".bashrc",
	} {
		put(t, root, name, name)
	}
	found := look(t, root, app)
	expectFiles(t, found, ".env", "keys/.hidden", "keys/one", "list.yaml", "notes/a.md", "notes/deep/b.md")
	if found.Files["notes/a.md"] != *printOf("notes/a.md") {
		t.Errorf("got %q", found.Files["notes/a.md"])
	}
	if size := len(".envkeys/.hiddenkeys/onelist.yamlnotes/a.mdnotes/deep/b.md"); found.Size != int64(size) {
		t.Errorf("all together have %d bytes", found.Size)
	}
	if len(found.Missing)+len(found.Links)+len(found.LeftOut) > 0 {
		t.Errorf("got %+v", found)
	}
}

func TestAWholeFolderComesWithoutItsHiddenFiles(t *testing.T) {
	root := openFolder(t)
	for _, name := range []string{"a.md", "deep/b.md", ".env", ".git/config", "deep/.x"} {
		put(t, root, name, "")
	}
	expectFiles(t, look(t, root, Folder{BothWays: []string{Everything}}), "a.md", "deep/b.md")
}

func TestWhatIsNotThereIsMissing(t *testing.T) {
	root := openFolder(t)
	put(t, root, "file", "")
	shared := Folder{ToServer: []string{".env", "file/below"}, BothWays: []string{"notes/deep"}}
	if found := look(t, root, shared); !slices.Equal(found.Missing, []string{".env", "file/below", "notes/deep"}) {
		t.Errorf("got %+v", found)
	}
}

// It counts for the shared name as a whole. Files behind it would look as if they could be read.
func TestALinkIsNamedAndNeverFollowed(t *testing.T) {
	root, other := openFolder(t), openFolder(t)
	put(t, other, "deep/a.md", "a")
	put(t, root, "real/a.md", "a")
	link(t, root, other.Name(), "notes")
	link(t, root, "real", "near")
	link(t, root, "nowhere", "list.yaml")
	link(t, root, "a.md", "real/link.md")
	link(t, root, other.Name(), "real/folder")
	shared := Folder{BothWays: []string{"notes", "notes/deep", "notes/none", "near", "list.yaml", "real"}}
	found := look(t, root, shared)
	if !slices.Equal(found.Links, []string{"notes", "notes/deep", "notes/none", "near", "list.yaml"}) {
		t.Errorf("got %q", found.Links)
	}
	expectFiles(t, found, "real/a.md")
	if len(found.Missing) > 0 {
		t.Errorf("missing: %q", found.Missing)
	}
}

func TestAWholeFolderCanBeALinkToo(t *testing.T) {
	moved := openFolder(t)
	put(t, moved, "a.md", "a")
	place := filepath.Join(t.TempDir(), "data")
	noError(t, os.Symlink(moved.Name(), place))
	root, err := os.OpenRoot(place)
	noError(t, err)
	t.Cleanup(func() { noError(t, root.Close()) })
	found := look(t, root, Folder{BothWays: []string{Everything}})
	if !slices.Equal(found.Links, []string{Everything}) || len(found.Files) > 0 {
		t.Errorf("got %+v", found)
	}
}

func TestATooLargeFileStaysWhereItIs(t *testing.T) {
	root := openFolder(t)
	for name, size := range map[string]int64{
		".env": MaxFileBytes + 1, "keys/one": MaxOneWayBytes + 1, "notes/a.md": MaxFileBytes + 1,
	} {
		put(t, root, name, "")
		noError(t, os.Truncate(filepath.Join(root.Name(), name), size))
	}
	found := look(t, root, app)
	expectFiles(t, found, ".env")
	if got := slices.Sorted(maps.Keys(found.LeftOut)); !slices.Equal(got, []string{"keys/one", "notes/a.md"}) {
		t.Errorf("left out: %v", found.LeftOut)
	}
}

// macOS finds a key under every spelling of its name. Two names for one file are the same case, and
// they also exist where upper and lower case are told apart.
func TestAKeyIsNotSharedUnderAnotherName(t *testing.T) {
	root := openFolder(t)
	put(t, root, "notes/Secret.md", "key")
	put(t, root, "notes/a.md", "a")
	noError(t, root.Link("notes/Secret.md", "notes/other.md"))
	found := look(t, root, Folder{ToServer: []string{"notes/Secret.md"}, BothWays: []string{"notes"}})
	expectFiles(t, found, "notes/Secret.md", "notes/a.md")
	if reason := found.LeftOut["notes/other.md"]; !strings.Contains(reason, "the same file") {
		t.Errorf("got %v", found.LeftOut)
	}
}

func TestAStrangeNameIsLeftOutAndShownSafely(t *testing.T) {
	root := openFolder(t)
	put(t, root, "notes/a\x1b[31m.md", "")
	put(t, root, "notes/b\n/deep/c.md", "")
	put(t, root, "notes/good.md", "")
	found := look(t, root, app)
	expectFiles(t, found, "notes/good.md")
	if got := slices.Sorted(maps.Keys(found.LeftOut)); !slices.Equal(got, []string{`"notes/a\x1b[31m.md"`, `"notes/b\n"`}) {
		t.Errorf("left out: %q", got)
	}
}

func TestAFileThatIsJustBeingWrittenHasNoFingerprint(t *testing.T) {
	root := openFolder(t)
	put(t, root, "notes/a.md", "a")
	put(t, root, "notes/b.md", "b")
	now := time.Now()
	noError(t, root.Chtimes("notes/a.md", now, now))
	noError(t, root.Chtimes("notes/b.md", now, now.Add(time.Hour)))
	found := look(t, root, app)
	if contents, isThere := found.Files["notes/a.md"]; !isThere || contents != "" {
		t.Errorf("got %v", found.Files)
	}
	// A date in the future would otherwise keep a file waiting until then.
	if found.Files["notes/b.md"] != *printOf("b") {
		t.Errorf("got %v", found.Files)
	}
}

func TestOnlyChangedFilesAreReadAgain(t *testing.T) {
	root := openFolder(t)
	put(t, root, "notes/a.md", "old")
	put(t, root, "notes/b.md", "b")
	watch := new(Watch)
	_, err := watch.Look(root, app)
	noError(t, err)
	remembered := watch.known["notes/b.md"]
	remembered.fingerprint = "remembered"
	watch.known["notes/b.md"] = remembered
	// The size and the date are the same as before. Only the system knows that it changed.
	put(t, root, "notes/a.md", "new")
	found, err := watch.Look(root, app)
	noError(t, err)
	if found.Files["notes/a.md"] != *printOf("new") || found.Files["notes/b.md"] != "remembered" {
		t.Errorf("got %v", found.Files)
	}
	noError(t, root.Remove("notes/b.md"))
	_, err = watch.Look(root, app)
	noError(t, err)
	if _, isKnown := watch.known["notes/b.md"]; isKnown {
		t.Error("a deleted file is still remembered")
	}
}

func TestAFolderThatCanNotBeReadIsAnError(t *testing.T) {
	root := openFolder(t)
	put(t, root, "notes/deep/a.md", "a")
	noError(t, root.Chmod("notes/deep", 0))
	t.Cleanup(func() { noError(t, root.Chmod("notes/deep", 0o700)) })
	if found, err := new(Watch).Look(root, app); !errors.Is(err, fs.ErrPermission) {
		t.Errorf("got %v, %v", found, err)
	}
}

func TestTooManyFilesAreAnError(t *testing.T) {
	root := openFolder(t)
	noError(t, root.Mkdir("notes", 0o700))
	for number := range MaxFiles {
		noError(t, root.WriteFile("notes/"+strconv.Itoa(number), nil, 0o600))
	}
	if found := look(t, root, app); len(found.Files) != MaxFiles {
		t.Errorf("found %d", len(found.Files))
	}
	put(t, root, "notes/one-more", "")
	if _, err := new(Watch).Look(root, app); err == nil {
		t.Error("it took them all")
	}
}
