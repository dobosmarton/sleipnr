package gate

import (
	"context"
	"encoding/json/v2"
	"errors"
	"strings"

	"github.com/dobosmarton/sleipnr/internal/protocol"
)

// What the wishes need. The details come from the project, so each one is checked before it is
// used.
type (
	oneNumber struct {
		Number int `json:"number"`
	}

	opening struct {
		Branch string `json:"branch"`
		Title  string `json:"title"`
		Text   string `json:"text"`
		// Without a value, it is a draft.
		Draft *bool `json:"draft"`
	}

	changing struct {
		Number int     `json:"number"`
		Title  *string `json:"title"`
		Text   *string `json:"text"`
	}

	commenting struct {
		Number int    `json:"number"`
		Text   string `json:"text"`
	}
)

// carryOut does what an agent asks for with one of its tools. The line is its whole request.
func carryOut(ctx context.Context, request protocol.Request, line []byte, s *settings) (any, error) {
	if request.Do == protocol.ConfirmPush {
		return confirm(line, answersAbout(s, request.Repository))
	}
	api, err := s.api(request.Repository)
	if err != nil {
		return nil, err
	}
	all := pullRequests{api}
	switch request.Do {
	case protocol.ListPullRequests:
		return all.listOpen(ctx)
	case protocol.ReadPullRequest:
		return readOne(ctx, line, all)
	case protocol.OpenPullRequest:
		return openOne(ctx, line, all)
	case protocol.ChangePullRequest:
		return changeOne(ctx, line, all)
	case protocol.CommentOnPullRequest:
		return commentOnOne(ctx, line, all)
	default:
		return nil, protocol.Refuse("The gatekeeper can't do %q.", request.Do)
	}
}

func confirm(line []byte, given answers) (any, error) {
	asked, err := detailsIn[question](line)
	if err != nil {
		return nil, err
	}
	if err := errors.Join(needText("branch", asked.Branch), needText("commit", asked.Commit)); err != nil {
		return nil, err
	}
	if asked.PrivateFiles == nil {
		return nil, missing("private_files")
	}
	return struct{}{}, given.sayYes(asked)
}

func readOne(ctx context.Context, line []byte, all pullRequests) (any, error) {
	wanted, err := detailsIn[oneNumber](line)
	if err != nil {
		return nil, err
	}
	if err := needNumber(wanted.Number); err != nil {
		return nil, err
	}
	return all.read(ctx, wanted.Number)
}

func openOne(ctx context.Context, line []byte, all pullRequests) (any, error) {
	wanted, err := detailsIn[opening](line)
	if err != nil {
		return nil, err
	}
	if err := errors.Join(
		needText("branch", wanted.Branch), needText("title", wanted.Title), needText("text", wanted.Text),
	); err != nil {
		return nil, err
	}
	isDraft := wanted.Draft == nil || *wanted.Draft
	return all.open(ctx, proposal{wanted.Branch, wanted.Title, wanted.Text, isDraft})
}

func changeOne(ctx context.Context, line []byte, all pullRequests) (any, error) {
	wanted, err := detailsIn[changing](line)
	if err != nil {
		return nil, err
	}
	if wanted.Title == nil && wanted.Text == nil {
		return nil, protocol.RefusalError("Give a new title, a new text, or both.")
	}
	if err := errors.Join(
		needNumber(wanted.Number), needTextIfThere("title", wanted.Title), needTextIfThere("text", wanted.Text),
	); err != nil {
		return nil, err
	}
	return all.change(ctx, wanted.Number, newTexts{wanted.Title, wanted.Text})
}

func commentOnOne(ctx context.Context, line []byte, all pullRequests) (any, error) {
	wanted, err := detailsIn[commenting](line)
	if err != nil {
		return nil, err
	}
	if err := errors.Join(needNumber(wanted.Number), needText("text", wanted.Text)); err != nil {
		return nil, err
	}
	return all.comment(ctx, wanted.Number, wanted.Text)
}

// detailsIn reads the parts that one wish needs. Their names have to be exactly right, and none
// may be there twice: otherwise you could say yes to one commit while this reads another one.
func detailsIn[T any](line []byte) (T, error) {
	var found T
	if err := json.Unmarshal(line, &found); err != nil {
		return found, protocol.Refuse("The request can't be read: %v", err)
	}
	return found, nil
}

func needText(name, text string) error {
	if strings.TrimSpace(text) == "" {
		return missing(name)
	}
	return nil
}

func needTextIfThere(name string, text *string) error {
	if text == nil {
		return nil
	}
	return needText(name, *text)
}

func needNumber(number int) error {
	if number < 1 {
		return missing("number")
	}
	return nil
}

func missing(name string) error { return protocol.Refuse("%s is missing, or it is wrong.", name) }
