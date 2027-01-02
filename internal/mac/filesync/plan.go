package filesync

import "github.com/dobosmarton/sleipnr/internal/sharing"

// version is a file on one side. Its fingerprint is that of its contents.
type version struct {
	isThere     bool
	fingerprint string
}

var (
	none      = version{}
	unsettled = version{true, sharing.Unsettled}
)

func versionOf(files map[string]string, name string) version {
	fingerprint, isThere := files[name]
	return version{isThere, fingerprint}
}

// expected is how the server wants to hear it.
func (v version) expected() *string {
	if !v.isThere {
		return nil
	}
	return &v.fingerprint
}

// act is what to do with one file.
type act int

const (
	same act = iota
	wait     // somebody is just writing it
	leave
	later // an agent changed its copy, which it keeps until yours changes
	send
	fetch
	deleteHere
	deleteThere
	// Changed on both sides. This Mac's version counts, and the other one is kept too.
	sendAndKeepOther
)

// isAtRest means that there is nothing to do for now.
func (a act) isAtRest() bool { return a == same || a == leave || a == later }

// decide is for a file that both sides may change. It knows how the file is here, there, and was
// after the last sync.
func decide(here, there, before version) act {
	switch {
	case here == unsettled || there == unsettled:
		return wait
	case here == there:
		return same
	case there == before && here == none:
		return deleteThere
	case there == before:
		return send
	case here == before && there == none:
		return deleteHere
	case here == before || here == none:
		return fetch
	case there == none:
		return send
	default:
		return sendAndKeepOther
	}
}

// decideOneWay is for a key, or anything else that only this Mac may change.
func decideOneWay(here, there, before version) act {
	switch {
	case here == unsettled || there == unsettled:
		return wait
	case here == there:
		return same
	case here != none:
		return send
	case there == before:
		return deleteThere
	default:
		return leave
	}
}

// decideCopy is for data that programs on this Mac keep up to date, and that an agent works with.
func decideCopy(here, there, before version) act {
	isOnlyChangedThere := here == before && there != none
	if act := decideOneWay(here, there, before); act != send || !isOnlyChangedThere {
		return act
	}
	return later
}
