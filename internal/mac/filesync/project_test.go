package filesync

import (
	"encoding/json/v2"
	"errors"
	"io"
	"io/fs"
	"maps"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"
	"time"

	"github.com/dobosmarton/sleipnr/internal/exchange"
	"github.com/dobosmarton/sleipnr/internal/mac/config"
	"github.com/dobosmarton/sleipnr/internal/mac/memory"
	"github.com/dobosmarton/sleipnr/internal/sharing"
	"github.com/dobosmarton/sleipnr/internal/wire"
)

var longAgo = time.Unix(1_700_000_000, 0)

func noError(t *testing.T, err error) {
	t.Helper()
	if err != nil {
		t.Fatal(err)
	}
}

// side is the folder of a project on "this Mac" or on "the server".
type side struct {
	*testing.T
	folder string
}

func (s side) path(name string) string { return filepath.Join(s.folder, name) }

func (s side) write(name, contents string) {
	s.Helper()
	s.writeNow(name, contents)
	s.settle(name)
}

func (s side) writeNow(name, contents string) {
	s.Helper()
	noError(s.T, os.MkdirAll(filepath.Dir(s.path(name)), 0o700))
	noError(s.T, os.WriteFile(s.path(name), []byte(contents), 0o600))
}

// settle is as if it was written a while ago.
func (s side) settle(name string) {
	s.Helper()
	noError(s.T, os.Chtimes(s.path(name), longAgo, longAgo))
}

func (s side) remove(name string) {
	s.Helper()
	noError(s.T, os.RemoveAll(s.path(name)))
}

// moveAway leaves a link in its place, as an agent might do it.
func (s side) moveAway(name string) (moved string) {
	s.Helper()
	moved = filepath.Join(s.TempDir(), "moved")
	noError(s.T, os.Rename(s.path(name), moved))
	noError(s.T, os.Symlink(moved, s.path(name)))
	return moved
}

func (s side) expect(name, contents string) {
	s.Helper()
	if got, err := os.ReadFile(s.path(name)); err != nil || string(got) != contents {
		s.Errorf("%s has %q, %v", s.path(name), got, err)
	}
}

func (s side) expectNothingAt(name string) {
	s.Helper()
	if details, err := os.Lstat(s.path(name)); err == nil {
		s.Errorf("%s is there: %v", s.path(name), details.Mode())
	}
}

// pair is a project with one folder on both sides, and the sync between them.
type pair struct {
	*testing.T
	mac, server side
	files       config.Files
	project     *Project
	connection  *Connection
	told        []string
}

// connected has the real half of the server.
func connected(t *testing.T, sources ...config.Source) *pair {
	t.Helper()
	home := t.TempDir()
	files := config.Files{Name: "dev1", Folder: filepath.Join(home, "private")}
	list := sharing.List{}
	for _, source := range sources {
		name, err := source.FolderThere()
		noError(t, err)
		list[name] = source.Shared()
		if !slices.Contains(source.SharedFiles, sharing.Everything) {
			noError(t, os.MkdirAll(filepath.Join(home, "work", name, ".git"), 0o700))
		}
	}
	save(t, filepath.Join(home, "list.json"), list)
	name, err := sources[0].FolderThere()
	noError(t, err)
	p := &pair{
		T: t, mac: side{t, sources[0].FolderHere()}, server: side{t, filepath.Join(home, "work", name)}, files: files,
		connection: serve(t, exchange.New(filepath.Join(home, "work"), filepath.Join(home, "list.json")).Serve),
	}
	p.configure(sources...)
	p.project = New(files, "p1")
	return p
}

func (p *pair) configure(sources ...config.Source) {
	p.Helper()
	save(p.T, filepath.Join(p.files.Folder, "dev1.json"), map[string]any{
		"name": "dev1", "region": "eu-north-1", "admin_profile": "admin", "projects": []string{"p1"}, "sources": map[string]any{"p1": sources},
	})
}

// configureKeys is for a test that needs other ones than filled has.
func (p *pair) configureKeys(names ...string) {
	p.Helper()
	source := p.source()
	source.PrivateFiles = append([]string{".env"}, names...)
	p.configure(source)
	save(p.T, filepath.Join(p.server.folder, "../../list.json"), sharing.List{"app": source.Shared()})
}

func save(t *testing.T, path string, value any) {
	t.Helper()
	text, err := json.Marshal(value)
	noError(t, err)
	noError(t, os.MkdirAll(filepath.Dir(path), 0o700))
	noError(t, os.WriteFile(path, text, 0o600))
}

// serve connects to this half of a server.
func serve(t *testing.T, server func(io.Reader, io.Writer) error) *Connection {
	t.Helper()
	requests, toServer := io.Pipe()
	fromServer, answers := io.Pipe()
	go func() {
		err := server(requests, answers)
		_ = requests.CloseWithError(io.ErrClosedPipe)
		_ = answers.CloseWithError(errors.Join(io.EOF, err))
	}()
	hangUp := func() { _ = toServer.Close(); _ = fromServer.Close() }
	t.Cleanup(hangUp)
	connection := &Connection{toServer, wire.NewReader(fromServer), hangUp, answerWithin}
	noError(t, connection.greet())
	return connection
}

func (p *pair) sync() Result {
	p.Helper()
	return p.only(p.project.Sync(p.Context(), p.connection))
}

func (p *pair) compare() Result {
	p.Helper()
	return p.only(p.project.Compare(p.Context(), p.connection))
}

func (p *pair) only(report Report, err error) Result {
	p.Helper()
	noError(p.T, err)
	p.told = append(p.told, report.News...)
	if len(report.Results) != 1 {
		p.Fatalf("got %v", report.Results)
	}
	return report.Results[0]
}

// expectSync is without the reasons.
func (p *pair) expectSync(same, different int, refused ...string) Result {
	p.Helper()
	return p.expectResult(p.sync(), same, different, refused...)
}

func (p *pair) expectResult(got Result, same, different int, refused ...string) Result {
	p.Helper()
	names := slices.Sorted(maps.Keys(got.Refused))
	if got.Same != same || got.Different != different || !slices.Equal(names, refused) {
		p.Errorf("not %d, %d, %q: %s", same, different, refused, got)
	}
	return got
}

func (p *pair) expectTold(news ...string) {
	p.Helper()
	if len(p.told) != len(news) {
		p.Fatalf("it told %q", p.told)
	}
	for number, one := range news {
		if !strings.Contains(p.told[number], one) {
			p.Errorf("it told %q", p.told[number])
		}
	}
}

func (p *pair) store() memory.Store {
	return memory.In(p.files.Memory("p1", filepath.Base(p.server.folder)))
}

// expectOldVersions takes names, each with its contents behind it.
func (p *pair) expectOldVersions(expected ...string) {
	p.Helper()
	old := filepath.Join(p.files.Memory("p1", filepath.Base(p.server.folder)), "old versions")
	var found []string
	err := fs.WalkDir(os.DirFS(old), ".", func(name string, entry fs.DirEntry, err error) error {
		if err != nil || entry.IsDir() {
			return err
		}
		text, err := os.ReadFile(filepath.Join(old, name))
		_, name, _ = strings.Cut(name, "/")
		found = append(found, name+" "+string(text))
		return err
	})
	if err != nil && !errors.Is(err, fs.ErrNotExist) {
		p.Fatal(err)
	}
	slices.Sort(found)
	if !slices.Equal(found, expected) {
		p.Errorf("old versions: %q", found)
	}
}

func app(t *testing.T) config.Source {
	t.Helper()
	place := filepath.Join(t.TempDir(), "app")
	noError(t, os.Mkdir(place, 0o700))
	return config.Source{Place: place, PrivateFiles: []string{".env", "keys"}, SharedFiles: []string{"list.yaml", "notes"}}
}

// filled is the same on both sides.
func filled(t *testing.T) *pair {
	t.Helper()
	p := connected(t, app(t))
	for _, name := range []string{".env", "keys/one", "list.yaml", "notes/a.md", "notes/b.md"} {
		p.mac.write(name, name+" 1")
	}
	p.expectSync(5, 0)
	return p
}

func TestWhatIsOnlyHereGoesThere(t *testing.T) {
	p := filled(t)
	p.server.expect(".env", ".env 1")
	p.server.expect("notes/a.md", "notes/a.md 1")
	if details, err := os.Stat(p.server.path("list.yaml")); err != nil || !details.ModTime().Equal(longAgo) {
		t.Errorf("got %v, %v", details, err)
	}
	p.expectTold()
}

func TestAChangeThereComesBackAndTheOldVersionIsKept(t *testing.T) {
	p := filled(t)
	p.server.write("list.yaml", "from the agent")
	p.server.write("notes/deep/new.md", "a report")
	p.expectSync(6, 0)
	p.mac.expect("list.yaml", "from the agent")
	p.mac.expect("notes/deep/new.md", "a report")
	p.expectOldVersions("list.yaml list.yaml 1")
	p.expectTold()
}

func TestAChangeHereGoesThere(t *testing.T) {
	p := filled(t)
	p.mac.write("notes/a.md", "mine")
	p.expectSync(5, 0)
	p.server.expect("notes/a.md", "mine")
}

func TestAfterAChangeOnBothSidesYoursCountsAndBothAreKept(t *testing.T) {
	p := filled(t)
	p.mac.write("list.yaml", "mine")
	p.server.write("list.yaml", "from the agent")
	p.expectSync(5, 0)
	p.mac.expect("list.yaml", "mine")
	p.server.expect("list.yaml", "mine")
	p.expectOldVersions("list.yaml from the agent")
	p.expectTold("app: list.yaml changed on both sides")
}

func TestAFileThatIsJustBeingWrittenWaits(t *testing.T) {
	p := filled(t)
	p.server.writeNow("list.yaml", "half")
	p.expectSync(4, 1)
	p.mac.expect("list.yaml", "list.yaml 1")
}

func TestLookingChangesNothing(t *testing.T) {
	p := filled(t)
	p.server.write("list.yaml", "from the agent")
	p.expectResult(p.compare(), 4, 1)
	p.mac.expect("list.yaml", "list.yaml 1")
	p.server.expect("list.yaml", "from the agent")
}

func TestTheFirstLookLeavesNoTrace(t *testing.T) {
	p := connected(t, app(t))
	p.mac.write(".env", "1")
	p.expectResult(p.compare(), 0, 1)
	if _, err := os.Stat(filepath.Join(p.files.Folder, "shared")); err == nil {
		t.Error("it made a folder")
	}
}

func TestNothingElseLeavesThisMac(t *testing.T) {
	p := connected(t, app(t))
	p.mac.write("other.txt", "")
	p.mac.write("notes/.hidden", "")
	p.mac.write("notes/.DS_Store", "")
	noError(t, os.Symlink("/etc/hosts", p.mac.path("notes/link.md")))
	p.expectSync(0, 0)
	entries, err := os.ReadDir(p.server.folder)
	if err != nil || len(entries) != 1 {
		t.Errorf("got %v, %v", entries, err)
	}
}

func TestEachRepositoryGetsOnlyItsOwnKeys(t *testing.T) {
	var sources []config.Source
	for _, name := range []string{"one", "two", "three"} {
		mac := side{t, filepath.Join(t.TempDir(), name)}
		mac.write(".env", "key of "+name)
		sources = append(sources, config.Source{Place: mac.folder, PrivateFiles: []string{".env"}})
	}
	sources[2].PrivateFiles = nil
	p := connected(t, sources...)
	report, err := p.project.Sync(t.Context(), p.connection)
	if err != nil || len(report.Results) != 2 {
		t.Fatalf("got %v, %v", report, err)
	}
	work := side{t, filepath.Dir(p.server.folder)}
	work.expect("one/.env", "key of one")
	work.expect("two/.env", "key of two")
	work.expectNothingAt("three/.env")
}

func TestOnlyTheNamedFileLeavesAFolderThatIsNoProject(t *testing.T) {
	keys := side{t, t.TempDir()}
	keys.write(".env", "key of app")
	keys.write("other.env", "not for app")
	p := connected(t, config.Source{
		Place: "https://example.com/me/app.git", Folder: keys.folder, PrivateFiles: []string{".env"},
	})
	p.expectSync(1, 0)
	p.server.expect(".env", "key of app")
	p.server.expectNothingAt("other.env")
}

// One folder of a project must not keep the others waiting.
func TestAProblemWithOneFolderDoesNotStopTheOthers(t *testing.T) {
	gone := app(t)
	gone.Place = filepath.Join(t.TempDir(), "gone")
	other := app(t)
	p := connected(t, other, gone)
	p.configure(gone, other)
	p.mac.write(".env", "1")
	report, err := p.project.Sync(t.Context(), p.connection)
	if err == nil || !strings.Contains(err.Error(), "isn't on this Mac") || len(report.Results) != 1 {
		t.Errorf("got %v, %v", report, err)
	}
	p.server.expect(".env", "1")
}

// It would otherwise look as if the others were the same.
func TestWhenTheServerGoesToSleepNoOtherFolderIsTried(t *testing.T) {
	one, other := app(t), app(t)
	other.Place = filepath.Join(filepath.Dir(other.Place), "other")
	p := connected(t, one, other)
	p.mac.write(".env", "1")
	looked, err := p.connection.look()
	noError(t, err)
	text, err := json.Marshal(wire.Looked{Folders: looked})
	noError(t, err)
	report, err := p.project.Sync(t.Context(), answering(t, string(text)+"\n"))
	expectBrokeOff(t, err, "")
	if strings.Contains(err.Error(), "other") || len(report.Results) > 0 {
		t.Errorf("got %v, %v", report, err)
	}
}

// overheard shows a test each request before it leaves. An error stops it.
type overheard struct {
	io.Writer
	before func(request string) error
}

func (o overheard) Write(message []byte) (int, error) {
	if err := o.before(string(message)); err != nil {
		return 0, err
	}
	return o.Writer.Write(message)
}

// syncUntil ends the connection after so many files have arrived on the server.
func (p *pair) syncUntil(files int) {
	p.Helper()
	whole := p.connection.requests
	p.connection.requests = overheard{whole, func(request string) error {
		if strings.Contains(request, `"do":"put"`) {
			files--
		}
		if files < 0 {
			return io.ErrClosedPipe
		}
		return nil
	}}
	report, err := p.project.Sync(p.Context(), p.connection)
	expectBrokeOff(p.T, err, "")
	p.told = append(p.told, report.News...)
	p.connection.requests = whole
}

func TestWhatMovedBeforeAProblemIsRemembered(t *testing.T) {
	p := filled(t)
	p.server.write("notes/0.md", "from the agent")
	p.mac.write("notes/b.md", "mine")
	p.syncUntil(0)
	p.mac.expect("notes/0.md", "from the agent")
	p.server.expect("notes/b.md", "notes/b.md 1")
	// It would otherwise come back, like a new file.
	p.mac.remove("notes/0.md")
	p.expectSync(5, 0)
	p.mac.expectNothingAt("notes/0.md")
	p.server.expectNothingAt("notes/0.md")
	p.server.expect("notes/b.md", "mine")
}

func TestWhatASyncDidNotGetToStaysKnown(t *testing.T) {
	p := filled(t)
	p.server.write("notes/x.sh", "echo")
	p.server.write("notes/y.md", "#!/bin/sh\n")
	p.expectSync(5, 0, "notes/x.sh", "notes/y.md")
	p.mac.write("notes/b.md", "mine")
	p.syncUntil(0)
	var asked []string
	p.connection.requests = overheard{p.connection.requests, func(request string) error {
		asked = append(asked, request)
		return nil
	}}
	p.expectSync(5, 0, "notes/x.sh", "notes/y.md")
	p.expectTold("notes/x.sh", "notes/y.md")
	if all := strings.Join(asked, ""); strings.Contains(all, `"do":"get"`) {
		t.Errorf("it asked again for the program: %s", all)
	}
}

// Somebody else syncs between our look at the server and our turn.
func TestWhileItWaitsForItsTurnNothingGetsOld(t *testing.T) {
	p := filled(t)
	p.mac.write("notes/new.md", "mine")
	done := make(chan error, 1)
	noError(t, memory.OneAtATime(t.Context(), p.files.OfProject("p1"), func() error {
		go func() {
			_, err := p.project.Sync(t.Context(), p.connection)
			done <- err
		}()
		time.Sleep(50 * time.Millisecond)
		p.server.write("notes/new.md", "mine")
		last, err := p.store().Recall()
		noError(t, err)
		last.Files["notes/new.md"] = sharing.Fingerprint([]byte("mine"))
		return p.store().Remember(last)
	}))
	noError(t, <-done)
	p.mac.expect("notes/new.md", "mine")
	p.expectOldVersions()
}

func TestEachSyncForgetsVersionsThatAreTooOld(t *testing.T) {
	p := filled(t)
	_, err := p.store().Keep("list.yaml", []byte("old"), time.Now().AddDate(0, -2, 0))
	noError(t, err)
	p.expectOldVersions("list.yaml old")
	p.expectSync(5, 0)
	p.expectOldVersions()
}

func TestWithoutTheFolderOnThisMacNothingHappens(t *testing.T) {
	p := filled(t)
	noError(t, os.Rename(p.mac.folder, p.mac.folder+" moved"))
	if _, err := p.project.Sync(t.Context(), p.connection); err == nil || !strings.Contains(err.Error(), "isn't on this Mac") {
		t.Errorf("got %v", err)
	}
	p.server.expect("list.yaml", "list.yaml 1")
}

func TestAFolderThatCanNotBeReadLooksNotDeleted(t *testing.T) {
	p := filled(t)
	noError(t, os.Chmod(p.mac.path("notes"), 0))
	t.Cleanup(func() { noError(t, os.Chmod(p.mac.path("notes"), 0o700)) })
	if _, err := p.project.Sync(t.Context(), p.connection); !errors.Is(err, fs.ErrPermission) {
		t.Errorf("got %v", err)
	}
	p.server.expect("notes/a.md", "notes/a.md 1")
}

// The program runs for days, and only reads what changed.
func TestItRemembersWhatItHasRead(t *testing.T) {
	p := filled(t)
	watch := p.project.watches[p.mac.folder]
	p.expectSync(5, 0)
	if watch == nil || p.project.watches[p.mac.folder] != watch {
		t.Errorf("got %p after %p", p.project.watches[p.mac.folder], watch)
	}
}

func TestAfterNothingHappenedItWritesNothing(t *testing.T) {
	p := filled(t)
	path := filepath.Join(p.files.Memory("p1", "app"), "last-sync.json")
	noError(t, os.Chtimes(path, longAgo, longAgo))
	p.expectSync(5, 0)
	if details, err := os.Stat(path); err != nil || !details.ModTime().Equal(longAgo) {
		t.Errorf("got %v, %v", details, err)
	}
}
