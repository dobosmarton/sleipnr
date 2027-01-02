package filesync

import (
	"context"
	"errors"
	"io/fs"
	"os"
	"os/exec"
	"path"
	"strconv"
	"strings"
	"syscall"
	"time"
)

// This file is about copies that a program on this Mac is still writing. A database is only complete
// when its program has finished. It can take a while until then, and the server keeps the last
// version in the meantime.

const (
	lsof       = "/usr/sbin/lsof"
	lsofWithin = 30 * time.Second
	// Between two parts of its work, a program can close its files for a moment.
	quietAfter = time.Minute
	// Some programs keep a file open for as long as they run, and rarely write to it.
	idleAfter = 10 * time.Minute
)

// fileID is the disk of a file, and its number there. Names can be written in more than one way.
type fileID struct{ disk, number uint64 }

// traces are what the files of one copy tell about the programs that use them.
type traces struct {
	files       map[fileID]bool
	sinceChange time.Duration
}

// writers asks this program of macOS who has which file open.
type writers struct{ lsof string }

// stillWriting has those of these shared files and folders. A folder waits as a whole.
func (w writers) stillWriting(ctx context.Context, root *os.Root, names []string) ([]string, error) {
	recent := map[string]traces{}
	isQuiet := false
	for _, name := range names {
		traces, err := tracesOf(root, name)
		if err != nil {
			return nil, err
		}
		if traces.sinceChange < idleAfter {
			recent[name] = traces
			isQuiet = isQuiet || traces.sinceChange >= quietAfter
		}
	}
	var written map[fileID]bool
	isKnown := true
	if isQuiet { // otherwise it doesn't matter who has them open
		written, isKnown = w.openForWriting(ctx)
	}
	var still []string
	for _, name := range names {
		traces, isRecent := recent[name]
		if isRecent && (traces.sinceChange < quietAfter || !isKnown || traces.haveOneOf(written)) {
			still = append(still, name)
		}
	}
	return still, nil
}

func (t traces) haveOneOf(written map[fileID]bool) bool {
	for file := range t.files {
		if written[file] {
			return true
		}
	}
	return false
}

func tracesOf(root *os.Root, name string) (traces, error) {
	found := traces{files: map[fileID]bool{}}
	var newest time.Time
	add := func(_ string, entry fs.DirEntry, err error) error {
		var details fs.FileInfo
		if err == nil {
			details, err = entry.Info()
		}
		if errors.Is(err, fs.ErrNotExist) {
			return nil // a program has just deleted it
		}
		if err != nil || !details.Mode().IsRegular() {
			return err
		}
		found.files[idOf(details)] = true
		if details.ModTime().After(newest) {
			newest = details.ModTime()
		}
		return nil
	}
	if err := walkCopy(root, name, add); err != nil {
		return traces{}, err
	}
	// A time in the future says nothing, and must not block the file forever.
	found.sinceChange = time.Since(newest).Abs()
	return found, nil
}

// walkCopy is also about the notes that a database keeps next to its file.
func walkCopy(root *os.Root, name string, visit fs.WalkDirFunc) error {
	details, err := root.Lstat(name)
	if err == nil && details.IsDir() {
		return fs.WalkDir(root.FS(), name, visit)
	}
	entries, err := fs.ReadDir(root.FS(), path.Dir(name))
	if errors.Is(err, fs.ErrNotExist) || errors.Is(err, syscall.ENOTDIR) {
		return nil
	}
	if err != nil {
		return err
	}
	for _, entry := range entries {
		rest, isSame := strings.CutPrefix(entry.Name(), path.Base(name))
		// A database notes its newest changes in files that begin like this.
		if isSame && (rest == "" || rest[0] == '.' || rest[0] == '-') {
			if err := visit(entry.Name(), entry, nil); err != nil {
				return err
			}
		}
	}
	return nil
}

func idOf(details fs.FileInfo) fileID {
	system := details.Sys().(*syscall.Stat_t)             //nolint:errcheck // always, on a Mac and on Linux
	return fileID{uint64(uint32(system.Dev)), system.Ino} //nolint:gosec // macOS has 32 bits for it, also if they look negative
}

// openForWriting is about all programs of this user. It is not known if macOS doesn't tell.
func (w writers) openForWriting(ctx context.Context) (files map[fileID]bool, isKnown bool) {
	ctx, cancel := context.WithTimeout(ctx, lsofWithin)
	defer cancel()
	user := strconv.Itoa(os.Getuid())
	question := exec.CommandContext(ctx, w.lsof, "-w", "-n", "-P", "-u", user, "-F", "aDi") //nolint:gosec // only tests have another one
	question.WaitDelay = time.Second                                                        // or something that it started could keep this one waiting
	text, _ := question.Output()
	// It also ends with an error if there was only one file that it may not see.
	if len(text) == 0 || ctx.Err() != nil {
		return nil, false
	}
	return writtenIn(string(text)), true
}

// writtenIn reads lines with one fact each. The first letter says which, and "f" starts a new file.
func writtenIn(text string) map[fileID]bool {
	written := map[fileID]bool{}
	facts := map[byte]string{}
	for line := range strings.Lines(text + "f\n") {
		line = strings.TrimSuffix(line, "\n")
		if line == "" {
			continue
		}
		if line[0] == 'f' {
			disk, diskErr := strconv.ParseUint(facts['D'], 0, 64)
			number, numberErr := strconv.ParseUint(facts['i'], 10, 64)
			if (facts['a'] == "w" || facts['a'] == "u") && diskErr == nil && numberErr == nil {
				written[fileID{disk, number}] = true
			}
			clear(facts)
		}
		facts[line[0]] = line[1:]
	}
	return written
}
