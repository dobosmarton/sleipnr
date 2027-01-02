package filesync

import (
	"context"
	"errors"
	"fmt"

	"github.com/dobosmarton/sleipnr/internal/mac/config"
	"github.com/dobosmarton/sleipnr/internal/mac/memory"
)

// StartOver is for a server that is about to get an older disk. Its files would otherwise replace the
// newer ones on this Mac. Stop the background program first.
func StartOver(ctx context.Context, files config.Files, project string) error {
	server, err := files.Server()
	if err != nil {
		return err
	}
	sources, err := server.Sharing(project)
	if err != nil {
		return err
	}
	return memory.OneAtATime(ctx, files.OfProject(project), func() error {
		var problems []error
		for _, source := range sources {
			name, err := source.FolderThere()
			if err == nil {
				err = memory.In(files.Memory(project, name)).StartOver()
			}
			problems = append(problems, err)
		}
		return errors.Join(problems...)
	})
}

// AllowFullKeys is for after a person saw which keys of this folder are sent, and said yes. The server
// then gets the full ones where a limited one is gone.
func AllowFullKeys(ctx context.Context, files config.Files, project, folder string) error {
	server, err := files.Server()
	if err != nil {
		return err
	}
	// It may not share anything yet.
	for _, source := range server.Sources[project] {
		if name, err := source.FolderThere(); err == nil && name == folder {
			store := memory.In(files.Memory(project, folder))
			return memory.OneAtATime(ctx, files.OfProject(project), store.AllowFullKeys)
		}
	}
	return fmt.Errorf("%s has no folder %s", project, folder)
}
