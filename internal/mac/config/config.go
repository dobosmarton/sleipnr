// Package config reads the files about one client's server, in the folder that Git ignores.
//
// The wizard writes them, and still has the whole of them in infra/lib/server_config.py and
// infra/lib/tailnet_config.py. Here is only what the program on the Mac needs.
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
	Name string `json:"name"`
	// Region is where it is in AWS.
	Region string `json:"region"`
	// AdminProfile is your full sign-in there, for what creates a role.
	AdminProfile string `json:"admin_profile"`

	Projects []string            `json:"projects"`
	Sources  map[string][]Source `json:"sources"`
	// Other is everything else, such as the size of the server.
	Other jsontext.Value `json:",embed"`
}

var (
	// It becomes a part of commands and of names in AWS.
	serverName = regexp.MustCompile(`^[a-z][a-z0-9-]{0,30}$`)
	region     = regexp.MustCompile(`^[a-z]{2}-[a-z]+-[0-9]$`)
	// It becomes a part of the name of its accounts on the server.
	projectName = regexp.MustCompile(`^p[1-9][0-9]*$`)
)

// Path is where the config is.
func (f Files) Path() string { return filepath.Join(f.Folder, f.Name+".json") }

// Server reads the config again each time, because you can change it while a program runs.
func (f Files) Server() (Server, error) { return readValid[Server](f.Path()) }

func readValid[T interface{ check() error }](path string) (found T, err error) {
	text, err := os.ReadFile(path)
	if err != nil {
		return found, err
	}
	// A misspelled name of a key would otherwise mean that something isn't shared, or is.
	err = json.Unmarshal(text, &found, json.RejectUnknownMembers(true))
	if err == nil {
		err = found.check()
	}
	if err != nil {
		return *new(T), fmt.Errorf("%s is not valid: %w", path, err)
	}
	return found, nil
}

// Stack is what the server itself is called in AWS.
func (s Server) Stack() string { return "sleipnr-" + s.Name }

func (s Server) check() error {
	switch {
	case !serverName.MatchString(s.Name):
		return fmt.Errorf("%q is no name of a server", s.Name)
	case !region.MatchString(s.Region):
		return fmt.Errorf("%q is no region of AWS", s.Region)
	case s.AdminProfile == "":
		return errors.New("it has no admin_profile")
	}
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
