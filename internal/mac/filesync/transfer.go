package filesync

import (
	"errors"
	"fmt"
	"maps"
	"os"
	"slices"
	"sync"
	"time"

	"github.com/dobosmarton/sleipnr/internal/mac/memory"
	"github.com/dobosmarton/sleipnr/internal/sharing"
)

// So that an agent can't fill the disk of this Mac.
const maxBytesHere = 500 << 20

// transfer moves the files of one comparison, so that both sides are the same afterwards. What
// doesn't work this time stays as it was, and the next comparison finds it again.
type transfer struct {
	comparison
	server *Connection
	store  memory.Store
	root   *os.Root
	// The name of the folder on the server.
	folder string
	// Keys of which the server gets a limited one instead.
	standIns []string
	// Grows with each file that arrives, so that one sync can't fill the disk either.
	sizeHere, maxSizeHere int64
	tell                  func(string)
	remembered            memory.Memory
	started               time.Time
	// What both sides have afterwards, what stays on the server, and the programs in it.
	after, refused map[string]string
	programs       map[string]bool
	// Room for old versions when it started, and what was added since then.
	room func() (int64, error)
	kept int64
}

// run ends at the first problem. What it didn't get to is then still as it was before.
func (t *transfer) run() error {
	t.startAsBefore()
	for _, name := range t.deletionsFirst() {
		delete(t.refused, name)
		isDone, err := t.do(name, t.act(name))
		if err != nil {
			return err
		}
		if !isDone {
			continue
		}
		if fingerprint, isThere := t.here[name]; isThere {
			t.after[name] = fingerprint
		} else {
			delete(t.after, name)
		}
	}
	return nil
}

// startAsBefore keeps only what is about a file that is still shared. An agent could otherwise make
// the memory larger and larger.
func (t *transfer) startAsBefore() {
	t.after, t.refused, t.programs = map[string]string{}, map[string]string{}, map[string]bool{}
	t.room = sync.OnceValues(t.store.Room) // to look takes a while, and most syncs don't need it
	for _, name := range t.names {
		if fingerprint, isThere := t.before[name]; isThere {
			t.after[name] = fingerprint
		}
		if reason, isRefused := t.remembered.Refused[name]; isRefused {
			t.refused[name] = reason
		}
		if slices.Contains(t.remembered.Programs, t.there[name]) {
			t.programs[t.there[name]] = true
		}
	}
}

// deletionsFirst is because a new file can need the place of an old one. For this Mac, that is also so
// if only the case of a letter changed.
func (t *transfer) deletionsFirst() []string {
	var deletions, others []string
	for _, name := range t.names {
		if act := t.act(name); act == deleteHere || act == deleteThere {
			deletions = append(deletions, name)
		} else {
			others = append(others, name)
		}
	}
	return append(deletions, others...)
}

func (t *transfer) do(name string, act act) (isDone bool, err error) {
	switch act {
	case same, leave:
		return true, nil
	case send:
		return t.send(name)
	case fetch:
		return t.fetch(name)
	case deleteHere:
		return t.deleteHere(name)
	case deleteThere:
		return t.deleteThere(name)
	case sendAndKeepOther:
		if isDone, err := t.keepOther(name); err != nil || !isDone {
			return false, err
		}
		return t.send(name)
	case wait, later:
	}
	return false, nil
}

func (t *transfer) foundPrograms() []string { return slices.Sorted(maps.Keys(t.programs)) }

// --- To the server ---

func (t *transfer) send(name string) (isDone bool, err error) {
	file, err := t.forTheServer(name)
	if err != nil || sharing.Fingerprint(file.Contents) != t.here[name] {
		return false, unlessChanged(err)
	}
	there, before := versionOf(t.there, name), versionOf(t.before, name)
	isDone, err = t.server.put(t.folder, name, file, there.expected())
	if err != nil || !isDone {
		return false, err
	}
	if t.shared.IsOneWay(name) && before != none && there != none && there != before {
		t.tell(short(name) + " changed on the server. Your version replaced it.")
	}
	t.there[name] = t.here[name]
	return true, nil
}

// forTheServer never has the full key in the place of a limited one that has just disappeared.
func (t *transfer) forTheServer(name string) (sharing.File, error) {
	if slices.Contains(t.standIns, name) {
		return sharing.Read(t.root, name+standIn, sharing.MaxOneWayBytes)
	}
	return sharing.Read(t.root, name, t.shared.MaxBytes(name))
}

func (t *transfer) deleteThere(name string) (isDone bool, err error) {
	isDone, err = t.server.delete(t.folder, name, versionOf(t.there, name).expected())
	if isDone {
		delete(t.there, name)
	}
	return isDone, err
}

// --- To this Mac ---

func (t *transfer) fetch(name string) (isDone bool, err error) {
	file, problem, err := t.incoming(name)
	if err != nil {
		return false, unlessChanged(err)
	}
	if problem != "" {
		t.refuse(name, problem)
		return false, nil
	}
	oldSize, err := t.keepOld(name)
	if err != nil {
		return false, unlessChanged(err)
	}
	isDone, err = sharing.Write(t.root, name, file, versionOf(t.here, name).expected())
	if err != nil || !isDone {
		return false, err
	}
	t.sizeHere += int64(len(file.Contents)) - oldSize
	t.here[name] = t.there[name]
	return true, nil
}

func (t *transfer) deleteHere(name string) (isDone bool, err error) {
	if _, err := t.keepOld(name); err != nil {
		return false, unlessChanged(err)
	}
	isDone, err = sharing.Delete(t.root, name, versionOf(t.here, name).expected())
	if isDone {
		delete(t.here, name)
	}
	return isDone, err
}

// keepOld says how large it was.
func (t *transfer) keepOld(name string) (int64, error) {
	if versionOf(t.here, name) == none {
		return 0, nil
	}
	old, err := sharing.Read(t.root, name, t.shared.MaxBytes(name))
	if err == nil && sharing.Fingerprint(old.Contents) != t.here[name] {
		err = sharing.ErrChanged
	}
	if err != nil {
		return 0, err
	}
	_, err = t.keep(name, old)
	return int64(len(old.Contents)), err
}

func (t *transfer) keep(name string, file sharing.File) (place string, err error) {
	t.kept += memory.SizeOnDisk(int64(len(file.Contents)))
	return t.store.Keep(name, file.Contents, t.started)
}

func (t *transfer) keepOther(name string) (isDone bool, err error) {
	file, problem, err := t.incoming(name)
	if err != nil {
		return false, unlessChanged(err)
	}
	if problem != "" {
		t.refuse(name, problem+". Yours isn't sent either, or it would replace it")
		return false, nil
	}
	place, err := t.keep(name, file)
	if err != nil {
		return false, err
	}
	t.tell(fmt.Sprintf("%s changed on both sides. Yours counts. The server's is in %s", short(name), place))
	return true, nil
}

// refuse tells it once, and again only if the reason is another one.
func (t *transfer) refuse(name, reason string) {
	t.refused[name] = reason
	if t.remembered.Refused[name] != reason {
		t.tell(fmt.Sprintf("%s stays on the server, because %s.", short(name), reason))
	}
}

// incoming is the file from the server, or the reason why it may not come to this Mac.
func (t *transfer) incoming(name string) (file sharing.File, problem string, err error) {
	expected := t.there[name]
	if problem, err := t.problem(name, expected); err != nil || problem != "" {
		return sharing.File{}, problem, err
	}
	file, err = t.server.get(t.folder, name)
	switch {
	case err != nil:
		return sharing.File{}, "", err
	case sharing.Fingerprint(file.Contents) != expected:
		return sharing.File{}, "", fmt.Errorf("%s: %w", name, sharing.ErrChanged)
	case looksLikeAProgram(file.Contents):
		t.programs[expected] = true
		return sharing.File{}, isProgram, nil
	}
	return file, "", nil
}

// problem says why this file may not come, or nothing.
func (t *transfer) problem(name, expected string) (string, error) {
	known := slices.AppendSeq(slices.Collect(maps.Keys(t.here)), maps.Keys(t.remembered.Files))
	if problem := problemWithName(name, t.shared, known); problem != "" {
		return problem, nil
	}
	if versionOf(t.here, name) == none {
		if len(t.here) >= sharing.MaxFiles {
			return isOneTooMany, nil
		}
		if problem, err := problemWithPlace(t.root, name, t.shared); err != nil || problem != "" {
			return problem, err
		}
	}
	if slices.Contains(t.remembered.Programs, expected) {
		return isProgram, nil
	}
	room, err := t.room()
	if err == nil && (t.kept >= room || t.sizeHere > t.maxSizeHere) {
		return needsTooMuchSpace, nil
	}
	return "", err
}

// unlessChanged leaves out a file that somebody changed after the look. The next one finds it.
func unlessChanged(err error) error {
	if errors.Is(err, sharing.ErrChanged) {
		return nil
	}
	return err
}
