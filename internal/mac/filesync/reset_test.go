package filesync

import (
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/dobosmarton/sleipnr/internal/mac/config"
)

// The folder there is the same one as before, only with the files of yesterday.
func TestAnOlderDiskBringsNothingOlderBack(t *testing.T) {
	p := filled(t)
	for _, name := range []string{".env", "list.yaml"} {
		p.mac.write(name, "from today")
	}
	p.expectSync(5, 0)
	for _, name := range []string{".env", "list.yaml"} {
		p.server.write(name, "from yesterday")
	}
	noError(t, StartOver(t.Context(), p.files, "p1"))
	p.expectSync(5, 0)
	for _, name := range []string{".env", "list.yaml"} {
		p.mac.expect(name, "from today")
		p.server.expect(name, "from today")
	}
	p.expectOldVersions("list.yaml from yesterday")
}

func TestALimitedKeyStaysLimitedAfterAnOlderDisk(t *testing.T) {
	p := connected(t, app(t))
	p.mac.write(".env", "full")
	p.mac.write(".env.sleipnr", "limited")
	p.expectSync(1, 0)
	noError(t, StartOver(t.Context(), p.files, "p1"))
	p.mac.remove(".env.sleipnr")
	p.expectSync(0, 0, ".env")
	p.server.expect(".env", "limited")
}

func TestStartingOverIsForEveryFolderThatIsShared(t *testing.T) {
	one, two := app(t), app(t)
	two.Place = filepath.Join(filepath.Dir(two.Place), "other")
	p := connected(t, one)
	p.configure(one, two)
	noError(t, StartOver(t.Context(), p.files, "p1"))
	for _, folder := range []string{"app", "other"} {
		if _, err := os.Stat(filepath.Join(p.files.Memory("p1", folder), "last-sync.json")); err != nil {
			t.Error(err)
		}
	}
}

// The older disk must not come as long as this Mac still compares with the last sync.
func TestAFolderThatCanNotStartOverIsAProblem(t *testing.T) {
	p := filled(t)
	noError(t, os.WriteFile(filepath.Join(p.files.Memory("p1", "app"), "last-sync.json"), []byte("{"), 0o600))
	if err := StartOver(t.Context(), p.files, "p1"); err == nil || !strings.Contains(err.Error(), "not valid") {
		t.Errorf("got %v", err)
	}
}

// A misspelled name would otherwise look as if it had worked.
func TestOnlyWhatIsInTheConfigCanBeReset(t *testing.T) {
	p := connected(t, app(t))
	for expected, err := range map[string]error{
		"p1 has no folder other": AllowFullKeys(t.Context(), p.files, "p1", "other"),
		"p2 has no folder app":   AllowFullKeys(t.Context(), p.files, "p2", "app"),
		"no project p2":          StartOver(t.Context(), p.files, "p2"),
		"no such file":           StartOver(t.Context(), config.Files{Name: "dev2", Folder: p.files.Folder}, "p1"),
	} {
		if err == nil || !strings.Contains(err.Error(), expected) {
			t.Errorf("expected %q, got %v", expected, err)
		}
	}
}

// The wizard asks before it saves your first choice.
func TestAFolderThatSharesNothingYetCanHaveFullKeys(t *testing.T) {
	source := app(t)
	p := connected(t, source)
	p.configure(config.Source{Place: source.Place})
	noError(t, AllowFullKeys(t.Context(), p.files, "p1", "app"))
}
