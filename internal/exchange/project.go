package exchange

import (
	"crypto/rand"
	"errors"
	"io"
	"io/fs"
	"os"
	"slices"
	"strings"

	"github.com/dobosmarton/sleipnr/internal/sharing"
)

const (
	onlyOwner       = 0o600
	onlyOwnerFolder = 0o700
)

var errNotThere = errors.New("this folder isn't there yet")

// openProject opens one project folder, and has its ID. A new folder with the same name gets
// another one.
func openProject(place string, shared sharing.Folder) (root *os.Root, id string, err error) {
	if isWhole(shared) {
		if err := os.MkdirAll(place, onlyOwnerFolder); err != nil { //nolint:forbidigo // there is no root yet
			return nil, "", err
		}
	}
	if err := needFolder(os.Stat(place)); err != nil {
		return nil, "", err
	}
	root, err = os.OpenRoot(place)
	if err != nil {
		return nil, "", err
	}
	id, err = prepare(root, shared)
	if err != nil {
		return nil, "", errors.Join(err, root.Close())
	}
	return root, id, nil
}

func isWhole(shared sharing.Folder) bool {
	return slices.Contains(shared.Names(), sharing.Everything)
}

// prepare leaves a note with the ID where it is no file of the project.
func prepare(root *os.Root, shared sharing.Folder) (id string, err error) {
	if isWhole(shared) {
		return readID(root, ".sleipnr-id")
	}
	if err := needFolder(root.Lstat(".git")); err != nil {
		return "", err
	}
	if err := hideFromGit(root, shared.Names()); err != nil {
		return "", err
	}
	return readID(root, ".git/sleipnr-id")
}

// needFolder has [errNotThere] if there is nothing, or something else.
func needFolder(details fs.FileInfo, err error) error {
	if errors.Is(err, fs.ErrNotExist) || err == nil && !details.IsDir() {
		return errNotThere
	}
	return err
}

func readID(root *os.Root, note string) (string, error) {
	id, err := root.ReadFile(note)
	if errors.Is(err, fs.ErrNotExist) {
		id = []byte(rand.Text())
		err = root.WriteFile(note, id, onlyOwner)
	}
	return string(id), err
}

// hideFromGit is for a key that only the settings of the Mac ignore. Nobody can commit it here.
func hideFromGit(root *os.Root, names []string) error {
	const rules = ".git/info/exclude"
	text, err := root.ReadFile(rules)
	if err != nil && !errors.Is(err, fs.ErrNotExist) {
		return err
	}
	known := strings.Split(string(text), "\n")
	var missing strings.Builder
	for _, name := range names {
		if rule := gitRule(name); !slices.Contains(known, rule) {
			missing.WriteString(rule + "\n")
		}
	}
	if missing.Len() == 0 {
		return nil
	}
	if last := known[len(known)-1]; last != "" {
		return addTo(root, rules, "\n"+missing.String())
	}
	return addTo(root, rules, missing.String())
}

func addTo(root *os.Root, rules, text string) (err error) {
	if err := root.MkdirAll(".git/info", onlyOwnerFolder); err != nil {
		return err
	}
	file, err := root.OpenFile(rules, os.O_APPEND|os.O_CREATE|os.O_WRONLY, onlyOwner)
	if err != nil {
		return err
	}
	defer func() { err = errors.Join(err, file.Close()) }()
	_, err = io.WriteString(file, text)
	return err
}

// These mean something else to Git than themselves.
var literally = strings.NewReplacer(`\`, `\\`, `*`, `\*`, `?`, `\?`, `[`, `\[`, ` `, `\ `)

func gitRule(name string) string { return "/" + literally.Replace(name) }
