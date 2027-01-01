package gate

import (
	"crypto/sha1"
	"crypto/sha256"
	"errors"
	"fmt"
	"io/fs"
	"os"
	"path/filepath"
	"slices"
	"testing"

	"github.com/dobosmarton/sleipnr/internal/sharing"
)

var lists = shared{"app": {".env", "keys"}}

func pushed(contents, path string) newFile {
	text := fmt.Sprintf("blob %d\x00%s", len(contents), contents)
	return newFile{fmt.Sprintf("%x", sha1.Sum([]byte(text))), int64(len(contents)), path}
}

func pushedWithLongID(contents, path string) newFile {
	text := fmt.Sprintf("blob %d\x00%s", len(contents), contents)
	return newFile{fmt.Sprintf("%x", sha256.Sum256([]byte(text))), int64(len(contents)), path}
}

func newWork(t *testing.T) string {
	t.Helper()
	work := t.TempDir()
	write(t, filepath.Join(work, "app/.env"), "KEY=1")
	write(t, filepath.Join(work, "app/keys/deep/one"), "first")
	write(t, filepath.Join(work, "app/public.txt"), "known")
	return work
}

func expectCopies(t *testing.T, work string, lists shared, files []newFile, expected ...string) {
	t.Helper()
	found, err := copiesAmong(files, work, lists)
	noError(t, err)
	slices.Sort(found)
	if !slices.Equal(found, expected) {
		t.Errorf("got %q instead of %q", found, expected)
	}
}

func TestByNameAlsoInAFolder(t *testing.T) {
	paths := []string{".env", "keys/one", "keys.txt", "app/.env", ".env.example"}
	if found := privateAmong(paths, lists["app"]); !slices.Equal(found, []string{".env", "keys/one"}) {
		t.Errorf("got %q", found)
	}
	if found := privateAmong(paths, []string{sharing.Everything}); !slices.Equal(found, paths) {
		t.Errorf("got %q", found)
	}
	if found := privateAmong(paths, nil); len(found) > 0 {
		t.Errorf("got %q", found)
	}
}

func TestByContents(t *testing.T) {
	work := newWork(t)
	expectCopies(t, work, lists, []newFile{pushed("KEY=1", "a"), pushed("first", "b")}, "a", "b")
	expectCopies(t, work, lists, []newFile{pushedWithLongID("KEY=1", "a"), pushedWithLongID("first", "b")}, "a", "b")
	expectCopies(t, work, shared{"app": {sharing.Everything}}, []newFile{pushed("known", "a")}, "a")
}

func TestOtherFilesOfTheProjectAreNotPrivate(t *testing.T) {
	expectCopies(t, newWork(t), lists, []newFile{pushed("known", "a"), pushed("KEY=2", "b")})
}

func TestAnEmptyFileSaysNothing(t *testing.T) {
	work := newWork(t)
	write(t, filepath.Join(work, "app/keys/empty"), "")
	expectCopies(t, work, lists, []newFile{pushed("", "a")})
}

// The size of a link is the length of its address, so here it is the same as that of the file.
func TestALinkLeadsNowhere(t *testing.T) {
	work := newWork(t)
	write(t, filepath.Join(work, "app/a"), "four")
	noError(t, os.Symlink("../a", filepath.Join(work, "app/keys/link")))
	write(t, filepath.Join(work, "app/b"), "b")
	noError(t, os.Symlink("b", filepath.Join(work, "app/link")))
	expectCopies(t, work, shared{"app": {"keys", "link"}}, []newFile{pushed("four", "a"), pushed("b", "b")})
}

func TestASharedFileThatDoesNotExistYetIsFine(t *testing.T) {
	expectCopies(t, t.TempDir(), lists, []newFile{pushed("x", "a")})
	work := newWork(t)
	expectCopies(t, work, shared{"app": {"public.txt/below"}}, []newFile{pushed("x", "a")})
}

func TestAFolderThatCanNotBeReadStopsThePush(t *testing.T) {
	work := newWork(t)
	closed := filepath.Join(work, "app/keys/deep")
	noError(t, os.Chmod(closed, 0))
	t.Cleanup(func() { noError(t, os.Chmod(closed, 0o700)) })
	if _, err := copiesAmong([]newFile{pushed("x", "a")}, work, lists); !errors.Is(err, fs.ErrPermission) {
		t.Errorf("got %v", err)
	}
}

func TestTheListOfWhatIsShared(t *testing.T) {
	path := filepath.Join(t.TempDir(), "shared.json")
	if found, err := readShared(path); err != nil || len(found) != 0 {
		t.Errorf("without a list: got %v, %v", found, err)
	}
	write(t, path, `{"app": {"to_server": [".env"], "both_ways": ["notes"]}}`)
	if found, err := readShared(path); err != nil || !slices.Equal(found["app"], []string{".env", "notes"}) {
		t.Errorf("got %v, %v", found, err)
	}
	for _, damaged := range []string{"", `{"app": {}}`, `{"app": {"to_server": [".env"]}}`, `{"app": [".env"]}`} {
		write(t, path, damaged)
		if _, err := readShared(path); err == nil {
			t.Errorf("%q passed", damaged)
		}
	}
}
