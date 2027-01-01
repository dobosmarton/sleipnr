package sharing

import (
	"os"
	"path/filepath"
	"slices"
	"testing"
)

func noError(t *testing.T, err error) {
	t.Helper()
	if err != nil {
		t.Fatal(err)
	}
}

func TestWithoutAListNothingIsShared(t *testing.T) {
	if list, err := ReadList(filepath.Join(t.TempDir(), "none.json")); err != nil || len(list) != 0 {
		t.Errorf("got %v, %v", list, err)
	}
}

func TestTheListSaysWhatAFolderShares(t *testing.T) {
	path := filepath.Join(t.TempDir(), "list.json")
	noError(t, os.WriteFile(path, []byte(`{"app": {"to_server": [".env"], "both_ways": ["notes"]}}`), 0o600))
	list, err := ReadList(path)
	noError(t, err)
	if names := list["app"].Names(); len(list) != 1 || !slices.Equal(names, []string{".env", "notes"}) {
		t.Errorf("got %v", list)
	}
}

func TestADamagedListIsAnError(t *testing.T) {
	path := filepath.Join(t.TempDir(), "list.json")
	for _, damaged := range []string{"", "[]", `{"app": {}}`, `{"app": {"to_server": [".env"]}}`, `{"app": [".env"]}`} {
		noError(t, os.WriteFile(path, []byte(damaged), 0o600))
		if list, err := ReadList(path); err == nil {
			t.Errorf("%q became %v", damaged, list)
		}
	}
}

// The gatekeeper would otherwise let private files through.
func TestAListThatCanNotBeReadIsNotAnEmptyOne(t *testing.T) {
	if list, err := ReadList(t.TempDir()); err == nil {
		t.Errorf("got %v", list)
	}
}
