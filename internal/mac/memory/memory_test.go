package memory

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func noError(t *testing.T, err error) {
	t.Helper()
	if err != nil {
		t.Fatal(err)
	}
}

func TestItRemembersTheLastSync(t *testing.T) {
	store := In(filepath.Join(t.TempDir(), "deep/app"))
	if memory, err := store.Recall(); err != nil || !memory.Equal(Memory{}) {
		t.Errorf("before the first one: %v, %v", memory, err)
	}
	last := Memory{
		FolderID: "1", Files: map[string]string{".env": "a"}, Refused: map[string]string{"run": "it is a program"},
		Programs: []string{"b"}, StandIns: []string{".env"},
	}
	noError(t, store.Remember(last))
	if memory, err := store.Recall(); err != nil || !memory.Equal(last) {
		t.Errorf("got %v, %v", memory, err)
	}
	for name, mode := range map[string]os.FileMode{"last-sync.json": 0o600, "": 0o700 | os.ModeDir} {
		if details, err := os.Stat(filepath.Join(store.folder, name)); err != nil || details.Mode() != mode {
			t.Errorf("%q has %v, %v", name, details.Mode(), err)
		}
	}
}

// The file had no null so far, and older versions of this program read it too.
func TestNothingIsAnEmptyListInTheFile(t *testing.T) {
	store := In(t.TempDir())
	noError(t, store.Remember(Memory{}))
	text, err := os.ReadFile(store.path())
	expected := "{\n  \"folder_id\": \"\",\n  \"files\": {},\n  \"refused\": {},\n  \"programs\": [],\n  \"stand_ins\": []\n}\n"
	if err != nil || string(text) != expected {
		t.Errorf("got %s, %v", text, err)
	}
}

func TestStartingOverForgetsOnlyWhatBothSidesHad(t *testing.T) {
	store := In(filepath.Join(t.TempDir(), "app"))
	last := Memory{
		FolderID: "1", Files: map[string]string{".env": "a"}, Refused: map[string]string{"run": "it is a program"},
		Programs: []string{"b"}, StandIns: []string{".env"},
	}
	for _, test := range []struct {
		change func() error
		forget func(*Memory)
	}{
		{store.StartOver, func(memory *Memory) { memory.FolderID, memory.Files = "", nil }},
		{store.AllowFullKeys, func(memory *Memory) { memory.StandIns = nil }},
	} {
		noError(t, store.Remember(last))
		noError(t, test.change())
		expected := last
		test.forget(&expected)
		if memory, err := store.Recall(); err != nil || !memory.Equal(expected) {
			t.Errorf("got %v, %v, expected %v", memory, err, expected)
		}
	}
}

// Without its memory, a sync would take every old file for a new one.
func TestADamagedMemoryIsAnError(t *testing.T) {
	store := In(t.TempDir())
	for _, text := range []string{"", "{", `{"file": {}}`} {
		noError(t, os.WriteFile(store.path(), []byte(text), 0o600))
		if memory, err := store.Recall(); err == nil || !strings.Contains(err.Error(), "not valid") {
			t.Errorf("%q: got %v, %v", text, memory, err)
		}
	}
}
