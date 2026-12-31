package gate

import (
	"context"
	"errors"
	"fmt"
	"io/fs"
	"os"
	"os/exec"
	"path/filepath"
	"slices"
	"strconv"
	"strings"
	"syscall"

	"github.com/dobosmarton/sleipnr/internal/github"
	"github.com/dobosmarton/sleipnr/internal/protocol"
)

const (
	// Git's own words.
	gitKeyRefused = "Authentication failed"
	blob          = "blob"
)

var always = []string{
	// Git likes to clean up in the background, but everything here ends with the connection.
	"-c", "maintenance.autoDetach=false",
	// Others wait for the same copy, so give up if nothing at all arrives for two minutes.
	"-c", "http.lowSpeedLimit=1", "-c", "http.lowSpeedTime=120",
}

// newFile is the contents of a file that GitHub doesn't have yet.
type newFile struct {
	id   string
	size int64
	path string
}

// mirror is the gatekeeper's own copy of a repository on GitHub.
//
// The agent pushes to this copy. Git unpacks what arrives next to it, so that the rules can
// look at the real contents before anything reaches GitHub.
type mirror struct {
	folder  string
	address string
	signIn  []string
}

func openMirror(s *settings, repository string) (*mirror, error) {
	key, err := s.keyOf(repository)
	if err != nil {
		return nil, err
	}
	copyOf := &mirror{
		folder:  filepath.Join(s.State, fileName(repository)+".git"),
		address: fmt.Sprintf("%s/%s.git", s.GitHub, repository),
	}
	if key != "" {
		copyOf.signIn = signInFor(repository, copyOf.address, key)
	}
	return copyOf, nil
}

// refresh gets what is on GitHub now, so that only what is really new gets checked.
func (m *mirror) refresh(ctx context.Context) (err error) {
	if err := os.MkdirAll(m.folder, 0o700); err != nil {
		return err
	}
	unlock, err := lock(filepath.Join(m.folder, "sleipnr.lock"))
	if err != nil {
		return err
	}
	defer func() { err = errors.Join(err, unlock()) }()
	if _, err := os.Stat(filepath.Join(m.folder, "HEAD")); errors.Is(err, fs.ErrNotExist) {
		if _, err := m.git(ctx, "init", "--quiet", "--bare", "."); err != nil {
			return err
		}
	}
	_, err = m.git(ctx, "fetch", "--quiet", "--prune", m.address, "+refs/heads/*:refs/heads/*", "+refs/tags/*:refs/tags/*")
	if err != nil {
		return err
	}
	return m.followMainBranch(ctx)
}

// followMainBranch is for a new copy of the project, because it starts there.
//
// To save a question on every connection, it only asks if the branch that was the main one so
// far doesn't exist.
func (m *mirror) followMainBranch(ctx context.Context) error {
	head, err := m.git(ctx, "symbolic-ref", "HEAD")
	if err != nil {
		return err
	}
	isThere, err := m.git(ctx, "for-each-ref", strings.TrimSpace(head))
	if err != nil || isThere != "" {
		return err
	}
	// Such as "ref: refs/heads/main", a tab and "HEAD". Nothing if GitHub has no commit.
	said, err := m.git(ctx, "ls-remote", "--symref", m.address, "HEAD")
	if err != nil {
		return err
	}
	if branch, isNamed := strings.CutPrefix(said, "ref: "); isNamed {
		branch, _, _ = strings.Cut(branch, "\t")
		_, err = m.git(ctx, "symbolic-ref", "HEAD", branch)
	}
	return err
}

// agreesAbout says whether the branch is where the pushing side says it is. Git checks that
// too, but only after the rules, and they depend on it.
func (m *mirror) agreesAbout(ctx context.Context, c change) (bool, error) {
	here, err := m.git(ctx, "for-each-ref", "--format=%(objectname)", c.ref)
	if err != nil {
		return false, err
	}
	if c.isNew() {
		return here == "", nil
	}
	return strings.TrimSpace(here) == c.old, nil
}

// rewrites says whether GitHub has commits on this branch that would be gone.
func (m *mirror) rewrites(ctx context.Context, c change) (bool, error) {
	if c.isNew() {
		return false, nil
	}
	lost, err := m.git(ctx, "rev-list", "--max-count=1", c.old, "^"+c.new)
	return lost != "", err
}

// mergesMany says whether one of the new commits brings together more than two others.
func (m *mirror) mergesMany(ctx context.Context, c change) (bool, error) {
	found, err := m.git(ctx, "rev-list", "--min-parents=3", "--max-count=1", c.new, "--not", "--all")
	return found != "", err
}

// pathsIn is every file that one of the new commits adds, changes or deletes. Of a merge, only
// what it changes itself: the rest was checked, or is on GitHub.
//
// It takes two looks at a merge. The first finds what differs from both sides. The second finds
// where the merge took the wrong side, such as an old file in place of the newer one.
func (m *mirror) pathsIn(ctx context.Context, c change) ([]string, error) {
	var paths []string
	for _, look := range [][]string{{"--diff-merges=combined"}, {"--diff-merges=remerge", "--merges"}} {
		names, err := m.git(ctx, slices.Concat([]string{"log", "-z", "--format=", "--name-only", "--no-renames"},
			look, []string{c.new, "--not", "--all"})...)
		if err != nil {
			return nil, err
		}
		paths = append(paths, strings.Split(names, "\x00")...)
	}
	paths = slices.DeleteFunc(paths, func(name string) bool { return name == "" })
	slices.Sort(paths)
	return slices.Compact(paths), nil
}

// newMessages is what the new commits say about themselves.
func (m *mirror) newMessages(ctx context.Context, c change) ([]message, error) {
	log, err := m.git(ctx, "log", "-z", "--format=%h %B", c.new, "--not", "--all")
	if err != nil {
		return nil, err
	}
	var messages []message
	// The last one ends with this sign too, and nothing comes after it.
	for one := range strings.SplitSeq(log, "\x00") {
		if commit, text, isMessage := strings.Cut(one, " "); isMessage {
			messages = append(messages, message{commit, text})
		}
	}
	return messages, nil
}

func (m *mirror) newFiles(ctx context.Context, c change) ([]newFile, error) {
	objects, err := m.git(ctx, "rev-list", "--objects", c.new, "--not", "--all")
	if err != nil {
		return nil, err
	}
	listed, err := m.gitWith(ctx, objects, "cat-file",
		"--batch-check=%(objecttype) %(objectname) %(objectsize) %(rest)")
	if err != nil {
		return nil, err
	}
	var files []newFile
	for line := range strings.Lines(listed) {
		parts := strings.SplitN(strings.TrimSuffix(line, "\n"), " ", 4)
		if len(parts) != 4 {
			return nil, fmt.Errorf("git says something unexpected about an object: %q", line)
		}
		if parts[0] != blob {
			continue
		}
		size, err := strconv.ParseInt(parts[2], 10, 64)
		if err != nil {
			return nil, fmt.Errorf("git gives no proper size: %w", err)
		}
		files = append(files, newFile{parts[1], size, parts[3]})
	}
	return files, nil
}

// publish sends all of them or none. Without force, so GitHub refuses to lose a commit too.
func (m *mirror) publish(ctx context.Context, changes []change) error {
	arguments := []string{"push", "--quiet", "--atomic", m.address}
	for _, one := range changes {
		arguments = append(arguments, one.new+":"+one.ref)
	}
	_, err := m.git(ctx, arguments...)
	return err
}

func (m *mirror) git(ctx context.Context, arguments ...string) (string, error) {
	return m.gitWith(ctx, "", arguments...)
}

// gitWith gives Git something to read.
func (m *mirror) gitWith(ctx context.Context, input string, arguments ...string) (string, error) {
	command := exec.CommandContext(ctx, "git", slices.Concat(always, arguments)...) //nolint:gosec // our own words, and IDs that Git gave us
	var said, problems strings.Builder
	command.Dir, command.Env = m.folder, environmentWith(alone, m.signIn)
	command.Stdin, command.Stdout, command.Stderr = strings.NewReader(input), &said, &problems
	err := command.Run()
	if err == nil {
		return said.String(), nil
	}
	reason := strings.TrimSpace(problems.String())
	switch {
	case strings.Contains(reason, gitKeyRefused):
		return "", github.ErrKeyRefused
	case reason != "":
		return "", protocol.RefusalError(reason)
	default:
		return "", fmt.Errorf("git %s: %w", arguments[0], err)
	}
}

// lock waits until no other connection has it. Two at once would get in each other's way.
func lock(path string) (unlock func() error, err error) {
	file, err := os.OpenFile(path, os.O_CREATE|os.O_WRONLY, 0o600)
	if err != nil {
		return nil, err
	}
	for {
		err = syscall.Flock(int(file.Fd()), syscall.LOCK_EX)
		if !errors.Is(err, syscall.EINTR) {
			break
		}
	}
	if err != nil {
		return nil, errors.Join(err, file.Close())
	}
	return file.Close, nil
}
