package gate

import (
	"bufio"
	"context"
	"errors"
	"fmt"
	"io"
	"slices"
	"strings"

	"github.com/dobosmarton/sleipnr/internal/github"
	"github.com/dobosmarton/sleipnr/internal/protocol"
)

// CheckPush decides about one push. Git runs it before it accepts anything, as its own hook,
// and gives it one line for each branch. Without an error, GitHub has the commits already.
func CheckPush(ctx context.Context, settingsPath, repository string, lines io.Reader) error {
	s, err := readSettings(settingsPath)
	if err != nil {
		return err
	}
	if err := s.refuseOthers(repository); err != nil {
		return err
	}
	changes, err := readChanges(lines)
	if err != nil {
		return err
	}
	p, err := openPush(s, repository, changes)
	if err != nil {
		return err
	}
	return p.letThrough(ctx)
}

func readChanges(lines io.Reader) ([]change, error) {
	var changes []change
	scanner := bufio.NewScanner(lines)
	for scanner.Scan() {
		// Not Fields, because a name can contain other kinds of spaces.
		parts := strings.SplitN(scanner.Text(), " ", 3)
		if len(parts) != 3 {
			return nil, fmt.Errorf("git says something unexpected about a push: %q", scanner.Text())
		}
		changes = append(changes, change{old: parts[0], new: parts[1], ref: parts[2]})
	}
	return changes, scanner.Err()
}

type push struct {
	settings   *settings
	repository string
	changes    []change
	mirror     *mirror
	answers    answers
}

func openPush(s *settings, repository string, changes []change) (*push, error) {
	copyOf, err := openMirror(s, repository)
	if err != nil {
		return nil, err
	}
	return &push{s, repository, changes, copyOf, answersAbout(s, repository)}, nil
}

// letThrough has an error with the reason if anything stands against the push.
func (p *push) letThrough(ctx context.Context) error {
	// Of a wrong branch or a deletion, there is nothing to look at.
	if err := p.checkEach(checkName); err != nil {
		return err
	}
	if err := p.checkEach(func(c change) error { return p.checkContents(ctx, c) }); err != nil {
		return err
	}
	questions, err := p.questions(ctx)
	if err != nil {
		return err
	}
	if err := p.needYesTo(questions); err != nil {
		return err
	}
	if err := p.mirror.publish(ctx, p.changes); err != nil {
		return err
	}
	for _, one := range questions {
		if err := p.answers.forget(one); err != nil {
			return err
		}
	}
	return nil
}

// checkEach has all reasons at once, so that the agent can solve them together.
func (p *push) checkEach(check func(change) error) error {
	var reasons []error
	for _, one := range p.changes {
		reasons = append(reasons, check(one))
	}
	return errors.Join(reasons...)
}

func (p *push) checkContents(ctx context.Context, c change) error {
	agrees, err := p.mirror.agreesAbout(ctx, c)
	if err != nil {
		return err
	}
	if !agrees {
		return protocol.Refuse("%s changed on GitHub in the meantime. Push again.", c.branch())
	}
	rewrites, err := p.mirror.rewrites(ctx, c)
	if err != nil {
		return err
	}
	if rewrites {
		return wouldLoseCommits(c)
	}
	many, err := p.mirror.mergesMany(ctx, c)
	if err != nil {
		return err
	}
	if many {
		return mergesTooMany(c)
	}
	paths, err := p.mirror.pathsIn(ctx, c)
	if err != nil {
		return err
	}
	return checkPaths(paths)
}

func (p *push) questions(ctx context.Context) ([]question, error) {
	api, err := p.settings.api(p.repository)
	if err != nil {
		return nil, err
	}
	everyoneCanRead, err := isPublic(ctx, api)
	if err != nil || !everyoneCanRead {
		return nil, err
	}
	var questions []question
	for _, one := range p.changes {
		private, err := p.privateFilesIn(ctx, one)
		if err != nil {
			return nil, err
		}
		if asked, isNeeded := questionAbout(one, private); isNeeded {
			questions = append(questions, asked)
		}
	}
	return questions, nil
}

func (p *push) privateFilesIn(ctx context.Context, c change) ([]string, error) {
	lists, err := readShared(p.settings.SharedList)
	if err != nil {
		return nil, err
	}
	paths, err := p.mirror.pathsIn(ctx, c)
	if err != nil {
		return nil, err
	}
	files, err := p.mirror.newFiles(ctx, c)
	if err != nil {
		return nil, err
	}
	copies, err := copiesAmong(files, p.settings.Work, lists)
	if err != nil {
		return nil, err
	}
	named := privateAmong(paths, lists[p.settings.folders[p.repository]])
	all := slices.Concat(named, copies)
	slices.Sort(all)
	return slices.Compact(all), nil
}

// needYesTo has an error that tells the agent how to ask you.
func (p *push) needYesTo(questions []question) error {
	var calls strings.Builder
	for _, one := range questions {
		isYes, err := p.answers.isYes(one)
		if err != nil {
			return err
		}
		if isYes {
			continue
		}
		call, err := protocol.EncodeLine(struct {
			Repository string `json:"repository"`
			question
		}{p.repository, one})
		if err != nil {
			return err
		}
		calls.Write(call)
	}
	if calls.Len() == 0 {
		return nil
	}
	return protocol.Refuse("Nothing was pushed yet. Everyone can read this repository, so the person you work "+
		"for has to say yes first. Call the tool %s with exactly this, then push again within %.0f minutes:\n%s",
		protocol.ConfirmPush, yesLasts.Minutes(), strings.TrimSuffix(calls.String(), "\n"))
}

// isPublic says whether everyone can read a repository. That can change at any time, so it asks
// each time. It is also yes if GitHub doesn't say, because then you get asked.
func isPublic(ctx context.Context, api *github.API) (bool, error) {
	var facts struct {
		Private bool `json:"private"`
	}
	err := api.Get(ctx, "", &facts)
	if errors.Is(err, github.ErrKeyRefused) {
		return false, err // a push would fail anyway, so there is nothing to ask you about
	}
	return err != nil || !facts.Private, nil //nolint:nilerr // see above
}
