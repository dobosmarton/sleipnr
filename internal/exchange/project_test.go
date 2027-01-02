package exchange

import (
	"encoding/json/v2"
	"maps"
	"os"
	"os/exec"
	"path/filepath"
	"slices"
	"strings"
	"testing"

	"github.com/dobosmarton/sleipnr/internal/wire"
)

func look(t *testing.T, home string) map[string]wire.Folder {
	t.Helper()
	answer, err := ask(home, `{"do":"look"}`+"\n")
	noError(t, err)
	var found wire.Looked
	noError(t, json.Unmarshal([]byte(answer), &found))
	return found.Folders
}

func TestOnlyFoldersWithTheirCodeAreThere(t *testing.T) {
	home := home(t, `{"app": {"to_server": [".env"], "both_ways": ["notes"]},
		"later": {"to_server": [".env"], "both_ways": []}, "file": {"to_server": [".env"], "both_ways": []},
		"plain": {"to_server": [".env"], "both_ways": []}, "linked": {"to_server": [".env"], "both_ways": []},
		"data": {"to_server": [], "both_ways": ["."]}}`)
	write(t, filepath.Join(home, "work/file"), "")
	write(t, filepath.Join(home, "work/plain/.git"), "gitdir: elsewhere")
	noError(t, os.Mkdir(filepath.Join(home, "work/linked"), 0o700))
	noError(t, os.Symlink("../app/.git", filepath.Join(home, "work/linked/.git")))
	found := look(t, home)
	if names := slices.Sorted(maps.Keys(found)); !slices.Equal(names, []string{"app", "data"}) {
		t.Errorf("got %q", names)
	}
	if files := found["app"].Files; len(files) != 2 {
		t.Errorf("got %v", files)
	}
	// A folder that is shared as a whole needs no repository, so it is made here.
	if folder, err := os.Stat(filepath.Join(home, "work/data")); err != nil || folder.Mode().Perm() != 0o700 {
		t.Errorf("got %v", err)
	}
}

func TestANewFolderHasAnotherID(t *testing.T) {
	home := home(t, `{"app": {"to_server": [".env"], "both_ways": []}, "data": {"to_server": [], "both_ways": ["."]}}`)
	first, again := look(t, home), look(t, home)
	for _, name := range []string{"app", "data"} {
		if id := first[name].ID; id == "" || len(id) > 64 || again[name].ID != id {
			t.Errorf("%s: got %q and %q", name, id, again[name].ID)
		}
		noError(t, os.RemoveAll(filepath.Join(home, "work", name)))
	}
	noError(t, os.MkdirAll(filepath.Join(home, "work/app/.git"), 0o700))
	after := look(t, home)
	if after["app"].ID == first["app"].ID || after["data"].ID == first["data"].ID || after["app"].ID == after["data"].ID {
		t.Errorf("got %v after %v", after, first)
	}
	if len(after["data"].Files) > 0 {
		t.Errorf("the note is among the files: %v", after["data"].Files)
	}
}

func git(t *testing.T, folder string, arguments ...string) string {
	t.Helper()
	command := exec.Command("git", append([]string{"-C", folder}, arguments...)...)
	command.Env = append(os.Environ(), "GIT_CONFIG_GLOBAL=/dev/null", "GIT_CONFIG_SYSTEM=/dev/null")
	output, err := command.CombinedOutput()
	if err != nil {
		t.Fatalf("git %q: %v\n%s", arguments, err, output)
	}
	return strings.TrimSpace(string(output))
}

func TestGitIgnoresExactlyTheseFiles(t *testing.T) {
	names := []string{"a b*.md", "[x].md", "what?.md", `back\slash`, "#a", "!b", ".env"}
	app := t.TempDir()
	git(t, app, "init", "--quiet")
	for _, name := range append(names, "another.md", "deep/.env", "what1.md") {
		write(t, filepath.Join(app, name), "")
	}
	root, err := os.OpenRoot(app)
	noError(t, err)
	t.Cleanup(func() { noError(t, root.Close()) })
	for range 2 {
		noError(t, hideFromGit(root, names))
	}
	if status := git(t, app, "status", "--porcelain"); status != "?? another.md\n?? deep/\n?? what1.md" {
		t.Errorf("Git sees %q", status)
	}
	rules, err := root.ReadFile(".git/info/exclude")
	noError(t, err)
	if count := strings.Count(string(rules), "\n/"); count != len(names) {
		t.Errorf("there are %d rules", count)
	}
}

func TestTheRulesOfTheProjectStay(t *testing.T) {
	for before, after := range map[string]string{
		"":              "/.env\n/notes\n",
		"/notes\n":      "/notes\n/.env\n",
		"mine":          "mine\n/.env\n/notes\n",
		"mine\n/.env2":  "mine\n/.env2\n/.env\n/notes\n",
		"/.env\n/notes": "/.env\n/notes",
	} {
		home := home(t, appOnly)
		rules := filepath.Join(home, "work/app/.git/info/exclude")
		if before != "" {
			write(t, rules, before)
		}
		look(t, home)
		expectContents(t, rules, after)
	}
}
