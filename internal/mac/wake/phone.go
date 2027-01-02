package wake

import (
	"encoding/json/jsontext"
	"encoding/json/v2"
	"errors"
	"fmt"
	"io/fs"
	"os"
	"path/filepath"
	"slices"

	"github.com/dobosmarton/sleipnr/internal/mac/private"
)

// The shortcut reads it under this name.
const listName = "sleipnr-servers.json"

// PhoneList is the folder with the list of servers that the iPhone wakes. iCloud brings it there. What
// it has about a server can only start that one.
type PhoneList string

// PhoneListOf is the folder that the Shortcuts app has in iCloud. Home is yours on this Mac.
func PhoneListOf(home string) PhoneList {
	return PhoneList(filepath.Join(home, "Library/Mobile Documents/iCloud~is~workflow~my~workflows/Documents"))
}

// The names are those that the shortcut looks for.
type phoneEntry struct {
	Name    string `json:"name"`
	Address string `json:"address"`
	Secret  string `json:"secret"`
}

type phoneEntries struct {
	Servers []phoneEntry `json:"servers"`
}

func (p PhoneList) path() string { return filepath.Join(string(p), listName) }

func (p PhoneList) read() ([]phoneEntry, error) {
	text, err := os.ReadFile(p.path())
	if errors.Is(err, fs.ErrNotExist) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	var list phoneEntries
	if json.Unmarshal(text, &list) != nil { // the reason could have a secret
		return nil, fmt.Errorf("%s has something else than a list of servers", p.path())
	}
	return list.Servers, nil
}

func (p PhoneList) has(server string) (bool, error) {
	servers, err := p.read()
	return slices.ContainsFunc(servers, isAbout(server)), err
}

// holds is whether the iPhone can wake this server with what the list has now.
func (p PhoneList) holds(server string, access access) (bool, error) {
	servers, err := p.read()
	return slices.Contains(servers, entryOf(server, access)), err
}

func isAbout(server string) func(phoneEntry) bool {
	return func(one phoneEntry) bool { return one.Name == server }
}

func entryOf(server string, access access) phoneEntry {
	return phoneEntry{server, access.Address, access.Secret}
}

// save replaces what the list has about this server.
func (p PhoneList) save(server string, access access) error {
	if details, err := os.Stat(string(p)); err != nil || !details.IsDir() {
		return errors.New("iCloud has no folder for Shortcuts on this Mac, so turn on iCloud Drive, " +
			"open the Shortcuts app once, and try again")
	}
	servers, err := p.read()
	if err != nil {
		return err
	}
	return p.write(append(slices.DeleteFunc(servers, isAbout(server)), entryOf(server, access)))
}

// remove leaves the other servers in the list.
func (p PhoneList) remove(server string) error {
	servers, err := p.read()
	if err != nil || !slices.ContainsFunc(servers, isAbout(server)) {
		return err
	}
	return p.write(slices.DeleteFunc(servers, isAbout(server)))
}

func (p PhoneList) write(servers []phoneEntry) error {
	text, err := json.Marshal(phoneEntries{servers}, jsontext.WithIndent("  "))
	if err != nil {
		return errors.New("this list can't be saved")
	}
	return private.Replace(p.path(), text)
}
