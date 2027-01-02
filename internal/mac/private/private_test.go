package private

import (
	"os"
	"path/filepath"
	"testing"
)

func TestNobodyElseCanReadIt(t *testing.T) {
	folder := t.TempDir()
	path := filepath.Join(folder, "list.json")
	// What an older program may have left there, open for everybody.
	for _, name := range []string{"list.json", ".list.json.new"} {
		if err := os.WriteFile(filepath.Join(folder, name), []byte("something longer"), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	if err := Replace(path, []byte("secret")); err != nil {
		t.Fatal(err)
	}
	details, err := os.Stat(path)
	if err != nil || details.Mode() != Mode {
		t.Errorf("got %v, %v", details, err)
	}
	if text, err := os.ReadFile(path); err != nil || string(text) != "secret" {
		t.Errorf("got %q, %v", text, err)
	}
	if left, err := os.ReadDir(folder); err != nil || len(left) != 1 {
		t.Errorf("got %v, %v", left, err)
	}
}

func TestAFailureLeavesNoSecretBehind(t *testing.T) {
	folder := t.TempDir()
	path := filepath.Join(folder, "list.json")
	if err := os.Mkdir(path, 0o700); err != nil { // a folder can't be replaced
		t.Fatal(err)
	}
	if err := Replace(path, []byte("secret")); err == nil {
		t.Error("it replaced a folder")
	}
	if left, err := os.ReadDir(folder); err != nil || len(left) != 1 {
		t.Errorf("got %v, %v", left, err)
	}
}
