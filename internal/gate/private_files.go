package gate

import (
	"crypto/sha1" //nolint:gosec // Git's own names for contents, not a protection
	"crypto/sha256"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"os"
	"path"
	"slices"
	"strings"
	"syscall"
)

// This file finds the private and shared files of a project in what the agent wants to push. By
// name, and by contents: a copy with another name is still private. It can't find a value that
// was pasted into another file.

const (
	// The only name of a folder that is shared as a whole.
	everything = "."
	sha1Length = 2 * sha1.Size
)

// shared has the names of what each folder in the project's work shares: files and folders.
type shared map[string][]string

// readShared is empty if the project shares nothing. share.sh saves the list.
func readShared(path string) (shared, error) {
	var folders map[string]struct {
		ToServer []string `json:"to_server"`
		BothWays []string `json:"both_ways"`
	}
	err := readJSON(path, &folders)
	if errors.Is(err, fs.ErrNotExist) {
		return shared{}, nil
	}
	if err != nil {
		return nil, err
	}
	found := shared{}
	for folder, lists := range folders {
		if lists.ToServer == nil || lists.BothWays == nil {
			return nil, fmt.Errorf("%s leaves out what %s shares", path, folder)
		}
		found[folder] = slices.Concat(lists.ToServer, lists.BothWays)
	}
	return found, nil
}

// privateAmong looks at the names. The paths are in the folder that shares these.
func privateAmong(paths, names []string) []string {
	var found []string
	for _, path := range paths {
		if isPartOf(path, names) {
			found = append(found, path)
		}
	}
	return found
}

func isPartOf(path string, names []string) bool {
	return slices.ContainsFunc(names, func(name string) bool {
		return name == everything || path == name || strings.HasPrefix(path, name+"/")
	})
}

// copiesAmong looks at the contents of everything that is shared.
func copiesAmong(files []newFile, work string, lists shared) ([]string, error) {
	search := search{work: os.DirFS(work), wanted: map[int64][]newFile{}}
	for _, one := range files {
		// All empty files are the same, and say nothing.
		if one.size > 0 {
			search.wanted[one.size] = append(search.wanted[one.size], one)
		}
	}
	if len(search.wanted) == 0 {
		return nil, nil
	}
	for folder, names := range lists {
		for _, name := range names {
			if err := fs.WalkDir(search.work, path.Join(folder, name), search.look); err != nil {
				return nil, err
			}
		}
	}
	return search.found, nil
}

// search only reads files that have the size of a new one, because there can be many.
type search struct {
	work   fs.FS
	wanted map[int64][]newFile
	found  []string
}

// look gets every file below a shared name. Links inside lead nowhere. A folder that can't be
// read is an error, because it would look like one without private files.
func (s *search) look(place string, _ fs.DirEntry, err error) error {
	if err == nil {
		var details fs.FileInfo
		details, err = fs.Lstat(s.work, place)
		if err == nil && details.Mode().IsRegular() {
			return s.compare(place, details.Size())
		}
	}
	if isNotThere(err) {
		return nil
	}
	return err
}

func (s *search) compare(place string, size int64) error {
	candidates := s.wanted[size]
	if len(candidates) == 0 {
		return nil
	}
	// A repository has either short or long IDs, so one of them tells which.
	id, err := s.gitID(place, size, len(candidates[0].id))
	if err != nil {
		return err
	}
	for _, one := range candidates {
		if one.id == id {
			s.found = append(s.found, one.path)
		}
	}
	return nil
}

func isNotThere(err error) bool {
	return errors.Is(err, fs.ErrNotExist) || errors.Is(err, syscall.ENOTDIR)
}

// gitID is the name that Git gives to these contents.
func (s *search) gitID(place string, size int64, length int) (id string, err error) {
	file, err := s.work.Open(place)
	if err != nil {
		return "", err
	}
	defer func() { err = errors.Join(err, file.Close()) }()
	known := sha256.New()
	if length == sha1Length {
		known = sha1.New() //nolint:gosec // as above
	}
	known.Write(fmt.Appendf(nil, "blob %d\x00", size))
	if _, err := io.Copy(known, file); err != nil {
		return "", err
	}
	return fmt.Sprintf("%x", known.Sum(nil)), nil
}
