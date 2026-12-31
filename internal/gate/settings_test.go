package gate

import (
	"encoding/json/v2"
	"maps"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestEachRepositoryHasItsOwnKey(t *testing.T) {
	s := newSettings(t, "x")
	for repository, expected := range map[string]string{"me/app": madeUp, "me/new": ""} {
		if key, err := s.keyOf(repository); err != nil || key != expected {
			t.Errorf("%s has %q, %v", repository, key, err)
		}
	}
}

func TestAnEmptyFileIsNoKey(t *testing.T) {
	s := newSettings(t, "x")
	write(t, filepath.Join(s.Keys, "me@app"), "\n")
	if key, err := s.keyOf("me/app"); err != nil || key != "" {
		t.Errorf("got %q, %v", key, err)
	}
}

func TestADamagedKeyIsRefusedWithoutShowingIt(t *testing.T) {
	s := newSettings(t, "x")
	for _, key := range []string{"made-up\nmade-up", "made up", "made-up\xff", "made-up\x00"} {
		write(t, filepath.Join(s.Keys, "me@app"), key)
		_, err := s.keyOf("me/app")
		expectError(t, err, "The key for me/app is damaged.")
		if strings.Contains(err.Error(), "made") {
			t.Errorf("it shows the key: %v", err)
		}
	}
}

func TestAProjectCanHaveNoRepository(t *testing.T) {
	s := newSettings(t, "x")
	noError(t, os.Remove(s.Repositories))
	s, err := readSettings(filepath.Join(filepath.Dir(s.Repositories), "settings.json"))
	noError(t, err)
	expectError(t, s.refuseOthers("me/app"), "It has: none")
}

func TestOnlyTheRepositoriesOfTheProject(t *testing.T) {
	s := newSettings(t, "x")
	noError(t, s.refuseOthers("me/app"))
	for _, name := range []string{"me/other", "me/app.git", "", "../me/app", "Me/App"} {
		expectError(t, s.refuseOthers(name), "It has: me/app, me/new.")
	}
}

func TestDamagedSettingsStopEverything(t *testing.T) {
	path := filepath.Join(t.TempDir(), "settings.json")
	for _, text := range []string{"", "{", "[]"} {
		write(t, path, text)
		if _, err := readSettings(path); err == nil {
			t.Errorf("%q passed", text)
		}
	}
}

func TestEverySettingHasToBeThere(t *testing.T) {
	path := writeSettings(t, t.TempDir(), "x", "x")
	var complete anything
	noError(t, readJSON(path, &complete))
	for name := range complete {
		partly := maps.Clone(complete)
		delete(partly, name)
		text, err := json.Marshal(partly)
		noError(t, err)
		write(t, path, string(text))
		if _, err := readSettings(path); err == nil {
			t.Errorf("it doesn't miss %s", name)
		}
	}
}
