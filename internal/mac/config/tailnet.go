package config

import (
	"cmp"
	"encoding/json/jsontext"
	"encoding/json/v2"
	"errors"
	"fmt"
	"maps"
	"net/netip"
	"path/filepath"
	"slices"
	"strings"

	"github.com/dobosmarton/sleipnr/internal/mac/private"
)

var tailscaleAddresses = netip.MustParsePrefix("100.64.0.0/10")

// Tailnet is what the config says about the network around the server.
type Tailnet struct {
	// Keychain is the name that the key for Tailscale has there.
	Keychain string `json:"keychain"`
	Login    string `json:"login"`
	Mac      string `json:"mac"`
	Phone    string `json:"phone"`
	// Projects have their addresses. One is empty until its Rex is on the tailnet.
	Projects map[string]string `json:"projects"`
	// TestedFileAccounts are projects whose file account passed the tests in door_test.py. Only then
	// may this Mac use it without your confirmation.
	TestedFileAccounts []string `json:"tested_file_accounts"`
}

// FileAccount is the account of a project that can only exchange shared files.
func FileAccount(project string) string { return project + "-files" }

// TailnetPath is where this config is.
func (f Files) TailnetPath() string { return filepath.Join(f.Folder, f.Name+".tailnet.json") }

// Tailnet reads the config again each time, because the wizard changes it in between.
func (f Files) Tailnet() (Tailnet, error) { return readValid[Tailnet](f.TailnetPath()) }

// SaveTailnet replaces the config, but never with one that it could not read again.
func (f Files) SaveTailnet(config Tailnet) error {
	if err := config.check(); err != nil {
		return err
	}
	text, err := json.Marshal(config, jsontext.WithIndent("  "), json.Deterministic(true))
	if err != nil {
		return err
	}
	return private.Replace(f.TailnetPath(), append(text, '\n'))
}

// ProjectNames are in the order of their numbers.
func (t Tailnet) ProjectNames() []string {
	return slices.SortedFunc(maps.Keys(t.Projects), func(one, other string) int {
		return cmp.Or(cmp.Compare(len(one), len(other)), strings.Compare(one, other))
	})
}

func (t Tailnet) check() error {
	switch {
	case t.Keychain == "":
		return errors.New("it has no keychain")
	case t.Login == "":
		return errors.New("it has no login")
	case t.Projects == nil:
		return errors.New("it has no projects")
	}
	for _, name := range slices.Concat(t.ProjectNames(), t.TestedFileAccounts) {
		if !projectName.MatchString(name) {
			return fmt.Errorf("%q is no name of a project", name)
		}
	}
	return t.checkAddresses()
}

func (t Tailnet) checkAddresses() error {
	used := []string{t.Mac, t.Phone}
	for _, name := range t.ProjectNames() {
		if address := t.Projects[name]; address != "" {
			used = append(used, address)
		}
	}
	for number, text := range used {
		if address, err := netip.ParseAddr(text); err != nil || !tailscaleAddresses.Contains(address) {
			return fmt.Errorf("%q is not a Tailscale address", text)
		}
		if slices.Contains(used[:number], text) {
			return fmt.Errorf("two devices have the same address %s", text)
		}
	}
	return nil
}
