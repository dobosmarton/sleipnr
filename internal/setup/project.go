package setup

import (
	"context"
	"errors"
)

const noHome = "/nonexistent"

// project is one of the accounts that the work is done in.
type project struct {
	Name string
	// The number that Linux knows the account by.
	id string
}

func (p project) fileAccount() string { return p.Name + "-files" }

func (p project) gatekeeper() string { return p.Name + "-github" }

// socket is where the project reaches its gatekeeper.
func (p project) socket() string { return "sleipnr-github-" + p.Name + ".socket" }

func (m machine) setUpProject(ctx context.Context, name string) error {
	if !m.hasAccount(ctx, name) {
		if err := m.does(ctx, "sleipnr-add-project", name); err != nil {
			return err
		}
	}
	id, err := m.asks(ctx, "id", "-u", name)
	if err != nil {
		return err
	}
	if id == "" || id == "0" {
		return errors.New("this account can't be a project")
	}
	p := project{Name: name, id: id}
	// With the rights of the project, because the files there can lead anywhere.
	home := "HOME=/home/" + name
	if err := m.does(ctx, "runuser", "-u", name, "--", "env", home, installedProgram, PrepareHomeCommand); err != nil {
		return err
	}
	for _, step := range []func(context.Context, project) error{
		m.addFileAccount, m.addGatekeeper, m.fillFiles, m.startGatekeeper, m.startServices,
	} {
		if err := step(ctx, p); err != nil {
			return err
		}
	}
	return nil
}

func (m machine) hasAccount(ctx context.Context, name string) bool {
	return m.is(ctx, "id", "-u", name)
}

// addFileAccount adds the one that the Mac exchanges files with. Tailscale lets the Mac use it
// without asking you to confirm it, so it has no shell, no password and no group of the project.
func (m machine) addFileAccount(ctx context.Context, p project) error {
	return m.addAccount(ctx, p.fileAccount(), library+"/empty", "/usr/local/bin/sleipnr-file-door")
}

// addGatekeeper adds the account that stands between a project and GitHub. It is one of its own,
// so that the project can't read its keys.
func (m machine) addGatekeeper(ctx context.Context, p project) error {
	account := p.gatekeeper()
	if err := m.addAccount(ctx, account, noHome, "/usr/sbin/nologin"); err != nil {
		return err
	}
	return m.doesAll(ctx,
		[]string{"install", "-d", "-m", "0750", "-g", account, "/etc/sleipnr/github/" + p.Name},
		[]string{"install", "-d", "-m", "0700", "-o", account, "-g", account, "/var/lib/sleipnr/github/" + p.Name},
	)
}

func (m machine) addAccount(ctx context.Context, name, home, shell string) error {
	if m.hasAccount(ctx, name) {
		return nil
	}
	return m.does(ctx, "useradd", "--system", "--user-group", "--no-create-home",
		"--home-dir", home, "--shell", shell, name)
}

func (m machine) fillFiles(ctx context.Context, p project) error {
	exchange := "/etc/tmpfiles.d/sleipnr-files-" + p.Name + ".conf"
	for name, place := range map[string]string{
		"file-exchange.conf":  exchange,
		"gatekeeper.json":     "/etc/sleipnr/github/" + p.Name + "/settings.json",
		"gatekeeper.socket":   "/etc/systemd/system/" + p.socket(),
		"gatekeeper@.service": "/etc/systemd/system/sleipnr-github-" + p.Name + "@.service",
		"network.conf":        "/etc/systemd/system/user@" + p.id + ".service.d/sleipnr-network.conf",
	} {
		if err := m.fill("project/"+name, place, p); err != nil {
			return err
		}
	}
	return m.doesAll(ctx,
		[]string{"systemd-tmpfiles", "--create", exchange},
		[]string{"systemctl", "daemon-reload"},
	)
}

func (m machine) startGatekeeper(ctx context.Context, p project) error {
	return m.doesAll(ctx,
		[]string{"systemctl", "enable", "-q", p.socket()},
		[]string{"systemctl", "restart", p.socket()},
	)
}

// startServices also starts Rex at boot. Rex's own "server install" starts it only when somebody
// connects on the server itself, so a project would stay out of reach after a pause.
func (m machine) startServices(ctx context.Context, p project) error {
	if err := m.does(ctx, "systemctl", "reload-or-restart", "sleipnr-network@"+p.Name+".service"); err != nil {
		return err
	}
	services := []string{
		"sudo", "-H", "-u", p.Name, "XDG_RUNTIME_DIR=/run/user/" + p.id, "systemctl", "--user", "--quiet",
	}
	// Gives the account's services their newest rules, and returns once they are ready. Those of a new
	// account are still starting. A Rex that already runs is left alone, because a restart closes its
	// programs. It gets new settings after the next pause.
	if !m.is(ctx, append(services, "is-active", "rex.service")...) {
		if err := m.does(ctx, "systemctl", "restart", "user@"+p.id+".service"); err != nil {
			return err
		}
	}
	return m.doesAll(ctx,
		append(services, "daemon-reload"),
		append(services, "enable", "--now", "rex.socket", "rex.service", "sleipnr-files.socket"),
	)
}
