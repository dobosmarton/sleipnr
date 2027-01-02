package memory

import (
	"errors"
	"io/fs"
	"os"
	"path"
	"path/filepath"
	"time"

	"github.com/dobosmarton/sleipnr/internal/mac/private"
)

const (
	keepFor     = 30 * 24 * time.Hour
	maxOldBytes = 2 << 30
	// What even an empty file or folder takes up on the disk.
	leastOnDisk = 4 << 10
	// The name of a folder with old versions.
	moment = "2006-01-02 15.04.05.000000"
)

func (s Store) oldVersions() string { return filepath.Join(s.folder, "old versions") }

// Keep saves an older version, and says where. Everything from one sync is in the same folder.
func (s Store) Keep(name string, contents []byte, started time.Time) (_ string, err error) {
	folder := filepath.Join(s.oldVersions(), started.Format(moment))
	if err := os.MkdirAll(folder, private.FolderMode); err != nil {
		return "", err
	}
	root, err := os.OpenRoot(folder)
	if err != nil {
		return "", err
	}
	defer func() { err = errors.Join(err, root.Close()) }()
	if err := root.MkdirAll(path.Dir(name), private.FolderMode); err != nil {
		return "", err
	}
	file, err := root.OpenFile(name, private.New, private.Mode)
	if err != nil {
		return "", err
	}
	return filepath.Join(folder, name), private.Fill(file, contents)
}

// SizeOnDisk is what a file of this size takes up. An agent could otherwise fill the disk with
// files that have almost nothing in them.
func SizeOnDisk(size int64) int64 { return max(size, leastOnDisk) }

// Room is how much the old versions may still grow. They are never thrown away early, or an agent
// could get rid of them.
func (s Store) Room() (int64, error) {
	var size int64
	err := filepath.WalkDir(s.oldVersions(), func(_ string, entry fs.DirEntry, err error) error {
		if errors.Is(err, fs.ErrNotExist) {
			return nil // there are none yet
		}
		if err != nil {
			return err
		}
		details, err := entry.Info()
		if err == nil {
			size += SizeOnDisk(details.Size())
		}
		return err
	})
	return maxOldBytes - size, err
}

// ForgetOldVersions is for those that are older than a month.
func (s Store) ForgetOldVersions(now time.Time) error {
	entries, err := os.ReadDir(s.oldVersions())
	if err != nil && !errors.Is(err, fs.ErrNotExist) {
		return err
	}
	for _, entry := range entries {
		kept, err := time.ParseInLocation(moment, entry.Name(), now.Location())
		if err != nil || now.Sub(kept) <= keepFor {
			continue // or it isn't from here
		}
		if err := os.RemoveAll(filepath.Join(s.oldVersions(), entry.Name())); err != nil {
			return err
		}
	}
	return nil
}
