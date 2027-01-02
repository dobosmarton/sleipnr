package filesync

import (
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"

	"github.com/dobosmarton/sleipnr/internal/mac/config"
)

func TestEachProjectHasItsOwnProgramThatFindsTailscale(t *testing.T) {
	folder := t.TempDir()
	for name, contents := range map[string]string{"tailscale": "#!/bin/sh\nexit 1\n", "sleipnr": "one"} {
		noError(t, os.WriteFile(filepath.Join(folder, name), []byte(contents), 0o700))
	}
	t.Setenv("PATH", folder+":/usr/bin:/bin")
	self := filepath.Join(folder, "sleipnr")
	files := config.Files{Name: "dev1", Folder: "private"}
	one, err := InBackground(files, "p1", self)
	noError(t, err)
	two, err := InBackground(files, "p2", self)
	noError(t, err)
	if one.Label == two.Label {
		t.Errorf("both are %s", one.Label)
	}
	// macOS starts it somewhere else, so a way from here would lead nowhere.
	if path := one.Command[3]; !filepath.IsAbs(path) || !strings.HasSuffix(path, "/private/dev1.json") {
		t.Errorf("it reads %s", path)
	}
	if !slices.Equal(one.Command[:3], []string{self, "files", "watch"}) || one.Command[4] != "p1" {
		t.Errorf("it runs %q", one.Command)
	}
	if path := one.Environment["PATH"]; path != folder+":"+systemFolders {
		t.Errorf("it looks in %s", path)
	}
	noError(t, os.WriteFile(self, []byte("two"), 0o700))
	newer, err := InBackground(files, "p1", self)
	noError(t, err)
	if newer.Environment["SLEIPNR_CODE"] == one.Environment["SLEIPNR_CODE"] {
		t.Error("a program with older code looks like the newest")
	}
}
