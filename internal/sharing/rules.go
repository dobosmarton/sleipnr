package sharing

import (
	"io/fs"
	"slices"
	"strings"
	"unicode"
)

const (
	// Everything is the only name of a folder that is shared as a whole.
	Everything = "."
	// MaxFileBytes is for a file that may come back, so the server can't send more than this either.
	MaxFileBytes = 50 << 20
	// MaxOneWayBytes is for a file that only goes to the server.
	MaxOneWayBytes = 200 << 20
	// MaxFiles is for all shared files of one folder together.
	MaxFiles = 5_000
)

// MayReachServer says whether the server may get this file, or change it.
func (f Folder) MayReachServer(path string) bool { return f.IsOneWay(path) || f.MayComeBack(path) }

// MayComeBack is never true for hidden files, because they are keys and the settings of tools.
func (f Folder) MayComeBack(path string) bool {
	return IsPlain(path) && IsPartOf(path, f.BothWays) && !IsHidden(path) && !f.IsOneWay(path)
}

// MaxBytes is how large this file may be.
func (f Folder) MaxBytes(path string) int64 {
	if f.IsOneWay(path) {
		return MaxOneWayBytes
	}
	return MaxFileBytes
}

// IsOneWay says whether only the Mac may change this file.
func (f Folder) IsOneWay(path string) bool { return IsPlain(path) && IsPartOf(path, f.ToServer) }

// IsPartOf says whether a path is one of these names, or below one.
func IsPartOf(path string, names []string) bool {
	return slices.ContainsFunc(names, func(name string) bool {
		return name == Everything || path == name || strings.HasPrefix(path, name+"/")
	})
}

// IsPlain is true if it leads to a place below the folder, and has no character that could
// deceive you.
func IsPlain(path string) bool {
	return fs.ValidPath(path) && path != Everything && !strings.ContainsFunc(path, isInvisible)
}

func isInvisible(character rune) bool { return !unicode.IsPrint(character) }

// IsHidden is also true for everything in a hidden folder.
func IsHidden(path string) bool { return strings.HasPrefix(path, ".") || strings.Contains(path, "/.") }
