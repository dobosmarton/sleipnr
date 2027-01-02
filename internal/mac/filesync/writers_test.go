package filesync

import (
	"context"
	"maps"
	"os"
	"path/filepath"
	"runtime"
	"slices"
	"strings"
	"testing"
	"time"
)

const (
	quiet = quietAfter + 10*time.Second
	idle  = idleAfter + 10*time.Second
)

// database is a folder with a file that nobody has written to for a while.
func database(t *testing.T) side {
	t.Helper()
	if runtime.GOOS != "darwin" {
		t.Skip("lsof of macOS says who writes")
	}
	folder := side{t, t.TempDir()}
	folder.age("base.db", quiet)
	return folder
}

// age makes the file if it isn't there.
func (s side) age(name string, age time.Duration) {
	s.Helper()
	s.open(name, os.O_CREATE|os.O_WRONLY)()
	moment := time.Now().Add(-age)
	noError(s.T, os.Chtimes(s.path(name), moment, moment))
}

// open is for what a program does that has it open until it calls the answer.
func (s side) open(name string, flags int) (closeIt func()) {
	s.Helper()
	noError(s.T, os.MkdirAll(filepath.Dir(s.path(name)), 0o700))
	file, err := os.OpenFile(s.path(name), flags, 0o600)
	noError(s.T, err)
	return func() { s.Helper(); noError(s.T, file.Close()) }
}

func (s side) expectWriting(w writers, names []string, expected ...string) {
	s.Helper()
	root, err := os.OpenRoot(s.folder)
	noError(s.T, err)
	defer func() { noError(s.T, root.Close()) }()
	if got, err := w.stillWriting(s.Context(), root, names); err != nil || !slices.Equal(got, expected) {
		s.Errorf("got %q, %v", got, err)
	}
}

var (
	macOS = writers{lsof}
	base  = []string{"base.db"}
)

func TestAClosedFileIsFinished(t *testing.T) {
	database(t).expectWriting(macOS, base)
}

func TestAProgramThatHasItOpenIsNotFinished(t *testing.T) {
	folder := database(t)
	closeIt := folder.open("base.db", os.O_WRONLY)
	folder.expectWriting(macOS, base, "base.db")
	closeIt()
	defer folder.open("base.db", os.O_RDONLY)()
	folder.expectWriting(macOS, base)
}

func TestAShortPauseDoesNotCountAsFinished(t *testing.T) {
	folder := database(t)
	folder.age("base.db", quietAfter-10*time.Second)
	folder.expectWriting(macOS, base, "base.db")
}

func TestAProgramThatNeverClosesItDoesNotBlockIt(t *testing.T) {
	folder := database(t)
	folder.age("base.db", idle)
	defer folder.open("base.db", os.O_WRONLY)()
	folder.expectWriting(macOS, base)
}

// The file itself can stay the same for a long time.
func TestTheNotesOfADatabaseCountToo(t *testing.T) {
	for _, notes := range []string{"base.db.wal", "base.db-wal", "base.db-journal"} {
		folder := database(t)
		folder.age("base.db", idle)
		folder.age(notes, quiet)
		closeIt := folder.open(notes, os.O_WRONLY)
		folder.expectWriting(macOS, base, "base.db")
		closeIt()
		folder.expectWriting(macOS, base)
	}
}

func TestItsNeighboursDoNotCount(t *testing.T) {
	folder := database(t)
	folder.writeNow("base.dbs", "new")
	folder.writeNow("another", "new")
	folder.expectWriting(macOS, base)
}

func TestAFolderWaitsForEveryFileInIt(t *testing.T) {
	folder := database(t)
	folder.age("data/one", quiet)
	folder.age("data/deep/two", quiet)
	folder.expectWriting(macOS, []string{"data"})
	defer folder.open("data/deep/two", os.O_WRONLY)()
	folder.expectWriting(macOS, []string{"data"}, "data")
}

func TestEachCopyWaitsOnlyForItself(t *testing.T) {
	folder := database(t)
	folder.writeNow("new.db", "")
	both := []string{"base.db", "new.db"}
	folder.expectWriting(macOS, both, "new.db")
	defer folder.open("base.db", os.O_WRONLY)()
	folder.expectWriting(macOS, both, both...)
}

func TestATimeInTheFutureDoesNotBlockIt(t *testing.T) {
	folder := database(t)
	folder.age("base.db", -idle)
	folder.expectWriting(macOS, base)
}

func TestWhatIsGoneIsFinished(t *testing.T) {
	database(t).expectWriting(macOS, []string{"none", "no folder/none", "base.db/none"})
}

func TestIfMacOSDoesNotTellItWaitsLonger(t *testing.T) {
	folder, silent := database(t), writers{"/not/there"}
	folder.expectWriting(silent, base, "base.db")
	folder.age("base.db", idle)
	folder.expectWriting(silent, base)
}

// What the script started has its output open, and goes on after the script was stopped.
func TestAnLsofThatHangsKeepsNobodyWaiting(t *testing.T) {
	folder := side{t, t.TempDir()}
	folder.write("lsof", "#!/bin/sh\ntouch '"+folder.path("started")+"'\nsleep 20\necho")
	noError(t, os.Chmod(folder.path("lsof"), 0o700))
	ctx, stop := context.WithCancel(t.Context())
	go func() {
		for _, err := os.Stat(folder.path("started")); err != nil; _, err = os.Stat(folder.path("started")) {
			time.Sleep(10 * time.Millisecond)
		}
		stop()
	}()
	if files, isKnown := (writers{folder.path("lsof")}).openForWriting(ctx); isKnown {
		t.Errorf("got %v", files)
	}
	if details, err := os.Stat(folder.path("started")); err != nil || time.Since(details.ModTime()) > 10*time.Second {
		t.Errorf("it waited too long, %v", err)
	}
}

func TestWhatLsofSays(t *testing.T) {
	said := strings.Join([]string{
		"p1", "fcwd", "a ", "D0x1000010", "i1", // a folder, and not open for anything
		"f3", "ar", "D0x1000010", "i2",
		"f4", "aw", "D0x1000010", "i3",
		"f5", "au", "D0xff000010", "i4",
		"p2", "f6", "aw", "i5", // no disk, so it is no file
		"f7", "aw", "Dx", "i6",
		"f8", "aw", "D0x1", "i7", "",
	}, "\n")
	got := writtenIn(said)
	expected := map[fileID]bool{{0x1000010, 3}: true, {0xff000010, 4}: true, {1, 7}: true}
	if !maps.Equal(got, expected) {
		t.Errorf("got %v", got)
	}
}

func TestACopyWaitsUntilTheProgramHasFinished(t *testing.T) {
	database(t)
	p := copies(t)
	p.mac.writeNow("base.db", "half of tuesday")
	p.mac.age("base.db", quiet)
	closeIt := p.mac.open("base.db", os.O_WRONLY)
	result := p.expectSync(2, 0)
	if !slices.Equal(result.Busy, base) || !strings.Contains(result.String(), "base.db follows when no program here") {
		t.Errorf("got %v", result)
	}
	p.server.expect("base.db", "monday")
	closeIt()
	if result := p.expectSync(3, 0); len(result.Busy) > 0 {
		t.Errorf("got %v", result)
	}
	p.server.expect("base.db", "half of tuesday")
	p.expectTold()
}

func TestAFolderOfCopiesChangesAsAWhole(t *testing.T) {
	p := copies(t)
	p.mac.write("tables/a", "a 2")
	p.mac.writeNow("tables/b", "half of b 2")
	if result := p.sync(); !slices.Equal(result.Busy, []string{"tables"}) {
		t.Errorf("got %v", result)
	}
	p.server.expect("tables/a", "a 1")
	p.mac.write("tables/b", "b 2")
	p.expectSync(3, 0)
	p.server.expect("tables/a", "a 2")
	p.server.expect("tables/b", "b 2")
}
