// Package setup installs Sleipnr on a server, and prepares the accounts of its projects.
//
// It can run again at any time: it upgrades the software, and everything else becomes as it is
// here. Only PrepareHome runs as a project. All the rest is for root.
package setup

import (
	"context"
	"fmt"
	"io"
	"os"
	"os/exec"
	"regexp"
	"syscall"
)

// The wizard takes this file as proof that the setup is done.
const proof = "/etc/sleipnr/setup"

var (
	serverName  = regexp.MustCompile(`^[a-z][a-z0-9-]*$`)
	projectName = regexp.MustCompile(`^p[1-9][0-9]*$`)
)

// Order says what to set up.
type Order struct {
	// Changes with everything that the setup does.
	ID       string
	Server   string
	Projects []string
	// Where this program is now.
	Program string
}

// Names become parts of paths and of settings.
func (o Order) check() error {
	if !serverName.MatchString(o.Server) {
		return fmt.Errorf("%q can't be the name of a server", o.Server)
	}
	for _, project := range o.Projects {
		if !projectName.MatchString(project) {
			return fmt.Errorf("%q can't be the name of a project", project)
		}
	}
	return nil
}

// Run does the whole setup, and shows what it does.
func Run(ctx context.Context, order Order, out io.Writer) error {
	syscall.Umask(0o022)
	return machine{run: (*exec.Cmd).Run, disk: "/", out: out}.setUp(ctx, order)
}

func (m machine) setUp(ctx context.Context, order Order) error {
	if err := order.check(); err != nil {
		return err
	}
	// The first start installs Tailscale and the first project.
	if _, err := m.asks(ctx, "cloud-init", "status", "--wait"); err != nil {
		return err
	}
	lock, err := m.keepUpdatesWaiting()
	if err != nil {
		return err
	}
	defer letUpdatesGo(lock)
	if err := m.setUpServer(ctx, order, lock); err != nil {
		return err
	}
	for _, name := range order.Projects {
		if err := m.setUpProject(ctx, name); err != nil {
			return fmt.Errorf("%s: %w", name, err)
		}
		m.tell("Project account %s is ready.", name)
	}
	return m.write(proof, []byte(order.ID+"\n"), forEveryone)
}

func (m machine) setUpServer(ctx context.Context, order Order, lock *os.File) error {
	program, err := os.ReadFile(order.Program)
	if err != nil {
		return err
	}
	if err := m.installSoftware(ctx, lock); err != nil {
		return err
	}
	if err := m.closeOtherDoors(ctx); err != nil {
		return err
	}
	// A gatekeeper may be running, and keeps the program that it started with.
	if err := m.write(installedProgram, program, forRunning); err != nil {
		return err
	}
	if err := m.installFiles(order.Server); err != nil {
		return err
	}
	return m.startUpkeep(ctx)
}
