package wake

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestTheListHasEachServerOnce(t *testing.T) {
	list := PhoneList(t.TempDir())
	for _, one := range []phoneEntry{{"dev1", madeUpAddress, "old"}, {"dev2", madeUpAddress, "two"}, {"dev1", madeUpAddress, "new"}} {
		if err := list.save(one.Name, access{one.Secret, one.Address}); err != nil {
			t.Fatal(err)
		}
	}
	text, err := os.ReadFile(list.path())
	expected := `{
  "servers": [
    {
      "name": "dev2",
      "address": "` + madeUpAddress + `",
      "secret": "two"
    },
    {
      "name": "dev1",
      "address": "` + madeUpAddress + `",
      "secret": "new"
    }
  ]
}`
	if err != nil || string(text) != expected {
		t.Errorf("got %s, %v", text, err)
	}
	for server, expected := range map[string]bool{"dev1": true, "dev2": true, "dev3": false} {
		if isListed, err := list.has(server); err != nil || isListed != expected {
			t.Errorf("%s: got %t, %v", server, isListed, err)
		}
	}
}

func TestOnlyThisServerLeavesTheList(t *testing.T) {
	list := PhoneList(t.TempDir())
	for _, server := range []string{"dev1", "dev2"} {
		if err := list.save(server, access{server, madeUpAddress}); err != nil {
			t.Fatal(err)
		}
	}
	for range 2 { // the second time, it is gone already
		if err := list.remove("dev1"); err != nil {
			t.Fatal(err)
		}
		if servers, err := list.read(); err != nil || len(servers) != 1 || servers[0].Name != "dev2" {
			t.Errorf("got %v, %v", servers, err)
		}
	}
}

func TestWithoutICloudItSaysWhatToDo(t *testing.T) {
	list := PhoneList(filepath.Join(t.TempDir(), "missing"))
	if err := list.save("dev1", access{"one", madeUpAddress}); err == nil || !strings.Contains(err.Error(), "turn on iCloud Drive") {
		t.Errorf("got %v", err)
	}
}

func TestAListThatItCanNotReadStays(t *testing.T) {
	list := PhoneList(t.TempDir())
	const text = `{"servers": [{"secret": "one"`
	if err := os.WriteFile(list.path(), []byte(text), 0o600); err != nil {
		t.Fatal(err)
	}
	if err := list.save("dev1", access{"two", madeUpAddress}); err == nil || strings.Contains(err.Error(), "one") {
		t.Errorf("got %v", err)
	}
	if left, err := os.ReadFile(list.path()); err != nil || string(left) != text {
		t.Errorf("got %s, %v", left, err)
	}
}
