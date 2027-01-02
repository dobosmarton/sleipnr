package filesync

import (
	"fmt"
	"io"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"testing"
	"time"

	"github.com/dobosmarton/sleipnr/internal/mac/config"
	"github.com/dobosmarton/sleipnr/internal/sharing"
)

func TestKeysNeverComeBack(t *testing.T) {
	p := filled(t)
	p.server.write(".env", "changed")
	p.server.write("keys/two", "new")
	p.expectSync(5, 0)
	p.mac.expect(".env", ".env 1")
	p.server.expect(".env", ".env 1")
	p.mac.expectNothingAt("keys/two")
	p.expectTold("app: .env changed on the server. Your version replaced it.")
}

func TestAKeyThatIsGoneHereStaysThere(t *testing.T) {
	p := filled(t)
	p.mac.remove(".env")
	p.expectSync(4, 0)
	p.mac.expectNothingAt(".env")
	p.server.expect(".env", ".env 1")
}

func TestAKeyThatIsGoneFromAFolderHereIsGoneThereToo(t *testing.T) {
	p := filled(t)
	p.mac.write("keys/two", "2")
	p.expectSync(6, 0)
	p.mac.remove("keys/two")
	p.expectSync(5, 0)
	p.server.expectNothingAt("keys/two")
}

// You only have to know it if something was there that an agent wrote.
func TestSendingAKeyAgainIsNoNews(t *testing.T) {
	p := filled(t)
	p.server.remove(".env")
	p.server.remove("keys/one")
	p.expectSync(5, 0)
	p.server.expect(".env", ".env 1")
	p.server.expect("keys/one", "keys/one 1")
	p.expectTold()
	p = connected(t, app(t))
	p.mac.write(".env", "mine")
	p.server.write(".env", "somebody else's")
	p.expectSync(1, 0)
	p.server.expect(".env", "mine")
	p.expectTold()
}

func copies(t *testing.T) *pair {
	t.Helper()
	p := connected(t, config.Source{Place: filepath.Join(t.TempDir(), "app"), CopiedFiles: []string{"base.db", "tables"}})
	p.mac.write("base.db", "monday")
	p.mac.write("tables/a", "a 1")
	p.mac.write("tables/b", "b 1")
	p.expectSync(3, 0)
	return p
}

func TestAnAgentCanWorkWithACopyUntilTheNextVersion(t *testing.T) {
	p := copies(t)
	p.server.write("base.db", "from the agent")
	for range 2 {
		p.expectSync(2, 0)
		p.expectResult(p.compare(), 2, 0)
		p.server.expect("base.db", "from the agent")
	}
	p.mac.write("base.db", "tuesday")
	p.expectSync(3, 0)
	p.server.expect("base.db", "tuesday")
	p.mac.expect("base.db", "tuesday")
	p.expectTold("app: base.db changed on the server. Your version replaced it.")
}

func TestACopyNeverComesBack(t *testing.T) {
	p := copies(t)
	p.server.write("tables/new", "from the agent")
	p.server.write("tables/a", "from the agent")
	p.sync()
	p.mac.expectNothingAt("tables/new")
	p.mac.expect("tables/a", "a 1")
}

func TestACopyThatIsGoneThereIsSentAgain(t *testing.T) {
	p := copies(t)
	p.server.remove("base.db")
	p.server.remove("tables/a")
	p.expectSync(3, 0)
	p.server.expect("base.db", "monday")
	p.server.expect("tables/a", "a 1")
}

func TestACopyCanBeLargerThanWhatComesBack(t *testing.T) {
	for size, arrives := range map[int64]bool{sharing.MaxFileBytes + 100: true, sharing.MaxOneWayBytes + 1: false} {
		p := copies(t)
		noError(t, os.Truncate(p.mac.path("base.db"), size))
		p.mac.settle("base.db")
		if _, isRefused := p.sync().Refused["base.db"]; isRefused == arrives {
			t.Errorf("%d bytes: refused is %t", size, isRefused)
		}
		if there, err := os.Stat(p.server.path("base.db")); err != nil || (there.Size() == size) != arrives {
			t.Errorf("%d bytes: got %v, %v", size, there, err)
		}
	}
}

func TestWhatCouldRunStaysOnTheServer(t *testing.T) {
	for _, one := range []struct{ name, contents, reason string }{
		{"notes/run.md", "#!/bin/sh\n", "program"},
		{"notes/run.sh", "echo", "kind of file"},
		{"notes/Makefile", "all:", "kind of file"},
	} {
		p := filled(t)
		p.server.write(one.name, one.contents)
		for range 2 {
			if result := p.expectSync(5, 0, one.name); !strings.Contains(result.Refused[one.name], one.reason) {
				t.Errorf("got %v", result)
			}
		}
		p.mac.expectNothingAt(one.name)
		p.expectTold("app: " + one.name + " stays on the server")
	}
}

// Otherwise an agent could let this Mac load the same large file every three seconds.
func TestAProgramComesOnlyOnce(t *testing.T) {
	p := filled(t)
	p.server.write("notes/run.md", "#!/bin/sh\n")
	p.sync()
	var requests strings.Builder
	p.connection.requests = io.MultiWriter(p.connection.requests, &requests)
	remembered, err := p.store().Recall()
	if err != nil || len(remembered.Programs) != 1 || remembered.Programs[0] != sharing.Fingerprint([]byte("#!/bin/sh\n")) {
		t.Fatalf("got %v, %v", remembered.Programs, err)
	}
	p.sync()
	if again, err := p.store().Recall(); err != nil || !again.Equal(remembered) {
		t.Errorf("got %v, %v", again, err)
	}
	if !strings.Contains(requests.String(), `"look"`) || strings.Contains(requests.String(), `"get"`) {
		t.Errorf("it asked for %s", requests.String())
	}
}

func TestHiddenAndOtherFilesAreNotEvenConsidered(t *testing.T) {
	for _, name := range []string{"notes/.git/hooks/pre-commit", "notes/.x", "a.txt"} {
		p := filled(t)
		p.server.write(name, "echo")
		p.expectSync(5, 0)
		p.mac.expectNothingAt(name)
	}
}

func TestALinkOnTheServerIsNotFollowed(t *testing.T) {
	p := filled(t)
	noError(t, os.Symlink(p.files.Folder, p.server.path("notes/link")))
	noError(t, os.Symlink(filepath.Join(p.files.Folder, "dev1.json"), p.server.path("notes/link.md")))
	p.expectSync(5, 0)
	p.mac.expectNothingAt("notes/link.md")
	p.mac.expectNothingAt("notes/link")
}

// A link inside of a shared folder is never followed either, and only holds back what is behind it.
func TestALinkOnThisMacOnlyHoldsBackWhatIsBehindIt(t *testing.T) {
	p := filled(t)
	outside := side{t, t.TempDir()}
	noError(t, os.Symlink(outside.folder, p.mac.path("notes/deep")))
	p.server.write("notes/deep/new.md", "from the agent")
	p.server.write("notes/z.md", "z")
	for range 2 {
		if result := p.expectSync(6, 0, "notes/deep/new.md"); result.Refused["notes/deep/new.md"] != isBehindLink {
			t.Errorf("got %v", result)
		}
	}
	outside.expectNothingAt("new.md")
	p.mac.expect("notes/z.md", "z")
	p.expectTold("app: notes/deep/new.md stays on the server, because there is a link")
}

func TestALinkOnTheServerOnlyHoldsBackWhatIsBehindIt(t *testing.T) {
	p := filled(t)
	noError(t, os.Symlink(t.TempDir(), p.server.path("notes/deep")))
	p.mac.write("notes/deep/new.md", "mine")
	p.mac.write("notes/z.md", "z")
	p.expectSync(6, 1)
	p.server.expect("notes/z.md", "z")
}

func TestAFileAndAFolderCanChangePlaces(t *testing.T) {
	p := filled(t)
	p.server.remove("notes/a.md")
	p.server.write("notes/a.md/new.md", "from the agent")
	p.expectSync(5, 0)
	p.mac.expect("notes/a.md/new.md", "from the agent")
	p.expectOldVersions("notes/a.md notes/a.md 1")
	p.server.remove("notes/a.md")
	p.server.write("notes/a.md", "a file again")
	// The empty folder is still there.
	if result := p.expectSync(4, 0, "notes/a.md"); result.Refused["notes/a.md"] != isFileAndFolder {
		t.Errorf("got %v", result)
	}
	p.mac.remove("notes/a.md")
	p.expectSync(5, 0)
	p.mac.expect("notes/a.md", "a file again")
}

// The two names are one file for macOS, so the old one has to go first.
func TestANameCanChangeOnlyInItsCase(t *testing.T) {
	p := filled(t)
	p.server.remove("notes/b.md")
	p.server.write("notes/B.md", "from the agent")
	p.expectSync(5, 0)
	p.mac.expect("notes/B.md", "from the agent")
	entries, err := os.ReadDir(p.mac.path("notes"))
	if err != nil || len(entries) != 2 || entries[0].Name() != "B.md" {
		t.Errorf("got %v, %v", entries, err)
	}
	p.expectTold()
}

// The server's version would be lost if yours replaced it there.
func TestAfterAChangeOnBothSidesNothingIsSentIfTheOtherOneCanNotCome(t *testing.T) {
	p := filled(t)
	p.server.write("notes/a.md", "#!/bin/sh\n")
	p.expectSync(4, 0, "notes/a.md")
	p.mac.write("notes/a.md", "mine")
	for range 2 {
		if result := p.expectSync(4, 0, "notes/a.md"); !strings.Contains(result.Refused["notes/a.md"], "Yours isn't sent either") {
			t.Errorf("got %v", result)
		}
	}
	p.server.expect("notes/a.md", "#!/bin/sh\n")
	p.mac.expect("notes/a.md", "mine")
	p.expectTold("because it is a program.", "Yours isn't sent either")
}

// More of them would be an error at the next look, until somebody cleans up here.
func TestAFolderDoesNotGetMoreFilesThanItCanShare(t *testing.T) {
	here := map[string]string{}
	for number := range sharing.MaxFiles {
		here[fmt.Sprintf("notes/%d.md", number)] = "a"
	}
	full := transfer{shared: shared{BothWays: []string{"notes"}}, here: here}
	if problem, err := full.problem("notes/new.md", "b"); err != nil || problem != isOneTooMany {
		t.Errorf("got %q, %v", problem, err)
	}
}

func TestOneSyncCanNotFillTheDisk(t *testing.T) {
	p := filled(t)
	p.project.maxSizeHere = 2_000
	for number := range 20 {
		p.server.write("notes/"+strconv.Itoa(number)+".md", strings.Repeat("x", 1_000))
	}
	if result := p.sync(); !strings.Contains(result.Refused["notes/9.md"], "too much space") {
		t.Errorf("got %v", result)
	}
	entries, err := os.ReadDir(p.mac.path("notes"))
	if err != nil || len(entries) > 2+2 {
		t.Errorf("got %d files, %v", len(entries), err)
	}
}

// They are never thrown away early, or an agent could get rid of them.
func TestTheOldVersionsCanNotFillTheDiskEither(t *testing.T) {
	p := filled(t)
	path, err := p.store().Keep("large", nil, time.Now())
	noError(t, err)
	noError(t, os.Truncate(path, 2<<30))
	p.server.write("list.yaml", "from the agent")
	if result := p.expectSync(4, 0, "list.yaml"); !strings.Contains(result.Refused["list.yaml"], "too much space") {
		t.Errorf("got %v", result)
	}
	p.mac.expect("list.yaml", "list.yaml 1")
}

// There is room for one more, and not for two.
func TestWhatOneSyncKeepsCountsAtOnce(t *testing.T) {
	p := filled(t)
	path, err := p.store().Keep("large", nil, time.Now())
	noError(t, err)
	room, err := p.store().Room()
	noError(t, err)
	noError(t, os.Truncate(path, room))
	p.server.write("list.yaml", "from the agent")
	p.server.write("notes/a.md", "from the agent")
	p.expectSync(4, 0, "notes/a.md")
	p.mac.expect("list.yaml", "from the agent")
	p.mac.expect("notes/a.md", "notes/a.md 1")
}

func TestNothingThatArrivesCanBeStarted(t *testing.T) {
	p := filled(t)
	p.server.write("notes/new.md", "")
	noError(t, os.Chmod(p.server.path("notes/new.md"), 0o777))
	p.sync()
	if details, err := os.Stat(p.mac.path("notes/new.md")); err != nil || details.Mode() != 0o600 {
		t.Errorf("got %v, %v", details, err)
	}
}

// Somebody changes the file here after the look, and before the one from the server takes its place.
func TestAChangeInTheMeantimeIsNeverLost(t *testing.T) {
	p := filled(t)
	p.server.write("notes/a.md", "from the agent")
	p.server.remove("notes/b.md")
	seen := p.lookFirst(func() {
		p.mac.writeNow("notes/a.md", "mine")
		p.mac.writeNow("notes/b.md", "mine too")
	})
	if seen.Different != 2 {
		t.Errorf("got %v", seen)
	}
	p.mac.expect("notes/a.md", "mine")
	p.mac.expect("notes/b.md", "mine too")
	p.expectOldVersions()
}

// What the look saw was complete. What is there now may not be.
func TestOnlyWhatTheLookSawMoves(t *testing.T) {
	p := filled(t)
	p.mac.write(".env", "new")
	p.server.write("notes/a.md", "from the agent")
	p.lookFirst(func() {
		p.mac.writeNow(".env", "half")
		p.server.writeNow("notes/a.md", "half")
	})
	p.server.expect(".env", ".env 1")
	p.mac.expect("notes/a.md", "notes/a.md 1")
	p.expectOldVersions()
}

// lookFirst lets something happen between the look of a sync and its transfer.
func (p *pair) lookFirst(then func()) Result {
	p.Helper()
	there, err := p.connection.look()
	noError(p.T, err)
	source := p.source()
	root, err := os.OpenRoot(source.FolderHere())
	noError(p.T, err)
	defer func() { noError(p.T, root.Close()) }()
	remembered, err := p.store().Recall()
	noError(p.T, err)
	here, err := new(sharing.Watch).Look(root, source.Shared())
	noError(p.T, err)
	comparison, err := compare(sharedOf(source), here, nil, there["app"], remembered)
	noError(p.T, err)
	then()
	t := transfer{
		comparison: comparison, server: p.connection, store: p.store(), root: root, folder: "app",
		maxSizeHere: maxBytesHere, tell: func(string) {}, remembered: remembered,
	}
	noError(p.T, t.run())
	return comparison.result(t.refused)
}
