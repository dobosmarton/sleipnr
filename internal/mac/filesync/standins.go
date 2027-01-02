package filesync

import (
	"maps"
	"os"
	"path"
	"slices"

	"github.com/dobosmarton/sleipnr/internal/sharing"
)

// The server gets .env.sleipnr in the place of .env, if you have one.
const standIn = ".sleipnr"

// standIns are limited keys for the server.
type standIns struct {
	// Each key leads to a fingerprint of its limited one.
	found map[string]string
	// Keys whose limited one can't be used now, each with the reason. The full key must not go in its
	// place, so nothing is sent.
	lost map[string]string
}

func (s standIns) names() []string {
	return slices.Sorted(maps.Keys(s.asFiles()))
}

// asFiles lets the lost ones wait.
func (s standIns) asFiles() map[string]string {
	files := maps.Clone(s.found)
	for key := range s.lost {
		files[key] = sharing.Unsettled
	}
	return files
}

// findStandIns gets the keys, and those that had a limited one the last time.
func findStandIns(root *os.Root, watch *sharing.Watch, keys, before []string) (standIns, error) {
	var names []string
	for _, key := range keys {
		names = append(names, key+standIn)
	}
	look, err := watch.Look(root, sharing.Folder{ToServer: names})
	if err != nil {
		return standIns{}, err
	}
	s := standIns{found: map[string]string{}, lost: map[string]string{}}
	for _, key := range keys {
		name := key + standIn
		isBehindLink, err := sharing.IsLinked(root, path.Dir(name))
		if err != nil {
			return standIns{}, err
		}
		if isBehindLink {
			// The key itself is behind it too, so nothing is sent, and nobody knows if this one is there.
			if slices.Contains(before, key) {
				s.lost[key] = "it is behind a link on this Mac"
			}
			continue
		}
		fingerprint, isFile := look.Files[name]
		reason, isLeftOut := look.LeftOut[name]
		switch {
		case isFile:
			s.found[key] = fingerprint
		case isLeftOut:
			s.lost[key] = name + " can't be sent: " + reason
		case !slices.Contains(look.Missing, name):
			s.lost[key] = name + " is a link or a folder, not a file"
		case slices.Contains(before, key):
			s.lost[key] = name + " is gone. To send the full key, run ./sleipnr files"
		}
	}
	return s, nil
}
