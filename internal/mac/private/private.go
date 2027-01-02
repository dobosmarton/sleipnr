// Package private writes files that only their owner can read.
package private

import (
	"errors"
	"os"
	"path/filepath"
)

const (
	// Mode lets nobody else read it.
	Mode = 0o600
	// FolderMode lets nobody else see what is in it.
	FolderMode = 0o700
	// New takes the place of an older file with this name.
	New = os.O_CREATE | os.O_TRUNC | os.O_WRONLY
)

// Replace puts the contents in the place of the file in one step.
func Replace(path string, contents []byte) error {
	draft := filepath.Join(filepath.Dir(path), "."+filepath.Base(path)+".new")
	file, err := os.OpenFile(draft, New, Mode)
	if err != nil {
		return err
	}
	// One that was left behind keeps its mode.
	err = errors.Join(file.Chmod(Mode), Fill(file, contents))
	if err == nil {
		err = os.Rename(draft, path)
	}
	if err != nil {
		return errors.Join(err, os.Remove(draft))
	}
	return nil
}

// Fill waits until the contents are on the disk, and closes the file. After a power cut, there could
// otherwise be an empty one with this name.
func Fill(file *os.File, contents []byte) error {
	_, err := file.Write(contents)
	return errors.Join(err, file.Sync(), file.Close())
}
