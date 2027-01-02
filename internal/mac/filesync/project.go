// Package filesync is the Mac's half of the sync of shared files. It compares both sides, decides
// what follows for each file, and moves the files.
//
// The server's half is internal/exchange. The rules for which files are shared are in
// internal/sharing, and both halves use them.
package filesync

import (
	"context"
	"errors"
	"fmt"
	"maps"
	"os"
	"slices"
	"time"

	"github.com/dobosmarton/sleipnr/internal/mac/config"
	"github.com/dobosmarton/sleipnr/internal/mac/memory"
	"github.com/dobosmarton/sleipnr/internal/sharing"
	"github.com/dobosmarton/sleipnr/internal/wire"
)

// Project keeps the shared files of one project the same on both sides.
type Project struct {
	files   config.Files
	name    string
	writers writers
	// What the sync that runs now has found out.
	news []string
	// What it has read already, by the folder on this Mac. There are others for the limited keys.
	watches, keyWatches map[string]*sharing.Watch
	maxSizeHere         int64
}

// New syncs nothing yet.
func New(files config.Files, project string) *Project {
	return &Project{
		files: files, name: project, writers: writers{lsof},
		watches: map[string]*sharing.Watch{}, keyWatches: map[string]*sharing.Watch{}, maxSizeHere: maxBytesHere,
	}
}

// Sync has a result for each folder that it could sync, also if there was a problem with another.
func (p *Project) Sync(ctx context.Context, server *Connection) (report Report, err error) {
	sources, err := p.sources()
	if err != nil {
		return Report{}, err
	}
	err = memory.OneAtATime(ctx, p.files.OfProject(p.name), func() error {
		report.Results, err = p.each(server, sources, func(f folder, there wire.Folder) (Result, error) {
			return f.sync(ctx, server, there)
		})
		return err
	})
	report.News, p.news = p.news, nil
	return report, err
}

// Compare only looks, and changes nothing.
func (p *Project) Compare(ctx context.Context, server *Connection) (Report, error) {
	sources, err := p.sources()
	if err != nil {
		return Report{}, err
	}
	results, err := p.each(server, sources, func(f folder, there wire.Folder) (Result, error) {
		return f.compare(ctx, there)
	})
	return Report{Results: results}, err
}

func (p *Project) sources() ([]config.Source, error) {
	server, err := p.files.Server()
	if err != nil {
		return nil, err
	}
	return server.Sharing(p.name)
}

// each looks at the server itself. A sync has to wait for its turn before that: what it saw would
// otherwise be from before the sync that it waited for, and new files would look like deleted ones.
func (p *Project) each(
	server *Connection, sources []config.Source, do func(folder, wire.Folder) (Result, error),
) ([]Result, error) {
	there, err := server.look()
	if err != nil {
		return nil, err
	}
	var results []Result
	var problems []error
	for _, source := range sources {
		result, err := p.one(source, there, do)
		if errors.Is(err, errBrokeOff) {
			return results, err
		}
		if err != nil {
			problems = append(problems, err)
			continue
		}
		results = append(results, result)
	}
	return results, errors.Join(problems...)
}

func (p *Project) one(source config.Source, there map[string]wire.Folder, do func(folder, wire.Folder) (Result, error)) (_ Result, err error) {
	name, err := source.FolderThere()
	if err != nil {
		return Result{}, err
	}
	other, isThere := there[name]
	if !isThere {
		return Result{}, fmt.Errorf("%s isn't on the server yet", name)
	}
	place := source.FolderHere()
	root, err := os.OpenRoot(place)
	if err != nil {
		return Result{}, fmt.Errorf("%s isn't on this Mac, so its files aren't shared: %w", place, err)
	}
	defer func() { err = errors.Join(err, root.Close()) }()
	if p.watches[place] == nil {
		p.watches[place], p.keyWatches[place] = &sharing.Watch{}, &sharing.Watch{}
	}
	result, err := do(folder{
		Project: p, name: name, root: root, shared: sharedOf(source), keys: source.PrivateFiles,
		watch: p.watches[place], keyWatch: p.keyWatches[place], store: memory.In(p.files.Memory(p.name, name)),
	}, other)
	if err != nil {
		return Result{}, fmt.Errorf("%s can't share its files: %w", name, err)
	}
	result.Folder = name
	return result, nil
}

// folder is one project folder on this Mac. Its name is the one on the server.
type folder struct {
	*Project
	name            string
	root            *os.Root
	shared          shared
	keys            []string
	watch, keyWatch *sharing.Watch
	store           memory.Store
}

func (f folder) tell(news string) { f.news = append(f.news, f.name+": "+news) }

func (f folder) compare(ctx context.Context, there wire.Folder) (Result, error) {
	remembered, err := f.store.Recall()
	if err != nil {
		return Result{}, err
	}
	seen, err := f.look(ctx, there, remembered)
	if err != nil {
		return Result{}, err
	}
	return seen.result(joined(remembered.Refused, seen.standIns.lost)), nil
}

// seen is a comparison with what only matters on this Mac.
type seen struct {
	comparison
	standIns standIns
	sizeHere int64
}

func (f folder) look(ctx context.Context, there wire.Folder, remembered memory.Memory) (seen, error) {
	here, err := f.watch.Look(f.root, f.shared.Folder)
	if err != nil {
		return seen{}, err
	}
	keys, err := findStandIns(f.root, f.keyWatch, f.keys, remembered.StandIns)
	if err != nil {
		return seen{}, err
	}
	comparison, err := compare(f.shared, here, keys.asFiles(), there, remembered)
	if err != nil {
		return seen{}, err
	}
	comparison.busy, err = f.writers.stillWriting(ctx, f.root, comparison.changedCopies())
	return seen{comparison, keys, here.Size}, err
}

func (f folder) sync(ctx context.Context, server *Connection, there wire.Folder) (Result, error) {
	remembered, err := f.store.Recall()
	if err != nil {
		return Result{}, err
	}
	seen, err := f.look(ctx, there, remembered)
	if err != nil {
		return Result{}, err
	}
	standIns := seen.standIns.names()
	if !slices.Equal(standIns, remembered.StandIns) {
		// Before the first one is sent. If the connection broke off after that, nobody would know that
		// the server must not get the full key.
		remembered.StandIns = standIns
		if err := f.store.Remember(remembered); err != nil {
			return Result{}, err
		}
	}
	t := transfer{
		comparison: seen.comparison, server: server, store: f.store, root: f.root, folder: f.name,
		standIns: standIns, sizeHere: seen.sizeHere, maxSizeHere: f.maxSizeHere,
		tell: f.tell, remembered: remembered, started: time.Now(),
	}
	err = t.run()
	notSynced := joined(seen.leftOut, seen.standIns.lost)
	for _, name := range slices.Sorted(maps.Keys(notSynced)) {
		if reason := notSynced[name]; remembered.Refused[name] != reason {
			f.tell(fmt.Sprintf("%s isn't synced: %s.", short(name), reason))
		}
	}
	now := memory.Memory{
		FolderID: there.ID,
		Files:    joined(seen.waiting(), t.after),
		Refused:  joined(t.refused, notSynced),
		Programs: t.foundPrograms(),
		StandIns: standIns,
	}
	if !now.Equal(remembered) {
		// Also after a problem, because some files may have moved before it.
		err = errors.Join(err, f.store.Remember(now))
	}
	if err != nil {
		return Result{}, err
	}
	return seen.result(now.Refused), f.store.ForgetOldVersions(t.started)
}

// joined has both. Where they are about the same file, the second one counts.
func joined(one, other map[string]string) map[string]string {
	both := map[string]string{}
	maps.Copy(both, one)
	maps.Copy(both, other)
	return both
}
