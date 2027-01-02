package config

import (
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"
)

func read(t *testing.T, text string) (Server, error) {
	t.Helper()
	path := filepath.Join(t.TempDir(), "dev1.json")
	if err := os.WriteFile(path, []byte(text), 0o600); err != nil {
		t.Fatal(err)
	}
	return FilesOf(path).Server()
}

func TestFilesAreNamedAfterTheServer(t *testing.T) {
	files := FilesOf("private/dev1.json")
	if files != (Files{"dev1", "private"}) || files.Memory("p1", "app") != "private/shared/dev1/p1/app" {
		t.Errorf("got %v and %s", files, files.Memory("p1", "app"))
	}
}

// What every config has.
const start = `{"name": "dev1", "region": "eu-north-1", "admin_profile": "admin", `

func TestEachProjectSharesItsOwn(t *testing.T) {
	server, err := read(t, start+`"disk_gib": 80, "projects": ["p1", "p2"], "sources": {"p1": [
		{"place": "/code/app", "private_files": [".env"], "without_key": true},
		{"place": "https://example.com/me/other.git"},
		{"place": "/data", "shared_files": ["."]}
	]}}`)
	if err != nil {
		t.Fatal(err)
	}
	for project, expected := range map[string][]string{"p1": {"/code/app", "/data"}, "p2": nil} {
		sources, err := server.Sharing(project)
		var places []string
		for _, source := range sources {
			places = append(places, source.Place)
		}
		if err != nil || !slices.Equal(places, expected) {
			t.Errorf("%s: got %q, %v", project, places, err)
		}
	}
	if _, err := server.Sharing("p3"); err == nil {
		t.Error("a project that isn't there shares something")
	}
}

func TestAConfigWithAMistakeIsRefused(t *testing.T) {
	source := func(text string) string { return start + `"projects": ["p1"], "sources": {"p1": [{` + text + `}]}}` }
	for text, reason := range map[string]string{
		`{`:                                "not valid",
		start + `"projects": ["-oProxy"]}`: "no name of a project",
		strings.Replace(start, "dev1", "dev1 -T /bin/sh", 1) + `"projects": ["p1"]}`:   "no name of a server",
		strings.Replace(start, "eu-north-1", "--debug", 1) + `"projects": ["p1"]}`:     "no region",
		strings.Replace(start, `"admin"`, `""`, 1) + `"projects": ["p1"]}`:             "no admin_profile",
		source(`"place": "/app", "private_file": [".env"]`):                            "private_file",
		source(`"place": "/app", "private_files": ["../.env"]`):                        "not a way",
		source(`"place": "/app", "copied_files": ["/etc/hosts"]`):                      "not a way",
		source(`"place": "/app", "private_files": ["."]`):                              "not a way",
		source(`"place": "/app", "shared_files": ["notes/.env"]`):                      "belongs in private_files",
		source(`"place": "/app", "shared_files": [".", "a"]`):                          "without other names",
		source(`"place": "/app", "private_files": [".env"], "shared_files": ["."]`):    "without other names",
		source(`"place": "git@example.com:me/app", "shared_files": ["."]`):             "without other names",
		source(`"place": "https://example.com/me/app.git", "private_files": [".env"]`): "need a folder",
	} {
		if server, err := read(t, text); err == nil || !strings.Contains(err.Error(), reason) {
			t.Errorf("%s\ngot %v, %v", text, server, err)
		}
	}
	if _, err := FilesOf(filepath.Join(t.TempDir(), "none.json")).Server(); err == nil {
		t.Error("there is no such file")
	}
}
