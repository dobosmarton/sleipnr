// Package config reads the file about one client's server, in the folder that Git ignores.
//
// The wizard writes it, and still has the whole of it in infra/lib/server_config.py. Here is only
// what the sync of shared files needs.
package config

import (
	"encoding/json/jsontext"
	"encoding/json/v2"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"slices"
	"strings"
)

// Files are what this Mac keeps about one server.
type Files struct{ Name, Folder string }

// FilesOf takes the way to the config, such as private/dev1.json.
func FilesOf(path string) Files {
	return Files{Name: strings.TrimSuffix(filepath.Base(path), filepath.Ext(path)), Folder: filepath.Dir(path)}
}

// OfProject is the folder for what this Mac keeps about the shared files of a project.
func (f Files) OfProject(project string) string {
	return filepath.Join(f.Folder, "shared", f.Name, project)
}

// Memory is the part of it about one project folder: what both sides had after the last sync, and old
// versions.
func (f Files) Memory(project, folder string) string {
	return filepath.Join(f.OfProject(project), folder)
}

// Server is what the config says about it.
type Server struct {
	Projects []string            `json:"projects"`
	Sources  map[string][]Source `json:"sources"`
	// Other is everything else, such as what AWS has to know.
	Other jsontext.Value `json:",embed"`
}

// A project's name becomes a part of the name of its accounts on the server.
var projectName = regexp.MustCompile(`^p[1-9][0-9]*$`)

// Server reads the config again each time, because you can change it while a program runs.
func (f Files) Server() (Server, error) {
	path := filepath.Join(f.Folder, f.Name+".json")
	text, err := os.ReadFile(path)
	if err != nil {
		return Server{}, err
	}
	var server Server
	// A misspelled name of a key would otherwise mean that something isn't shared, or is.
	if err := json.Unmarshal(text, &server, json.RejectUnknownMembers(true)); err != nil {
		return Server{}, fmt.Errorf("%s is not valid: %w", path, err)
	}
	if err := server.check(); err != nil {
		return Server{}, fmt.Errorf("%s is not valid: %w", path, err)
	}
	return server, nil
}

func (s Server) check() error {
	for _, project := range s.Projects {
		if !projectName.MatchString(project) {
			return fmt.Errorf("%q is no name of a project", project)
		}
	}
	for project, sources := range s.Sources {
		for _, source := range sources {
			if err := source.check(); err != nil {
				return fmt.Errorf("%s: %s: %w", project, source.Place, err)
			}
		}
	}
	return nil
}

// Sharing has what a project keeps in sync: files of its code, and whole folders.
func (s Server) Sharing(project string) ([]Source, error) {
	if !slices.Contains(s.Projects, project) {
		return nil, errors.New("there is no project " + project)
	}
	return slices.DeleteFunc(slices.Clone(s.Sources[project]), func(one Source) bool {
		return len(one.Shared().Names()) == 0
	}), nil
}
