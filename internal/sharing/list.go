// Package sharing is about the files that a project shares between the Mac of its owner and the
// server: which ones these are, and how they are read and written.
package sharing

import (
	"encoding/json/v2"
	"errors"
	"fmt"
	"io/fs"
	"os"
	"slices"
)

// List has what each folder in the project's work shares. share.sh saves it, and only the admin
// can change it.
type List map[string]Folder

// Folder says what one folder shares. Each name is a file or a folder, by its way from there.
type Folder struct {
	ToServer []string `json:"to_server"`
	BothWays []string `json:"both_ways"`
}

// Names are those of both kinds.
func (f Folder) Names() []string { return slices.Concat(f.ToServer, f.BothWays) }

// ReadList is empty if the project shares nothing.
func ReadList(path string) (List, error) {
	text, err := os.ReadFile(path) //nolint:forbidigo // no agent can change what is there
	if errors.Is(err, fs.ErrNotExist) {
		return List{}, nil
	}
	if err != nil {
		return nil, err
	}
	var list List
	if err := json.Unmarshal(text, &list); err != nil {
		return nil, fmt.Errorf("%s is damaged: %w", path, err)
	}
	for name, folder := range list {
		if folder.ToServer == nil || folder.BothWays == nil {
			return nil, fmt.Errorf("%s leaves out what %s shares", path, name)
		}
	}
	return list, nil
}
