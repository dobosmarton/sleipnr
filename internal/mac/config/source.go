package config

import (
	"errors"
	"fmt"
	"regexp"
	"slices"
	"strings"

	"github.com/dobosmarton/sleipnr/internal/sharing"
)

// Source is code that a project starts with, or a folder on this Mac that it shares as a whole.
type Source struct {
	// Place is a folder on this Mac, or a Git address.
	Place string `json:"place"`
	// Folder on this Mac has the files below. Only if Place is an address.
	Folder string `json:"folder"`
	// PrivateFiles are keys. What changes on the server stays there.
	PrivateFiles []string `json:"private_files"`
	// CopiedFiles are data that programs on this Mac keep up to date. What an agent changes stays on
	// the server until the next version from here replaces it.
	CopiedFiles []string `json:"copied_files"`
	// SharedFiles also come back.
	SharedFiles []string `json:"shared_files"`
	// WithoutKey is about GitHub, and nothing for the sync.
	WithoutKey bool `json:"without_key"`
}

var (
	address    = regexp.MustCompile(`^(?:(?:https|ssh)://\S+|[\w.-]+@[\w.-]+:\S+)$`)
	notInAName = regexp.MustCompile(`[^A-Za-z0-9._-]+`)
)

// Shared is what both sides know about it.
func (s Source) Shared() sharing.Folder {
	return sharing.Folder{ToServer: slices.Concat(s.PrivateFiles, s.CopiedFiles), BothWays: s.SharedFiles}
}

// FolderHere is empty if only the address is known.
func (s Source) FolderHere() string {
	if s.Folder == "" && !address.MatchString(s.Place) {
		return s.Place
	}
	return s.Folder
}

// FolderThere is what the project's folder is called on the server.
func (s Source) FolderThere() (string, error) {
	place := strings.TrimRight(s.Place, "/")
	last := strings.TrimSuffix(place[strings.LastIndexAny(place, "/:")+1:], ".git")
	name := strings.Trim(notInAName.ReplaceAllString(last, "-"), "-.")
	if name == "" {
		return "", fmt.Errorf("%s has no name that the server could use", s.Place)
	}
	return name, nil
}

func (s Source) check() error {
	names := s.Shared().Names()
	if slices.Contains(s.SharedFiles, sharing.Everything) {
		if len(names) > 1 || address.MatchString(s.Place) {
			return errors.New(`"." is for a folder on this Mac, without other names`)
		}
		return nil
	}
	for _, name := range names {
		if !sharing.IsPlain(name) {
			return fmt.Errorf("%q is not a way to a file in the project", name)
		}
	}
	if hidden := slices.IndexFunc(s.SharedFiles, sharing.IsHidden); hidden >= 0 {
		return fmt.Errorf("%s is hidden, so it belongs in private_files", s.SharedFiles[hidden])
	}
	if len(names) > 0 && s.FolderHere() == "" {
		return errors.New("these files need a folder on this Mac")
	}
	return nil
}
