package filesync

import (
	"os"
	"slices"
	"strings"
	"testing"

	"github.com/dobosmarton/sleipnr/internal/mac/config"
	"github.com/dobosmarton/sleipnr/internal/mac/memory"
	"github.com/dobosmarton/sleipnr/internal/sharing"
	"github.com/dobosmarton/sleipnr/internal/wire"
)

func TestInsideAFolderADeletionCountsOnTheOtherSideToo(t *testing.T) {
	p := filled(t)
	p.server.remove("notes/a.md")
	p.mac.remove("notes/b.md")
	p.expectSync(3, 0)
	p.mac.expectNothingAt("notes/a.md")
	p.server.expectNothingAt("notes/b.md")
	p.expectOldVersions("notes/a.md notes/a.md 1")
}

func TestAChangeCountsMoreThanADeletion(t *testing.T) {
	p := filled(t)
	p.server.remove("notes/a.md")
	p.mac.write("notes/a.md", "mine")
	p.mac.remove("notes/b.md")
	p.server.write("notes/b.md", "from the agent")
	p.expectSync(5, 0)
	p.server.expect("notes/a.md", "mine")
	p.mac.expect("notes/b.md", "from the agent")
}

func TestWhatIsGoneAsAWholeComesBack(t *testing.T) {
	for _, which := range []func(*pair) side{func(p *pair) side { return p.mac }, func(p *pair) side { return p.server }} {
		p := filled(t)
		cleaned := which(p)
		cleaned.remove("notes")
		cleaned.remove("list.yaml")
		p.expectSync(5, 0)
		cleaned.expect("notes/a.md", "notes/a.md 1")
		cleaned.expect("list.yaml", "list.yaml 1")
	}
}

func TestANewServerGetsEverything(t *testing.T) {
	p := filled(t)
	noError(t, os.RemoveAll(p.server.folder))
	noError(t, os.MkdirAll(p.server.path(".git"), 0o700))
	noError(t, os.Mkdir(p.server.path("notes"), 0o700))
	p.expectSync(5, 0)
	p.server.expect("notes/a.md", "notes/a.md 1")
	p.mac.expect("notes/a.md", "notes/a.md 1")
}

func TestAFileThatGotTooLargeLooksNotDeleted(t *testing.T) {
	p := filled(t)
	noError(t, os.Truncate(p.server.path("notes/a.md"), sharing.MaxFileBytes+1))
	p.server.settle("notes/a.md")
	for range 2 {
		if result := p.expectSync(4, 0, "notes/a.md"); !strings.Contains(result.Refused["notes/a.md"], "for its size") {
			t.Errorf("got %v", result)
		}
	}
	p.mac.expect("notes/a.md", "notes/a.md 1")
	p.expectTold("app: notes/a.md isn't synced")
}

// An agent may only have moved it.
func TestWhatALinkReplacedLooksNotDeleted(t *testing.T) {
	for name, same := range map[string]int{"notes": 3, "list.yaml": 4} {
		p := filled(t)
		p.server.moveAway(name)
		p.mac.write(".env", "new")
		for range 2 {
			if result := p.expectSync(same, 0, name); result.Refused[name] != "it is a link on the server" {
				t.Errorf("got %v", result)
			}
		}
		for _, one := range []string{"notes/a.md", "notes/b.md", "list.yaml"} {
			p.mac.expect(one, one+" 1")
		}
		p.server.expect(".env", "new")
		p.expectTold("app: " + name + " isn't synced: it is a link on the server.")
	}
}

func TestAfterTheLinkItGoesOnAsBefore(t *testing.T) {
	p := filled(t)
	moved := p.server.moveAway("notes")
	p.sync()
	p.server.remove("notes")
	noError(t, os.Rename(moved, p.server.path("notes")))
	p.server.write("notes/a.md", "from the agent")
	p.expectSync(5, 0)
	p.mac.expect("notes/a.md", "from the agent")
	p.expectOldVersions("notes/a.md notes/a.md 1")
}

func TestALinkOnThisMacDeletesNothingThere(t *testing.T) {
	p := filled(t)
	p.mac.moveAway("notes")
	if result := p.expectSync(3, 0, "notes"); result.Refused["notes"] != "it is a link on this Mac" {
		t.Errorf("got %v", result)
	}
	p.server.expect("notes/a.md", "notes/a.md 1")
}

func TestAnOlderListOnTheServerStopsTheSync(t *testing.T) {
	for _, add := range []func(*config.Source){
		func(source *config.Source) { source.PrivateFiles = append(source.PrivateFiles, "another") },
		func(source *config.Source) { source.SharedFiles = append(source.SharedFiles, "another") },
	} {
		p := filled(t)
		source := p.source()
		add(&source)
		p.configure(source)
		p.mac.write("another", "1")
		if _, err := p.project.Sync(t.Context(), p.connection); err == nil || !strings.Contains(err.Error(), "older list") {
			t.Errorf("got %v", err)
		}
		p.server.expectNothingAt("another")
	}
}

// An agent can make the server say anything.
func TestOnlyWhatIsSharedCountsFromTheServer(t *testing.T) {
	shared := shared{ToServer: []string{".env"}, BothWays: []string{"notes"}}
	there := wire.Folder{
		ID: "1", ToServer: shared.ToServer, BothWays: shared.BothWays,
		Files:   map[string]string{"notes/a.md": "a", "other": "b", "../out": "c"},
		Links:   []string{"other", "."},
		LeftOut: map[string]string{"another": "secret", "notes/b.md": "secret"},
	}
	c, err := compare(shared, sharing.Look{Files: map[string]string{"notes/c.md": "c"}}, nil, there, memory.Memory{})
	noError(t, err)
	if !slices.Equal(c.names, []string{"notes/a.md", "notes/b.md", "notes/c.md"}) {
		t.Errorf("got %q", c.names)
	}
	if len(c.leftOut) != 1 || strings.Contains(c.leftOut["notes/b.md"], "secret") {
		t.Errorf("got %q", c.leftOut)
	}
}

func TestWhatIsTooLargeOnBothSidesIsNotTheSame(t *testing.T) {
	p := filled(t)
	for _, one := range []side{p.mac, p.server} {
		noError(t, os.Truncate(one.path("notes/a.md"), sharing.MaxFileBytes+1))
		one.settle("notes/a.md")
	}
	p.expectSync(4, 0, "notes/a.md")
}

func (p *pair) source() config.Source {
	p.Helper()
	server, err := p.files.Server()
	noError(p.T, err)
	return server.Sources["p1"][0]
}

// Next to the code, for data that isn't inside a repository there.
func whole(t *testing.T) *pair {
	t.Helper()
	p := connected(t, config.Source{Place: t.TempDir(), SharedFiles: []string{sharing.Everything}})
	p.mac.write("list.yaml", "list 1")
	p.mac.write("notes/a.yaml", "a 1")
	p.mac.write(".git/config", "")
	p.mac.write(".env", "key")
	p.expectSync(2, 0)
	return p
}

func TestAWholeFolderArrivesWithoutItsHiddenFiles(t *testing.T) {
	p := whole(t)
	p.server.expect("list.yaml", "list 1")
	p.server.expect("notes/a.yaml", "a 1")
	p.server.expectNothingAt(".env")
	p.server.expectNothingAt(".git")
}

func TestChangesNewFilesAndDeletionsInAWholeFolderComeBack(t *testing.T) {
	p := whole(t)
	p.server.write("list.yaml", "from the agent")
	p.server.write("new/b.yaml", "b")
	p.server.remove("notes/a.yaml")
	p.expectSync(2, 0)
	p.mac.expect("list.yaml", "from the agent")
	p.mac.expect("new/b.yaml", "b")
	p.mac.expectNothingAt("notes/a.yaml")
	p.expectOldVersions("list.yaml list 1", "notes/a.yaml a 1")
}

func TestAWholeFolderThatIsGoneThereComesBack(t *testing.T) {
	p := whole(t)
	noError(t, os.RemoveAll(p.server.folder))
	p.expectSync(2, 0)
	p.server.expect("notes/a.yaml", "a 1")
	p.mac.expect("notes/a.yaml", "a 1")
}

func TestALinkToAWholeFolderDeletesNothingHere(t *testing.T) {
	p := whole(t)
	p.server.moveAway("")
	if result := p.expectSync(0, 0, "the whole folder"); result.Refused["the whole folder"] != "it is a link on the server" {
		t.Errorf("got %v", result)
	}
	p.mac.expect("list.yaml", "list 1")
	p.mac.expect("notes/a.yaml", "a 1")
}

func TestARepositoryThatAnAgentMakesThereStaysThere(t *testing.T) {
	p := whole(t)
	p.server.write(".git/config", "from the agent")
	p.server.remove("notes/a.yaml")
	p.expectSync(1, 0)
	p.mac.expect(".git/config", "")
}

func TestANameThatIsNotAllowedDoesNotBlockTheRest(t *testing.T) {
	for _, which := range []func(*pair) side{func(p *pair) side { return p.mac }, func(p *pair) side { return p.server }} {
		p := whole(t)
		which(p).write("two\nlines.yaml", "")
		which(p).write("list.yaml", "new")
		p.expectSync(2, 0, `"two\nlines.yaml"`)
	}
}
