package check

import (
	"context"
	"errors"
	"fmt"
	"io/fs"
	"net/http"
	"slices"
	"strconv"
	"strings"
)

// server is where the tests look. All of it can be made up, so that the tests can be tested.
type server struct {
	root  actor
	open  opener
	files fs.FS
	aws   http.RoundTripper
}

// as is a project without its services. sudo opens a real login session, which is what makes a
// project's files private.
func (s server) as(account string) actor { return s.root.with("sudo", "-H", "-u", account, "--") }

// inSession is for commands that talk to a project's own Rex or service manager.
func (s server) inSession(ctx context.Context, project string) (actor, error) {
	id, err := s.root.reads(ctx, "id", "-u", project)
	if err != nil {
		return actor{}, err
	}
	folder := "XDG_RUNTIME_DIR=/run/user/" + strings.TrimSpace(id)
	return s.as(project).with("env", folder), nil
}

// inside is where a project's programs run. They have a view and a network of their own.
func (s server) inside(ctx context.Context, project string) (actor, error) {
	id, err := s.rexProcess(ctx, project)
	if err != nil {
		return actor{}, err
	}
	return s.root.with("nsenter", "--mount", "--net", "--target", strconv.Itoa(id), "runuser", "-u", project, "--"), nil
}

func (s server) rexProcess(ctx context.Context, project string) (int, error) {
	session, err := s.inSession(ctx, project)
	if err != nil {
		return 0, err
	}
	return mainProcess(ctx, session, "systemctl", "--user", "show", "-p", "MainPID", "--value", "rex.service")
}

// mainProcess reads the number of a service's program. It is 0 if the service isn't running.
func mainProcess(ctx context.Context, asked actor, command ...string) (int, error) {
	said, err := asked.reads(ctx, command...)
	if err != nil {
		return 0, err
	}
	id, err := strconv.Atoi(strings.TrimSpace(said))
	if err != nil || id < 1 {
		return 0, errors.New("its service isn't running")
	}
	return id, nil
}

// inFiles is a path as Go's file systems have it.
func inFiles(path string) string { return strings.TrimPrefix(path, "/") }

func (s server) read(path string) (string, error) {
	text, err := fs.ReadFile(s.files, inFiles(path))
	return string(text), err
}

// valuesOf is one of the lists that Linux has about a program, such as its environment.
func (s server) valuesOf(process int, list string) ([]string, error) {
	text, err := s.read(fmt.Sprintf("/proc/%d/%s", process, list))
	return strings.Split(text, "\x00"), err
}

func (s server) hasLine(path, line string) error {
	text, err := s.read(path)
	if err != nil {
		return err
	}
	return needAll(strings.Split(text, "\n"), line)
}

func needAll(found []string, needed ...string) error {
	for _, one := range needed {
		if !slices.Contains(found, one) {
			return fmt.Errorf("%s is missing", one)
		}
	}
	return nil
}

func (s server) isThere(path string) error {
	_, err := fs.Stat(s.files, inFiles(path))
	return err
}

func (s server) isGone(path string) error {
	err := s.isThere(path)
	if err == nil {
		return fmt.Errorf("%s is there", path)
	}
	if !errors.Is(err, fs.ErrNotExist) {
		return err
	}
	return nil
}

// hides says whether a project can't look into a folder. It has to be there, because nobody can
// look into one that isn't.
func (s server) hides(ctx context.Context, folder, project string) error {
	if err := s.isThere(folder); err != nil {
		return err
	}
	return s.as(project).isRefused(ctx, "ls", folder)
}
