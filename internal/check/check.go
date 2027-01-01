// Package check tests that a server is complete and closed. It runs there as root, and changes
// nothing.
//
// A test that can't run counts as failed. So a refusal only counts from something that works
// otherwise: a broken part would refuse everything too, and look safe.
package check

import (
	"context"
	"io"
	"net/http"
	"net/netip"
	"os"
)

// Run does all tests, and writes a line for each. It has an error if one of them failed.
func Run(ctx context.Context, mac string, projects []string, out io.Writer) error {
	address, err := netip.ParseAddr(mac)
	if err != nil {
		return err
	}
	return thisServer().checkAll(ctx, address, projects, out)
}

func (s server) checkAll(ctx context.Context, mac netip.Addr, projects []string, out io.Writer) error {
	r := &report{out: out}
	s.checkUpkeep(ctx, r)
	s.checkDoors(ctx, r, mac, projects)
	s.checkPrograms(ctx, r)
	for _, project := range projects {
		s.checkAccount(ctx, r, project, projects)
		s.checkGatekeeper(ctx, r, project)
		s.checkAgent(ctx, r, project)
		for _, other := range projects {
			if other != project {
				s.checkBetween(ctx, r, project, other)
			}
		}
	}
	return r.result()
}

func (s server) checkUpkeep(ctx context.Context, r *report) {
	r.check("the first setup finished", s.root.says(ctx, "status: done", "cloud-init", "status"))
	r.check("temporary files are on the disk", s.keepsTemporaryFiles(ctx))
	r.check("the idle check runs", s.idleCheckWorks(ctx))
	r.check("the server pauses after 60 idle minutes", s.hasLine(idleSettings, "IDLE_MINUTES=60"))
	r.check("a start that nobody uses ends after 15 minutes", s.hasLine(idleSettings, "UNUSED_MINUTES=15"))
	r.check("nothing keeps the server on", s.isGone("/etc/sleipnr/keep-on"))
	r.check("the server updates itself, Tailscale included", s.updatesItself(ctx))
	r.check("the updates come soon after a start", s.updatesSoonAfterAStart(ctx))
	r.check("it looked for updates in the last 3 days, unless it just started", s.lookedForUpdates())
	r.check("its updates worked in the last 3 days, unless it just started or is new", s.installedUpdates())
	s.tellWaitingUpdates(ctx, r)
}

func (s server) checkDoors(ctx context.Context, r *report, mac netip.Addr, projects []string) {
	for _, unit := range []string{"ssh.socket", "ssh.service"} {
		r.check("ordinary SSH is off ("+unit+")", s.root.says(ctx, "inactive", "systemctl", "is-active", unit))
		r.check("nothing can start it again ("+unit+")", s.root.says(ctx, "masked", "systemctl", "is-enabled", unit))
	}
	r.check("Amazon's agent can't open terminals here", s.amazonAgentIsOff(ctx))
	r.check("only Tailscale accepts connections", s.onlyTailscaleListens(ctx))
	r.check("SSH opens no tunnels and copies no files", s.sshHasNoExtras(ctx))
	r.check("the server has no AWS credentials", s.hasNoCredentials(ctx))
	r.check("the server can't reach the Mac", s.canNotReach(ctx, mac))
	r.check("no project reaches the server's own ports", s.opensOnlyAtHome(ctx, onServer, projects))
	r.check("the gatekeepers' network can be closed", s.canCloseANetwork(ctx))
}

func (s server) checkPrograms(ctx context.Context, r *report) {
	for _, name := range []string{"rex", "claude-code"} {
		r.check(name+" is installed", s.isInstalled(ctx, name))
		s.tellVersion(ctx, r, name)
	}
	// These serve several people from one place. Each project runs its own Rex instead.
	for _, unit := range []string{"rex.service", "rex.socket", "rex-login-server.service", "rex-login-server.socket"} {
		r.check("Rex's shared mode is off ("+unit+")", s.root.fails(ctx, "systemctl", "is-enabled", unit))
	}
}

func (s server) checkAccount(ctx context.Context, r *report, project string, projects []string) {
	home := "/home/" + project
	places := append([]string{onServer}, projects...)
	r.check(project+" has a private home", s.root.says(ctx, "700 "+project, "stat", "-c", "%a %U", home))
	r.check(project+" keeps running after logout", s.isThere("/var/lib/systemd/linger/"+project))
	r.check(project+" makes private files", s.as(project).says(ctx, "0077", "bash", "-lc", "umask"))
	r.check(project+" has no admin rights", s.as(project).isRefused(ctx, "sudo", "-n", "true"))
	r.check(project+" can't open the admin's files", s.hides(ctx, "/home/ubuntu", project))
	r.check(project+" sees only its own programs", s.seesOnlyItself(ctx, project))
	r.check("systemd tells "+project+" nothing about programs", s.systemdTellsNothing(ctx, project))
	r.check(project+"'s sites open only in "+project, s.opensOnlyAtHome(ctx, project, places))
	r.check(project+" reaches the internet", s.reachesInternet(ctx, project))
	r.check(project+" knows the server's own name", s.knowsTheName(ctx, project))
	r.check(project+" can't ask AWS about the server", s.knowsNothingFromAWS(ctx, project))
	r.check(project+" can't use the server's Tailscale", s.as(project).isRefused(ctx, "tailscale", "status"))
	r.check(project+" can't use cron, which runs outside its network", s.hasNoCron(ctx, project))
	r.check(project+" can't hold back the server's updates", s.canNotHoldUpdates(ctx, project))
	r.check(project+"'s file account only exchanges shared files", s.onlyExchangesFiles(ctx, project))
	r.check(project+"'s file account has no other rights", s.hasNoOtherRights(ctx, project+"-files", project))
	r.check(project+" can't change what is shared", s.listIsTheAdmins(ctx, project))
}

func (s server) checkGatekeeper(ctx context.Context, r *report, project string) {
	r.check(project+"'s gatekeeper refuses other repositories", s.gatekeeperRefusesOthers(ctx, project))
	r.check(project+"'s gatekeeper has no other rights", s.hasNoOtherRights(ctx, project+"-github", project))
	r.check(project+" can't read its GitHub keys", s.hides(ctx, "/etc/sleipnr/github/"+project, project))
	r.check(project+" can't change what was checked", s.hides(ctx, "/var/lib/sleipnr/github/"+project, project))
	repositories, err := s.repositoriesOf(project)
	if err != nil {
		r.check(project+"'s list of repositories can be read", err)
	}
	for _, repository := range repositories {
		r.check(project+" reaches "+repository, s.reachesRepository(ctx, project, repository))
	}
}

func (s server) checkAgent(ctx context.Context, r *report, project string) {
	r.check(project+" loads no claude.ai connectors", s.connectorsAreOff(ctx, project))
	r.check(project+"'s Claude reports to Rex", s.agentReportsToRex(ctx, project))
	r.check(project+"'s Rex runs", s.rexIs(ctx, project, "active"))
	r.check(project+"'s Rex starts at boot", s.rexIs(ctx, project, "enabled"))
	r.check(project+"'s Rex admits only its owner", s.rexAdmitsOnlyItsOwner(ctx, project))
	s.checkApps(ctx, r, project)
}

func (s server) checkBetween(ctx context.Context, r *report, project, other string) {
	r.check(project+" can't open "+other+"'s files", s.hides(ctx, "/home/"+other, project))
	r.check(project+" can't exchange "+other+"'s files", s.hides(ctx, "/run/sleipnr-files/"+other, project))
	r.check(project+" can't ask "+other+"'s gatekeeper", s.onlyOwnerMayAsk(ctx, other, project))
}

// thisServer is the real one.
func thisServer() server {
	return server{
		root:  actor{run: runCommand},
		open:  openSite,
		files: os.DirFS("/"),
		// Directly, whatever proxy the environment names.
		aws: &http.Transport{DisableKeepAlives: true},
	}
}
