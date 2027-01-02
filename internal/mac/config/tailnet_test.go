package config

import (
	"maps"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

const example = "../../../infra/tailnet.example.json"

func readTailnet(t *testing.T, text string) (Tailnet, error) {
	t.Helper()
	files := Files{"dev1", t.TempDir()}
	if err := os.WriteFile(filepath.Join(files.Folder, "dev1.tailnet.json"), []byte(text), 0o600); err != nil {
		t.Fatal(err)
	}
	return files.Tailnet()
}

func TestTheExampleOfATailnetIsValid(t *testing.T) {
	text, err := os.ReadFile(example)
	if err != nil {
		t.Fatal(err)
	}
	config, err := readTailnet(t, string(text))
	if err != nil || !maps.Equal(config.Projects, map[string]string{"p1": "", "p2": ""}) {
		t.Errorf("got %v, %v", config, err)
	}
}

func TestAWrongTailnetIsRefused(t *testing.T) {
	text, err := os.ReadFile(example)
	if err != nil {
		t.Fatal(err)
	}
	for _, one := range []struct{ old, changed, reason string }{
		{"100.64.0.1", "192.168.1.5", "not a Tailscale address"},
		{"100.64.0.1", "100.200.0.1", "not a Tailscale address"},
		{"100.64.0.1", "::ffff:100.64.0.1", "not a Tailscale address"},
		{"100.64.0.1", "", "not a Tailscale address"},
		{"100.64.0.1", "100.64.0.2", "same address"},
		{`"p1": ""`, `"p1": "100.64.0.1"`, "same address"},
		{`"p1"`, `"my-client"`, "my-client"},
		{`"p1"`, `"p0"`, "p0"},
		{`"projects"`, `"tested_file_accounts": ["root"], "projects"`, "root"},
		{`"keychain"`, `"extra": 1, "keychain"`, "extra"},
		{"sleipnr-tailscale", "", "no keychain"},
		{"you@example.com", "", "no login"},
		{`{ "p1": "", "p2": "" }`, "null", "no projects"},
	} {
		if _, err := readTailnet(t, strings.Replace(string(text), one.old, one.changed, 1)); err == nil || !strings.Contains(err.Error(), one.reason) {
			t.Errorf("%s: got %v", one.changed, err)
		}
	}
}

func TestASavedTailnetIsTheSame(t *testing.T) {
	files := Files{"dev1", t.TempDir()}
	config := Tailnet{"test", "you@example.com", "100.64.0.1", "100.64.0.2", map[string]string{"p1": "100.64.0.3", "p2": ""}, []string{"p1"}}
	if err := files.SaveTailnet(config); err != nil {
		t.Fatal(err)
	}
	found, err := files.Tailnet()
	if err != nil || !maps.Equal(found.Projects, config.Projects) || found.Login != config.Login || found.TestedFileAccounts[0] != "p1" {
		t.Errorf("got %v, %v", found, err)
	}
	config.TestedFileAccounts = []string{"root"}
	if err := files.SaveTailnet(config); err == nil {
		t.Error("it saved a config that it can't read")
	}
}
