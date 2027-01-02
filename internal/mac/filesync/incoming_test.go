package filesync

import (
	"os"
	"testing"

	"github.com/dobosmarton/sleipnr/internal/sharing"
)

var (
	someShared = shared{ToServer: []string{".env", "notes/Keys"}, BothWays: []string{"list", "notes"}}
	someKnown  = []string{"notes/a.md", "notes/data.json"}
)

func TestDataLikeWhatIsHereMayCome(t *testing.T) {
	for _, name := range []string{"list", "notes/a.md", "notes/new.md", "notes/deep/er/new.JSON"} {
		if problem := problemWithName(name, someShared, someKnown); problem != "" {
			t.Errorf("%q: %s", name, problem)
		}
	}
}

func TestAnythingElseStaysThere(t *testing.T) {
	for name, expected := range map[string]string{
		".env":                       isWrongWay,
		"other":                      isWrongWay,
		"notes/Keys/a.md":            isWrongWay,
		"notes/../../.zshrc":         isWrongWay,
		"/etc/hosts":                 isWrongWay,
		"notes//a.md":                isWrongWay,
		"notes/a\n.md":               isWrongWay,
		"notes/\u202egpj.md":         isWrongWay, // turns the rest of the name around
		"notes/.vscode/tasks.json":   isWrongWay,
		"notes/keys/a.md":            isLikeAnotherName, // the folder of the keys, for macOS
		"notes/KEYS":                 isLikeAnotherName,
		"notes/run.command":          isAnotherKind,
		"notes/Makefile":             isAnotherKind,
		"notes/a.md.app/Contents/go": isAnotherKind,
	} {
		if problem := problemWithName(name, someShared, someKnown); problem != expected {
			t.Errorf("%q: got %q", name, problem)
		}
	}
}

func TestAnEmptyFolderTakesNothingNew(t *testing.T) {
	if problem := problemWithName("notes/a.md", someShared, []string{"list"}); problem != isAnotherKind {
		t.Errorf("got %q", problem)
	}
}

func TestProgramsAreRecognized(t *testing.T) {
	for _, contents := range []string{"#!/bin/sh", "\x7fELF\x02", "\xcf\xfa\xed\xfe", "\xca\xfe\xba\xbe\x00", "MZ\x90"} {
		if !looksLikeAProgram([]byte(contents)) {
			t.Errorf("%q passed", contents)
		}
	}
	for _, contents := range []string{"", "#", "# Notes", " #!/bin/sh"} {
		if looksLikeAProgram([]byte(contents)) {
			t.Errorf("%q is taken for one", contents)
		}
	}
}

func TestThePlaceOfAFileMustBeFree(t *testing.T) {
	mac := side{t, t.TempDir()}
	mac.write("notes/a.md", "")
	mac.write("notes/deep/b.md", "")
	noError(t, os.Symlink(t.TempDir(), mac.path("notes/link")))
	root, err := os.OpenRoot(mac.folder)
	noError(t, err)
	t.Cleanup(func() { noError(t, root.Close()) })
	for name, expected := range map[string]string{
		"notes/new.md":      "",
		"new/deep/new.md":   "",
		"notes/a.md":        "",
		"notes":             isFileAndFolder,
		"notes/deep":        isFileAndFolder,
		"notes/a.md/new.md": isFileAndFolder,
		"notes/link":        isBehindLink,
		"notes/link/new.md": isBehindLink,
	} {
		if problem, err := problemWithPlace(root, name, someShared); err != nil || problem != expected {
			t.Errorf("%q: got %q, %v", name, problem, err)
		}
	}
}

// Otherwise an agent could write over a file here, by giving it a name that only looks new.
func TestNamesThatAreTheSameToThisMacStayApart(t *testing.T) {
	mac := side{t, t.TempDir()}
	mac.write("notes/a.md", "mine")
	mac.write("notes/Ö.md", "mine")
	if _, err := os.Stat(mac.path("NOTES")); err != nil {
		t.Skip("this disk tells upper and lower case apart")
	}
	root, err := os.OpenRoot(mac.folder)
	noError(t, err)
	t.Cleanup(func() { noError(t, root.Close()) })
	for _, name := range []string{"notes/A.md", "Notes/new.md", "notes/O\u0308.md", "notes/ö.md"} {
		if problem, err := problemWithPlace(root, name, someShared); err != nil || problem != isLikeAnotherName {
			t.Errorf("%q: got %q, %v", name, problem, err)
		}
	}
	// Your own list may spell it in another way than the folder itself.
	spelledLikeTheList := shared{BothWays: []string{"NOTES"}}
	if problem, err := problemWithPlace(root, "NOTES/new.md", spelledLikeTheList); err != nil || problem != "" {
		t.Errorf("got %q, %v", problem, err)
	}
}

// Whatever a server names, it lands inside of the folder, and is no key and no setting.
func FuzzWhatMayComeStaysInItsFolder(f *testing.F) {
	for _, name := range []string{"notes/new.md", "notes/KEYS/a.md", "notes/../x", "notes/.x", "notes/a.md/b", "list", "\xff"} {
		f.Add(name)
	}
	f.Fuzz(func(t *testing.T, name string) {
		if problemWithName(name, someShared, someKnown) != "" {
			return
		}
		mac := side{t, t.TempDir()}
		root, err := os.OpenRoot(mac.folder)
		noError(t, err)
		defer func() { noError(t, root.Close()) }()
		isDone, err := sharing.Write(root, name, sharing.File{}, nil)
		if err != nil || !isDone {
			return // such as a name that is too long
		}
		mac.expect(name, "")
		if sharing.IsHidden(name) || sharing.IsPartOf(name, someShared.ToServer) {
			t.Errorf("%q came in", name)
		}
	})
}
