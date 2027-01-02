// Package memory is what this Mac remembers about the shared files of one project folder: what both
// sides had after the last sync, and older versions of what the server changed.
package memory

import (
	"encoding/json/jsontext"
	"encoding/json/v2"
	"errors"
	"fmt"
	"io/fs"
	"maps"
	"os"
	"path/filepath"
	"slices"
)

const (
	onlyOwner       = 0o600
	onlyOwnerFolder = 0o700
)

// Memory is about the last sync.
type Memory struct {
	// FolderID is that of the folder on the server.
	FolderID string `json:"folder_id"`
	// Files lead to the fingerprints of what both sides had.
	Files map[string]string `json:"files"`
	// Refused is what isn't synced, each with the reason. Most of it stays on the server.
	Refused map[string]string `json:"refused"`
	// Programs are fingerprints of files that turned out to be one, so they come only once.
	Programs []string `json:"programs"`
	// StandIns are keys of which the server has a limited one.
	StandIns []string `json:"stand_ins"`
}

// Equal takes nothing and an empty list for the same.
func (m Memory) Equal(other Memory) bool {
	return m.FolderID == other.FolderID && maps.Equal(m.Files, other.Files) && maps.Equal(m.Refused, other.Refused) &&
		slices.Equal(m.Programs, other.Programs) && slices.Equal(m.StandIns, other.StandIns)
}

// Store is a folder that only this Mac uses. Whoever changes something in it does it within
// [OneAtATime].
type Store struct{ folder string }

// In makes nothing yet, so a look leaves no trace.
func In(folder string) Store { return Store{folder} }

func (s Store) path() string { return filepath.Join(s.folder, "last-sync.json") }

// Recall is empty before the first sync.
func (s Store) Recall() (Memory, error) {
	text, err := os.ReadFile(s.path())
	if errors.Is(err, fs.ErrNotExist) {
		return Memory{}, nil
	}
	if err != nil {
		return Memory{}, err
	}
	var memory Memory
	if err := json.Unmarshal(text, &memory, json.RejectUnknownMembers(true)); err != nil {
		return Memory{}, fmt.Errorf("%s is not valid: %w", s.path(), err)
	}
	return memory, nil
}

// Remember replaces the file in one step.
func (s Store) Remember(memory Memory) error {
	if err := os.MkdirAll(s.folder, onlyOwnerFolder); err != nil {
		return err
	}
	text, err := json.Marshal(memory, jsontext.WithIndent("  "), json.Deterministic(true))
	if err != nil {
		return err
	}
	draft := filepath.Join(s.folder, ".last-sync.json.new")
	file, err := os.OpenFile(draft, newFile, onlyOwner)
	if err != nil {
		return err
	}
	if err := fill(file, append(text, '\n')); err != nil {
		return err
	}
	return os.Rename(draft, s.path())
}

const newFile = os.O_CREATE | os.O_TRUNC | os.O_WRONLY

// fill waits until the contents are on the disk. After a power cut, there could otherwise be an
// empty file with this name.
func fill(file *os.File, contents []byte) error {
	_, err := file.Write(contents)
	return errors.Join(err, file.Sync(), file.Close())
}

// AllowFullKeys is for after a person saw which keys are sent, and said yes.
func (s Store) AllowFullKeys() error {
	return s.change(func(memory *Memory) { memory.StandIns = nil })
}

// StartOver lets the next sync compare with nothing. This Mac's version counts then.
//
// Otherwise a server that got an older disk would look as if somebody had changed its files, and they
// would replace the newer ones here.
func (s Store) StartOver() error {
	return s.change(func(memory *Memory) { memory.FolderID, memory.Files = "", nil })
}

func (s Store) change(change func(*Memory)) error {
	memory, err := s.Recall()
	if err != nil {
		return err
	}
	change(&memory)
	return s.Remember(memory)
}
