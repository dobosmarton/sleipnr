package memory

import (
	"os"
	"path/filepath"
	"testing"
	"time"
)

var now = time.Date(2027, 1, 2, 3, 4, 5, 6_000, time.Local)

func TestAnOldVersionIsKeptForItsOwner(t *testing.T) {
	store := In(t.TempDir())
	path, err := store.Keep("notes/deep/a.md", []byte("old"), now)
	if err != nil || path != filepath.Join(store.folder, "old versions/2027-01-02 03.04.05.000006/notes/deep/a.md") {
		t.Fatalf("got %s, %v", path, err)
	}
	if text, err := os.ReadFile(path); err != nil || string(text) != "old" {
		t.Errorf("got %q, %v", text, err)
	}
	for path, mode := range map[string]os.FileMode{path: 0o600, filepath.Dir(path): 0o700 | os.ModeDir} {
		if details, err := os.Stat(path); err != nil || details.Mode() != mode {
			t.Errorf("%s has %v, %v", path, details.Mode(), err)
		}
	}
	if path, err := store.Keep("../../last-sync.json", nil, now); err == nil {
		t.Errorf("it left its folder: %s", path)
	}
}

func TestThereIsOnlySoMuchRoom(t *testing.T) {
	store := In(t.TempDir())
	expect := func(expected bool) {
		t.Helper()
		if room, err := store.Room(); err != nil || (room > 0) != expected {
			t.Errorf("got %d, %v", room, err)
		}
	}
	expect(true)
	for number, hasRoomAfter := range []bool{true, false} {
		path, err := store.Keep("large", nil, now.Add(time.Duration(number)*time.Hour))
		noError(t, err)
		noError(t, os.Truncate(path, maxOldBytes/2))
		expect(hasRoomAfter)
	}
}

// The disk would otherwise be full long before the sizes say so.
func TestSmallFilesAndFoldersTakeUpRoomToo(t *testing.T) {
	store := In(t.TempDir())
	_, err := store.Keep("notes/deep/a.md", []byte("1"), now)
	noError(t, err)
	// The file, its two folders, the one of this moment, and the one of all versions.
	if room, err := store.Room(); err != nil || room != maxOldBytes-5*leastOnDisk {
		t.Errorf("got %d, %v", maxOldBytes-room, err)
	}
}

func TestOldVersionsAreForgottenAfterAMonth(t *testing.T) {
	store := In(t.TempDir())
	noError(t, store.ForgetOldVersions(now)) // there are none
	kept := map[string]bool{}
	for age, stays := range map[time.Duration]bool{0: true, keepFor: true, keepFor + time.Minute: false, 2 * keepFor: false} {
		path, err := store.Keep("a", nil, now.Add(-age))
		noError(t, err)
		kept[path] = stays
	}
	foreign := filepath.Join(store.oldVersions(), "something else")
	noError(t, os.Mkdir(foreign, 0o700))
	kept[foreign] = true
	noError(t, store.ForgetOldVersions(now))
	for path, stays := range kept {
		if _, err := os.Stat(path); (err == nil) != stays {
			t.Errorf("%s: %v", path, err)
		}
	}
}
