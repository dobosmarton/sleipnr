package gate

import (
	"context"
	"errors"
	"fmt"
	"net/http"
	"strings"

	"github.com/dobosmarton/sleipnr/internal/github"
)

// This file is what an agent can do with pull requests: read all, and write in its own. There
// is no way to merge, close or approve one here. Those stay with a person.

const (
	// GitHub's own words. On its free plan, private repositories have no drafts.
	noDrafts           = "Draft pull requests are not supported"
	opened             = "Show the person you work for its address, as a link."
	openedWithoutDraft = opened + " Also say that GitHub has no drafts in this repository, so it is open for " +
		"review already."
)

// proposal is a pull request that isn't opened yet.
type proposal struct {
	branch  string
	title   string
	text    string
	isDraft bool
}

// newTexts are the ones that change. Without a value, the old one stays.
type newTexts struct {
	Title *string `json:"title,omitzero"`
	Text  *string `json:"body,omitzero"`
}

type pullRequests struct{ api *github.API }

// listOpen has the newest ones. GitHub gives a page at a time, and one is enough here.
func (p pullRequests) listOpen(ctx context.Context) (any, error) {
	found, err := github.Page[pullRequest](ctx, p.api, "/pulls", 1)
	if err != nil {
		return nil, err
	}
	summaries := make([]summary, 0, len(found))
	for _, one := range found {
		summaries = append(summaries, summaryOf(one))
	}
	return map[string][]summary{"pull_requests": summaries}, nil
}

func (p pullRequests) read(ctx context.Context, number int) (any, error) {
	found, err := p.find(ctx, number)
	if err != nil {
		return nil, err
	}
	reviews, err := p.remarks(ctx, fmt.Sprintf("/pulls/%d/reviews", number))
	if err != nil {
		return nil, err
	}
	comments, err := p.remarks(ctx, fmt.Sprintf("/issues/%d/comments", number))
	if err != nil {
		return nil, err
	}
	onLines, err := p.remarks(ctx, fmt.Sprintf("/pulls/%d/comments", number))
	if err != nil {
		return nil, err
	}
	state := found.State
	if found.IsMerged {
		state = "merged"
	}
	return wholePullRequest{
		summary:         summaryOf(found),
		Text:            found.Body,
		State:           state,
		CanBeMerged:     found.Mergeable,
		Tests:           p.testsOf(ctx, found.Head.SHA),
		Reviews:         reviews,
		Comments:        comments,
		CommentsOnLines: onLines,
	}, nil
}

// open proposes a branch for the main branch of the repository, whatever its name is.
func (p pullRequests) open(ctx context.Context, wanted proposal) (any, error) {
	if err := checkSource(wanted.branch); err != nil {
		return nil, err
	}
	var facts struct {
		MainBranch string `json:"default_branch"`
	}
	if err := p.api.Get(ctx, "", &facts); err != nil {
		return nil, err
	}
	if facts.MainBranch == "" {
		return nil, errors.New("GitHub doesn't say which branch is the main one")
	}
	found, err := p.send(ctx, wanted, facts.MainBranch)
	if err == nil {
		return openedPullRequest{summaryOf(found), opened}, nil
	}
	if !wanted.isDraft || !strings.Contains(err.Error(), noDrafts) {
		return nil, err
	}
	wanted.isDraft = false
	found, err = p.send(ctx, wanted, facts.MainBranch)
	if err != nil {
		return nil, err
	}
	return openedPullRequest{summaryOf(found), openedWithoutDraft}, nil
}

func (p pullRequests) change(ctx context.Context, number int, texts newTexts) (any, error) {
	if err := p.refuseOthers(ctx, number); err != nil {
		return nil, err
	}
	var found pullRequest
	if err := p.api.Send(ctx, http.MethodPatch, fmt.Sprintf("/pulls/%d", number), texts, &found); err != nil {
		return nil, err
	}
	return summaryOf(found), nil
}

func (p pullRequests) comment(ctx context.Context, number int, text string) (any, error) {
	if err := p.refuseOthers(ctx, number); err != nil {
		return nil, err
	}
	var written struct {
		Address string `json:"html_url"`
	}
	path := fmt.Sprintf("/issues/%d/comments", number) // GitHub keeps these with the issues
	if err := p.api.Send(ctx, http.MethodPost, path, map[string]string{"body": text}, &written); err != nil {
		return nil, err
	}
	return addressOnly{written.Address}, nil
}

func (p pullRequests) find(ctx context.Context, number int) (pullRequest, error) {
	var found pullRequest
	err := p.api.Get(ctx, fmt.Sprintf("/pulls/%d", number), &found)
	return found, err
}

func (p pullRequests) send(ctx context.Context, wanted proposal, into string) (pullRequest, error) {
	content := struct {
		Head  string `json:"head"`
		Base  string `json:"base"`
		Title string `json:"title"`
		Body  string `json:"body"`
		Draft bool   `json:"draft"`
	}{wanted.branch, into, wanted.title, wanted.text, wanted.isDraft}
	var found pullRequest
	err := p.api.Send(ctx, http.MethodPost, "/pulls", content, &found)
	return found, err
}

// refuseOthers has an error if this pull request isn't from one of the agent's branches. If
// GitHub leaves something out, it isn't.
func (p pullRequests) refuseOthers(ctx context.Context, number int) error {
	found, err := p.find(ctx, number)
	if err != nil {
		return err
	}
	isFromHere := strings.EqualFold(found.Head.Repository.FullName, p.api.Repository)
	return checkWriting(found.Head.Ref, isFromHere)
}

// testsOf is a list, or the reason why there is none. A limited key may lack this right, and
// the rest is still useful without it.
func (p pullRequests) testsOf(ctx context.Context, commit string) any {
	var found struct {
		Runs []struct {
			Name       string `json:"name"`
			Status     string `json:"status"`
			Conclusion string `json:"conclusion"`
			Address    string `json:"html_url"`
		} `json:"workflow_runs"`
	}
	path := fmt.Sprintf("/actions/runs?per_page=%d&head_sha=%s", github.PageSize, commit)
	if err := p.api.Get(ctx, path, &found); err != nil {
		return fmt.Sprintf("They can't be read. %v", err)
	}
	tests := make([]testRun, 0, len(found.Runs))
	for _, one := range found.Runs {
		result := one.Conclusion
		if result == "" {
			result = one.Status
		}
		tests = append(tests, testRun{one.Name, result, one.Address})
	}
	return tests
}

func (p pullRequests) remarks(ctx context.Context, path string) ([]remark, error) {
	found, err := github.All[comment](ctx, p.api, path)
	if err != nil {
		return nil, err
	}
	remarks := make([]remark, 0, len(found))
	for _, one := range found {
		remarks = append(remarks, remark{one.User.Login, one.State, one.CreatedAt, one.Path, one.Line, one.Body})
	}
	return remarks, nil
}
