package filesync

import (
	"fmt"
	"maps"
	"slices"
	"strings"

	"github.com/dobosmarton/sleipnr/internal/sharing"
)

// Report is what came out for one project.
type Report struct {
	// News are what you should know, such as a file that changed on both sides.
	News    []string
	Results []Result
}

// Result says how the two sides of one project folder are.
type Result struct {
	// Folder is its name on the server.
	Folder string
	// Same is how many files are.
	Same int
	// Different are not the same yet, for example because somebody is just writing them.
	Different int
	// Refused is what isn't synced, each with the reason. Most of it stays on the server.
	Refused map[string]string
	// Busy are copies that follow later, because a program on this Mac is still writing them.
	Busy []string
}

const (
	longestName = 80
	endOfName   = 30
)

// short leaves out the middle of a long name. An agent could otherwise make one that is so long that
// nobody sees what we say about it.
func short(name string) string {
	letters := []rune(name)
	if len(letters) <= longestName {
		return name
	}
	return string(letters[:longestName-endOfName-1]) + "…" + string(letters[len(letters)-endOfName:])
}

// String is for a person. It leaves out the folder's name.
func (r Result) String() string {
	var text strings.Builder
	fmt.Fprintf(&text, "%d files are the same on both sides", r.Same)
	if r.Different > 0 {
		fmt.Fprintf(&text, ", %d not yet", r.Different)
	}
	for _, name := range slices.Sorted(maps.Keys(r.Refused)) {
		fmt.Fprintf(&text, "\n     %s isn't synced: %s", short(name), r.Refused[name])
	}
	for _, name := range r.Busy {
		fmt.Fprintf(&text, "\n     %s follows when no program here is writing it any more", short(name))
	}
	return text.String()
}

// result adds what was refused to what the comparison itself left out.
func (c comparison) result(refused map[string]string) Result {
	result := Result{Refused: maps.Clone(c.leftOut), Busy: c.busy}
	maps.Copy(result.Refused, refused)
	for _, name := range c.names {
		here := versionOf(c.here, name)
		_, isRefused := result.Refused[name]
		switch {
		case here != none && here != unsettled && here == versionOf(c.there, name):
			result.Same++
		case !c.act(name).isAtRest() && !isRefused && !sharing.IsPartOf(name, c.busy):
			result.Different++
		}
	}
	return result
}
