package sharing

import (
	"errors"
	"fmt"
	"io/fs"
	"os"
	"path"
	"strconv"
	"strings"
	"syscall"
	"time"
)

const (
	// A file that was written this short ago may not be complete yet.
	settledAfter = time.Second
	// Stands for the contents of a file that is just being written.
	unsettled = ""
	// What the Finder leaves in folders.
	clutter = ".DS_Store"
)

// Look is what was there.
type Look struct {
	// Files lead from each path to a fingerprint of the contents.
	Files map[string]string `json:"files"`
	// Missing are the shared names that lead to nothing at all.
	Missing []string `json:"missing"`
	// Links are the shared names that are links now, or behind one. Nobody deleted these files: maybe
	// they only moved.
	Links []string `json:"links"`
	// LeftOut are files that stay where they are, each with the reason.
	LeftOut map[string]string `json:"left_out"`
}

// Watch looks at the same folder again and again. It remembers what it has read, so it only reads
// files again that changed.
type Watch struct{ known map[string]reading }

type reading struct {
	stamp       stamp
	fingerprint string
}

// stamp is another one after every change, also if somebody sets the date of the file back.
type stamp struct {
	file                    uint64
	size, modified, changed int64
}

func stampOf(details fs.FileInfo) stamp {
	system := details.Sys().(*syscall.Stat_t) //nolint:errcheck // always, on a Mac and on Linux
	return stamp{system.Ino, details.Size(), details.ModTime().UnixNano(), changedAt(system)}
}

// Look never follows a link, because it could lead anywhere.
func (w *Watch) Look(root *os.Root, shared Folder) (Look, error) {
	s := search{
		root: root, shared: shared, before: w.known, now: map[string]reading{},
		found: Look{Files: map[string]string{}, LeftOut: map[string]string{}},
	}
	for _, name := range shared.Names() {
		if err := s.lookAt(name); err != nil {
			return Look{}, err
		}
	}
	w.known = s.now
	return s.found, nil
}

type search struct {
	root        *os.Root
	shared      Folder
	before, now map[string]reading
	found       Look
}

func (s *search) lookAt(name string) error {
	isLink, err := s.isLinked(name)
	if err != nil {
		return err
	}
	if isLink {
		s.found.Links = append(s.found.Links, name)
		return nil
	}
	if _, err := s.root.Lstat(name); isNotThere(err) {
		s.found.Missing = append(s.found.Missing, name)
		return nil
	}
	return fs.WalkDir(s.root.FS(), name, s.visit)
}

func (s *search) isLinked(name string) (bool, error) {
	if name != Everything {
		return isLinked(s.root, name)
	}
	// This is about the folder itself. It was opened already, and that followed the link.
	details, err := os.Lstat(s.root.Name())
	return err == nil && details.Mode()&fs.ModeSymlink != 0, err
}

// visit gets everything below a shared name. A folder that can't be read is an error, because it
// would look empty, and its files like deleted ones.
func (s *search) visit(name string, entry fs.DirEntry, err error) error {
	if err == nil {
		err = s.add(name, entry)
	}
	if errors.Is(err, fs.ErrNotExist) {
		return nil // somebody has just deleted it
	}
	return err
}

func (s *search) add(name string, entry fs.DirEntry) error {
	switch {
	case name == Everything || isOurs(name):
		return nil
	case !isPlain(name):
		s.found.LeftOut[strconv.QuoteToASCII(name)] = "its name has a character that isn't allowed"
		if entry.IsDir() {
			return fs.SkipDir
		}
		return nil
	case !entry.Type().IsRegular() || !s.shared.MayReachServer(name):
		return nil
	}
	details, err := entry.Info()
	if err != nil {
		return err
	}
	if details.Size() > s.shared.MaxBytes(name) {
		s.found.LeftOut[name] = "it is too large"
		return nil
	}
	contents, err := s.fingerprint(name, details)
	if err != nil {
		return err
	}
	s.found.Files[name] = contents
	if len(s.found.Files) > maxFiles {
		return fmt.Errorf("%s shares more than %d files", s.root.Name(), maxFiles)
	}
	return nil
}

// isOurs is about files that no project means to share.
func isOurs(name string) bool {
	file := path.Base(name)
	return file == clutter || strings.HasPrefix(file, draftStart)
}

func (s *search) fingerprint(name string, details fs.FileInfo) (string, error) {
	if time.Since(details.ModTime()).Abs() < settledAfter {
		return unsettled, nil
	}
	known, current := s.before[name], stampOf(details)
	if known.stamp != current {
		contents, err := fingerprint(s.root, name, details)
		if errors.Is(err, errReplaced) {
			return unsettled, nil
		}
		if err != nil {
			return "", err
		}
		known = reading{current, contents}
	}
	s.now[name] = known
	return known.fingerprint, nil
}
