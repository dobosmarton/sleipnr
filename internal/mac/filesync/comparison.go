package filesync

import (
	"errors"
	"maps"
	"slices"

	"github.com/dobosmarton/sleipnr/internal/mac/config"
	"github.com/dobosmarton/sleipnr/internal/mac/memory"
	"github.com/dobosmarton/sleipnr/internal/sharing"
	"github.com/dobosmarton/sleipnr/internal/wire"
)

// shared is what one project folder shares. Only the Mac has to know which files are copies.
type shared struct {
	sharing.Folder
	copies []string
}

func sharedOf(source config.Source) shared { return shared{source.Shared(), source.CopiedFiles} }

func (s shared) decide(name string, here, there, before version) act {
	switch {
	case sharing.IsPartOf(name, s.copies):
		return decideCopy(here, there, before)
	case s.IsOneWay(name):
		return decideOneWay(here, there, before)
	default:
		return decide(here, there, before)
	}
}

// comparison is one project folder on both sides at one moment. Each file leads to a fingerprint of
// its contents. A transfer updates here and there.
type comparison struct {
	shared              shared
	here, there, before map[string]string
	// Names of everything that is shared, on any of the sides.
	names []string
	// Shared names that are a link on one side. What is behind them waits as it is.
	links []string
	// What isn't synced now, each with the reason.
	leftOut map[string]string
	// Shared names of copies that a program on this Mac is still writing.
	busy []string
}

// compare takes the keys that stand in for others like files that are here.
func compare(shared shared, here sharing.Look, keys map[string]string, there wire.Folder, remembered memory.Memory) (comparison, error) {
	if !slices.Equal(there.ToServer, shared.ToServer) || !slices.Equal(there.BothWays, shared.BothWays) {
		return comparison{}, errors.New("the server has an older list. Run ./sleipnr files")
	}
	c := comparison{
		shared:  shared,
		here:    withLeftOut(here.Files, here.LeftOut),
		there:   withLeftOut(there.Files, there.LeftOut),
		before:  filesBefore(remembered, here, there),
		links:   slices.Clone(here.Links),
		leftOut: map[string]string{},
	}
	maps.Copy(c.here, keys)
	for name := range there.LeftOut {
		// In our own words, because an agent can write anything into the server's.
		if shared.MayReachServer(name) {
			c.leftOut[name] = "the server leaves it out, for its size, its name, or because it is also a key"
		}
	}
	maps.Copy(c.leftOut, here.LeftOut)
	for _, name := range there.Links {
		if slices.Contains(shared.Names(), name) {
			c.links = append(c.links, name)
			c.leftOut[called(name)] = "it is a link on the server"
		}
	}
	for _, name := range here.Links {
		c.leftOut[called(name)] = "it is a link on this Mac"
	}
	c.names = c.everyName()
	return c, nil
}

func called(name string) string {
	if name == sharing.Everything {
		return "the whole folder"
	}
	return name
}

// withLeftOut is because a file that is too large is still there. It must not look like a deleted
// one.
func withLeftOut(files, leftOut map[string]string) map[string]string {
	all := maps.Clone(files)
	for name := range leftOut {
		all[name] = sharing.Unsettled
	}
	return all
}

// filesBefore has what both sides had. It forgets that where a whole shared name is gone from one
// side.
//
// Then the other side brings it back. That is how a new server gets everything, and it saves you if
// somebody cleans up the project. Only what is deleted inside a shared folder, while that folder
// stays, is deleted on the other side too.
func filesBefore(remembered memory.Memory, here sharing.Look, there wire.Folder) map[string]string {
	before := map[string]string{}
	if remembered.FolderID != there.ID {
		return before
	}
	gone := slices.Concat(here.Missing, there.Missing)
	for name, fingerprint := range remembered.Files {
		if !sharing.IsPartOf(name, gone) {
			before[name] = fingerprint
		}
	}
	return before
}

// everyName is only of what is shared. The server could name anything else, too.
func (c comparison) everyName() []string {
	names := map[string]bool{}
	for _, side := range []map[string]string{c.here, c.there, c.before} {
		for name := range side {
			if c.shared.MayReachServer(name) && !sharing.IsPartOf(name, c.links) {
				names[name] = true
			}
		}
	}
	return slices.Sorted(maps.Keys(names))
}

// waiting is what both sides had behind the links, to go on from there afterwards.
func (c comparison) waiting() map[string]string {
	waiting := maps.Clone(c.before)
	maps.DeleteFunc(waiting, func(name, _ string) bool { return !sharing.IsPartOf(name, c.links) })
	return waiting
}

// changedCopies are the shared names of copies that the server doesn't have like this yet.
func (c comparison) changedCopies() []string {
	unfinished := c.unfinished()
	return slices.DeleteFunc(slices.Clone(c.shared.copies), func(one string) bool {
		return !slices.ContainsFunc(unfinished, func(name string) bool { return sharing.IsPartOf(name, []string{one}) })
	})
}

func (c comparison) act(name string) act {
	if sharing.IsPartOf(name, c.busy) {
		return wait
	}
	return c.shared.decide(name, versionOf(c.here, name), versionOf(c.there, name), versionOf(c.before, name))
}

func (c comparison) unfinished() []string {
	return slices.DeleteFunc(slices.Clone(c.names), func(name string) bool { return c.act(name).isAtRest() })
}
