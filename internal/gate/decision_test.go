package gate

import (
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"

	"github.com/dobosmarton/sleipnr/internal/fakegithub"
)

// These tests let CheckPush decide about real commits. A folder stands in for GitHub.

const workflow = ".github/workflows/test.yml"

type project struct {
	t        *testing.T
	settings string
	github   string
	code     string
	site     *fakegithub.Site
}

// newProject has one commit on main, which is on GitHub too.
func newProject(t *testing.T, isPrivate bool) project {
	t.Helper()
	root := t.TempDir()
	site := fakegithub.Start(t)
	site.Set(app, anything{"private": isPrivate})
	p := project{
		t:        t,
		settings: writeSettings(t, root, filepath.Join(root, "github"), site.Address),
		github:   filepath.Join(root, "github/me/app.git"),
		code:     filepath.Join(root, "work/app"),
		site:     site,
	}
	// With a key, the gatekeeper goes to github.com whatever the settings say.
	noError(t, os.RemoveAll(filepath.Join(root, "keys")))
	write(t, filepath.Join(root, "shared"), `{"app": {"to_server": [".env"], "both_ways": []}}`)
	p.git(root, "init", "--quiet", "--bare", "--initial-branch=main", p.github)
	p.git(root, "init", "--quiet", "--initial-branch=main", p.code)
	p.commit("README.md", "first")
	p.publish("main")
	return p
}

func (p project) git(folder string, arguments ...string) string {
	p.t.Helper()
	command := exec.Command("git", arguments...)
	command.Dir = folder
	command.Env = environmentWith(alone, []string{
		"GIT_AUTHOR_NAME=Test", "GIT_AUTHOR_EMAIL=test@example.com",
		"GIT_COMMITTER_NAME=Test", "GIT_COMMITTER_EMAIL=test@example.com",
	})
	said, err := command.CombinedOutput()
	if err != nil {
		p.t.Fatalf("git %q: %v\n%s", arguments, err, said)
	}
	return strings.TrimSpace(string(said))
}

func (p project) commit(name, contents string) {
	p.t.Helper()
	write(p.t, filepath.Join(p.code, name), contents)
	p.git(p.code, "add", "--force", name)
	p.git(p.code, "commit", "--quiet", "--message", "Change "+name)
}

// say makes a commit that changes nothing.
func (p project) say(message string) {
	p.t.Helper()
	p.git(p.code, "commit", "--quiet", "--allow-empty", "--message", message)
}

// publish is what others do, without the gatekeeper.
func (p project) publish(branches ...string) {
	p.t.Helper()
	p.git(p.code, append([]string{"push", "--quiet", p.github}, branches...)...)
}

func (p project) switchTo(arguments ...string) {
	p.t.Helper()
	p.git(p.code, append([]string{"switch", "--quiet"}, arguments...)...)
}

// push asks about the current commit, as Git does it after the new objects have arrived.
func (p project) push(ref string) error {
	p.t.Helper()
	s, err := readSettings(p.settings)
	noError(p.t, err)
	copyOf, err := openMirror(s, "me/app")
	noError(p.t, err)
	noError(p.t, copyOf.refresh(p.t.Context()))
	p.git(copyOf.folder, "fetch", "--quiet", "--no-tags", "--no-write-fetch-head", p.code, "HEAD")
	old := p.git(copyOf.folder, "for-each-ref", "--format=%(objectname)", ref)
	if old == "" {
		old = nothing
	}
	return p.decide(old, ref)
}

func (p project) decide(old, ref string) error {
	p.t.Helper()
	line := strings.Join([]string{old, p.git(p.code, "rev-parse", "HEAD"), ref}, " ") + "\n"
	return CheckPush(p.t.Context(), p.settings, "me/app", strings.NewReader(line))
}

func (p project) isOnGitHub() bool {
	p.t.Helper()
	there := p.git(p.github, "for-each-ref", "--format=%(objectname)", own)
	return there == p.git(p.code, "rev-parse", "HEAD")
}

// sayYes is for the current commit on the agent's branch.
func (p project) sayYes() (answers, question) {
	p.t.Helper()
	s, err := readSettings(p.settings)
	noError(p.t, err)
	given, asked := answersAbout(s, "me/app"), question{"agent/fix", p.git(p.code, "rev-parse", "HEAD")}
	noError(p.t, given.sayYes(asked))
	return given, asked
}

func TestWhatTheAgentMayPush(t *testing.T) {
	t.Parallel()
	for name, change := range map[string]func(project){
		"a new branch": func(p project) { p.commit("a.txt", "new") },
		"a private file, because this repository is private": func(p project) { p.commit(".env", "KEY=12345") },
		"a banned word that GitHub has already": func(p project) {
			p.say("Add a robot")
			p.publish("main")
			p.commit("a.txt", "new")
		},
		"more commits": func(p project) {
			p.switchTo("--create", "agent/fix")
			p.commit("a.txt", "new")
			p.publish("agent/fix")
			p.commit("a.txt", "newer")
		},
		"a merge of main with a new workflow": func(p project) {
			p.switchTo("--create", "agent/fix")
			p.commit("a.txt", "new")
			p.switchTo("main")
			p.commit(workflow, "safe")
			p.publish("main")
			p.switchTo("agent/fix")
			p.git(p.code, "merge", "--quiet", "--no-edit", "main")
		},
		"a merge with a conflict elsewhere": func(p project) {
			p.switchTo("--create", "agent/fix")
			p.commit("a.txt", "mine")
			p.switchTo("main")
			p.commit("a.txt", "theirs")
			p.commit(workflow, "safe")
			p.publish("main")
			p.switchTo("agent/fix")
			p.git(p.code, "merge", "--quiet", "--no-edit", "--strategy-option=ours", "main")
		},
	} {
		t.Run(name, func(t *testing.T) {
			t.Parallel()
			p := newProject(t, true)
			change(p)
			noError(t, p.push(own))
			if !p.isOnGitHub() {
				t.Error("it didn't arrive")
			}
		})
	}
}

func TestWhatTheAgentMayNotPush(t *testing.T) {
	t.Parallel()
	for reason, change := range map[string]func(project){
		"Only a person changes what GitHub runs: " + workflow: func(p project) { p.commit(workflow, "new") },
		// The file is then the same as on one of the two sides, so it looks unchanged.
		"what GitHub runs: " + workflow: func(p project) {
			p.commit(workflow, "old")
			p.git(p.code, "branch", "older")
			p.commit(workflow, "safe")
			p.publish("main", "older")
			p.switchTo("--create", "agent/fix")
			p.commit("a.txt", "new")
			p.switchTo("older")
			p.commit("b.txt", "new")
			p.switchTo("agent/fix")
			p.git(p.code, "merge", "--quiet", "--no-commit", "older")
			p.commit(workflow, "old")
			p.git(p.code, "rev-parse", "--verify", "HEAD^2")
		},
		"doesn't want some words in commit messages": func(p project) {
			p.say("Fix it\n\nCo-Authored-By: Robot <robot@example.com>")
			p.commit("a.txt", "new")
		},
		"more than two branches": func(p project) {
			for _, name := range []string{"one", "two", "agent/fix"} {
				p.switchTo("--create", name, "main")
				p.commit(name+".txt", "new")
			}
			p.git(p.code, "merge", "--quiet", "--no-edit", "one", "two")
		},
		"has other commits on GitHub": func(p project) {
			p.switchTo("--create", "agent/fix")
			p.commit("a.txt", "someone else's")
			p.publish("agent/fix")
			p.git(p.code, "reset", "--quiet", "--hard", "main")
			p.commit("a.txt", "mine")
		},
	} {
		t.Run(reason, func(t *testing.T) {
			t.Parallel()
			p := newProject(t, true)
			change(p)
			expectError(t, p.push(own), reason)
			if p.isOnGitHub() {
				t.Error("it arrived")
			}
		})
	}
}

func TestTheAgentHearsAllReasonsAtOnce(t *testing.T) {
	t.Parallel()
	p := newProject(t, true)
	p.commit(workflow, "new")
	p.say("Ask the robot")
	err := p.push(own)
	expectError(t, err, "Only a person changes what GitHub runs")
	expectError(t, err, "(robot)")
}

// Otherwise a new branch could pass as an old one, and you wouldn't be asked.
func TestAWrongClaimAboutTheBranchIsRefused(t *testing.T) {
	t.Parallel()
	p := newProject(t, false)
	first := p.git(p.code, "rev-parse", "HEAD")
	p.commit("a.txt", "new")
	expectError(t, p.push("refs/heads/main"), "is not yours")
	expectError(t, p.decide(first, own), "changed on GitHub in the meantime")
}

// The hook looks for itself, and doesn't count on whoever started it.
func TestTheHookKnowsOnlyTheRepositoriesOfTheProject(t *testing.T) {
	t.Parallel()
	p := newProject(t, true)
	err := CheckPush(t.Context(), p.settings, "me/other", strings.NewReader(""))
	expectError(t, err, "This project doesn't use me/other")
}

func TestAPublicRepositoryNeedsYourYes(t *testing.T) {
	t.Parallel()
	p := newProject(t, false)
	p.commit("a.txt", "new")
	expectError(t, p.push(own), `"branch":"agent/fix"`)
	if p.isOnGitHub() {
		t.Fatal("it arrived without a yes")
	}
	given, asked := p.sayYes()
	noError(t, p.push(own))
	if !p.isOnGitHub() || isYes(t, given, asked) {
		t.Error("it didn't arrive, or the yes still counts")
	}
}

func TestNoYesMakesAPrivateFilePublic(t *testing.T) {
	t.Parallel()
	for name, isKnown := range map[string]bool{"on a new branch": false, "on one that GitHub has": true} {
		t.Run(name, func(t *testing.T) {
			t.Parallel()
			p := newProject(t, false)
			if isKnown {
				p.switchTo("--create", "agent/fix")
				p.commit("a.txt", "new")
				p.publish("agent/fix")
			}
			p.commit(".env", "KEY=12345")
			p.sayYes()
			expectError(t, p.push(own), "private files or copies of them: .env.")
			if p.isOnGitHub() {
				t.Error("it arrived")
			}
		})
	}
}
