package door

import (
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
)

// asGitSeesIt is without "sleipnr::", as Git gives it to BringGit.
func asGitSeesIt(t *testing.T, address string) string {
	t.Helper()
	root := t.TempDir()
	list, rules := filepath.Join(root, "repositories.json"), filepath.Join(root, "rules")
	if err := os.WriteFile(list, []byte(`{"me/app": "app", "me/app.js": "js"}`), 0o600); err != nil {
		t.Fatal(err)
	}
	file, err := os.Create(rules)
	if err != nil {
		t.Fatal(err)
	}
	if err := WriteRules(list, file); err != nil {
		t.Fatal(err)
	}
	if err := file.Close(); err != nil {
		t.Fatal(err)
	}
	command := exec.Command("git", "ls-remote", "--get-url", address)
	command.Dir = root
	command.Env = append(os.Environ(), "GIT_CONFIG_NOSYSTEM=1", "GIT_CONFIG_GLOBAL="+rules)
	said, err := command.Output()
	if err != nil {
		t.Fatal(err)
	}
	return strings.TrimPrefix(strings.TrimSpace(string(said)), "sleipnr::")
}

func TestEveryAddressOfAnOwnRepository(t *testing.T) {
	for address, expected := range map[string]string{
		"https://github.com/me/app.git":    "me/app",
		"https://github.com/me/app":        "me/app",
		"https://github.com/me/app/":       "me/app",
		"git@github.com:me/app.git":        "me/app",
		"ssh://git@github.com/me/app.git":  "me/app",
		"https://github.com/me/app.js.git": "me/app.js", // starts like the other one
	} {
		if found, isOwn := ownRepository(asGitSeesIt(t, address)); !isOwn || found != expected {
			t.Errorf("%s became %s, %v", address, found, isOwn)
		}
	}
}

func TestOthersThatOnlyStartTheSame(t *testing.T) {
	for _, name := range []string{"me/app-two.git", "me/application", "me/app/x"} {
		for _, start := range []string{"https://github.com/", "git@github.com:"} {
			seen := asGitSeesIt(t, start+name)
			if _, isOwn := ownRepository(seen); isOwn || onGitHub(seen) != "https://github.com/"+name {
				t.Errorf("%s%s became %s", start, name, seen)
			}
		}
	}
}

func TestAllOthersStayAsTheyAre(t *testing.T) {
	const address = "https://github.com/you/app.git"
	if seen := asGitSeesIt(t, address); seen != address {
		t.Errorf("got %s", seen)
	}
	if rules := rulesFor(nil); rules != "" {
		t.Errorf("got %s", rules)
	}
}
