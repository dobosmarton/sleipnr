package filesync

import (
	"bytes"
	"errors"
	"io/fs"
	"os"
	"path"
	"slices"
	"strings"

	"github.com/dobosmarton/sleipnr/internal/sharing"
)

// This file decides what the Mac takes back from a project. An agent can put anything into a shared
// folder, so nothing comes in that could run or change how a program here behaves.

const (
	isAnotherKind     = "this folder had no such kind of file before"
	isLikeAnotherName = "this Mac can't tell its name from another one"
	isWrongWay        = "it isn't shared in this direction"
	isFileAndFolder   = "a file and a folder have the same name"
	isBehindLink      = "there is a link in its place on this Mac"
	isProgram         = "it is a program"
	isOneTooMany      = "this folder can't share more files"
	needsTooMuchSpace = "the shared files and their old versions need too much space"
)

// How programs begin: a script, then those of Linux, macOS and Windows.
var programStarts = [][]byte{
	[]byte("#!"),
	[]byte("\x7fELF"),
	[]byte("\xcf\xfa\xed\xfe"),
	[]byte("\xce\xfa\xed\xfe"),
	[]byte("\xca\xfe\xba\xbe"),
	[]byte("MZ"),
}

func looksLikeAProgram(contents []byte) bool {
	return slices.ContainsFunc(programStarts, func(start []byte) bool { return bytes.HasPrefix(contents, start) })
}

// problemWithName says why this file may not come in, or nothing. Known are the files that are here
// already, or were after the last sync.
func problemWithName(name string, shared shared, known []string) string {
	switch {
	case !shared.MayComeBack(name):
		return isWrongWay
	case sharing.IsPartOf(strings.ToLower(name), lower(shared.ToServer)):
		return isLikeAnotherName // it would take the place of a key
	case slices.Contains(shared.BothWays, name) || hasKind(name, shared, known):
		return ""
	default:
		return isAnotherKind
	}
}

func lower(names []string) []string {
	all := make([]string, 0, len(names))
	for _, name := range names {
		all = append(all, strings.ToLower(name))
	}
	return all
}

// hasKind is about the files in the same shared folder.
func hasKind(name string, shared shared, known []string) bool {
	folders := slices.DeleteFunc(slices.Clone(shared.BothWays), func(folder string) bool {
		return !sharing.IsPartOf(name, []string{folder})
	})
	return slices.ContainsFunc(known, func(one string) bool {
		return kind(one) == kind(name) && sharing.IsPartOf(one, folders)
	})
}

func kind(name string) string { return strings.ToLower(path.Ext(name)) }

// problemWithPlace looks at what is there on this Mac, which knows best how it takes names. To macOS,
// "A.md" and "a.md" are usually the same file.
func problemWithPlace(root *os.Root, name string, shared shared) (string, error) {
	parts := strings.Split(name, "/")
	for count := range parts {
		way := path.Join(parts[:count+1]...)
		details, err := root.Lstat(way)
		if errors.Is(err, fs.ErrNotExist) {
			return "", nil
		}
		if err != nil {
			return "", err
		}
		isSpelledLikeThis, err := isSpelledLikeHere(root, way, shared)
		switch isFile := way == name; {
		case err != nil:
			return "", err
		case !isSpelledLikeThis:
			return isLikeAnotherName, nil
		case details.Mode()&fs.ModeSymlink != 0:
			return isBehindLink, nil
		case details.IsDir() == isFile:
			return isFileAndFolder, nil
		}
	}
	return "", nil
}

// isSpelledLikeHere takes your own spelling in the list of shared names as it is, such as "notes" for
// a folder that is called "Notes".
func isSpelledLikeHere(root *os.Root, name string, shared shared) (bool, error) {
	if slices.ContainsFunc(shared.BothWays, func(one string) bool { return sharing.IsPartOf(one, []string{name}) }) {
		return true, nil
	}
	entries, err := fs.ReadDir(root.FS(), path.Dir(name))
	return slices.ContainsFunc(entries, func(one fs.DirEntry) bool { return one.Name() == path.Base(name) }), err
}
