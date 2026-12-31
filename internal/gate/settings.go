// Package gate stands between a project and GitHub. It runs outside the project's account,
// holds the keys, and decides what goes through. Everything that a project says can be a lie.
package gate

import (
	"encoding/json/v2"
	"errors"
	"fmt"
	"io/fs"
	"maps"
	"os"
	"path/filepath"
	"slices"
	"strings"

	"github.com/dobosmarton/sleipnr/internal/github"
	"github.com/dobosmarton/sleipnr/internal/protocol"
)

// settings is what the gatekeeper of one project knows. Only the admin of the server can
// change it.
type settings struct {
	// Where the repositories and the facts about them are. Tests put something else here.
	GitHub string `json:"github"`
	API    string `json:"api"`
	// The copies of the repositories and your answers. No project can open this folder.
	State string `json:"state"`
	// The folder with one key for each repository.
	Keys string `json:"keys"`
	// The folder that holds the project's code, and the list of what it shares.
	Work       string `json:"work"`
	SharedList string `json:"shared_list"`
	// The list of the project's repositories. github.sh saves it.
	Repositories string `json:"repositories"`
	// Words that you don't want in commit messages. The list can be empty, but not left out.
	BannedWords []string `json:"banned_words"`

	// Such as "me/app", and the folder in Work that has its code.
	folders map[string]string
}

func readSettings(path string) (*settings, error) {
	var found settings
	if err := readJSON(path, &found); err != nil {
		return nil, err
	}
	all := []string{
		found.GitHub, found.API, found.State, found.Keys, found.Work, found.SharedList, found.Repositories,
	}
	if slices.Contains(all, "") || found.BannedWords == nil {
		return nil, fmt.Errorf("%s leaves something out", path)
	}
	// A project that doesn't use GitHub has no list.
	if err := readJSON(found.Repositories, &found.folders); err != nil && !errors.Is(err, fs.ErrNotExist) {
		return nil, err
	}
	return &found, nil
}

// refuseOthers has an error if this repository isn't one of the project's.
func (s *settings) refuseOthers(repository string) error {
	if _, isOwn := s.folders[repository]; isOwn {
		return nil
	}
	own := strings.Join(s.names(), ", ")
	if own == "" {
		own = "none"
	}
	return protocol.Refuse("This project doesn't use %s. It has: %s.", repository, own)
}

func (s *settings) names() []string { return slices.Sorted(maps.Keys(s.folders)) }

// keyOf is empty if there is none. Then only public code can be read.
func (s *settings) keyOf(repository string) (string, error) {
	text, err := os.ReadFile(filepath.Join(s.Keys, fileName(repository)))
	if errors.Is(err, fs.ErrNotExist) {
		return "", nil
	}
	if err != nil {
		return "", err
	}
	key := strings.TrimSpace(string(text))
	// With a second line in it, the key could end up in a message that the agent reads.
	if strings.ContainsFunc(key, func(sign rune) bool { return sign < '!' || sign > '~' }) {
		return "", protocol.Refuse("The key for %s is damaged. Tell the person you work for.", repository)
	}
	return key, nil
}

// api talks to GitHub about one repository, with its key.
func (s *settings) api(repository string) (*github.API, error) {
	key, err := s.keyOf(repository)
	if err != nil {
		return nil, err
	}
	return github.NewAPI(s.API, repository, key), nil
}

// fileName is never the same for two repositories, because GitHub allows no @ in a name.
func fileName(repository string) string { return strings.ReplaceAll(repository, "/", "@") }

func readJSON(path string, into any) error {
	text, err := os.ReadFile(path)
	if err != nil {
		return err
	}
	if err := json.Unmarshal(text, into); err != nil {
		return fmt.Errorf("%s is damaged: %w", path, err)
	}
	return nil
}
