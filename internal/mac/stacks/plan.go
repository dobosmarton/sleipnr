package stacks

import (
	"context"
	"encoding/json/v2"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"slices"
	"strings"
	"time"

	"github.com/dobosmarton/sleipnr/internal/mac/private"
	"github.com/dobosmarton/sleipnr/internal/mac/progress"
)

const (
	lookEvery   = 5 * time.Second
	giveUpAfter = 15 * time.Minute
	// A draft is deleted also after Ctrl-C.
	cleanUpWithin = time.Minute

	draftIsReady = "CREATE_COMPLETE"
	draftFailed  = "FAILED"
)

var noChanges = regexp.MustCompile(`didn't contain changes|No updates are to be performed`)

// Change is what AWS would do with one thing in a stack.
type Change struct {
	Action      string `json:"Action"`
	Name        string `json:"LogicalResourceId"`
	Kind        string `json:"ResourceType"`
	Replacement string `json:"Replacement"`
}

func (c Change) String() string {
	line := fmt.Sprintf("%-8s%s (%s)", c.Action, c.Name, c.Kind)
	switch c.Replacement {
	case "True":
		return line + "  REPLACES IT: its data is lost"
	case "Conditional":
		return line + "  may replace it: check before you apply"
	default:
		return line
	}
}

// Describe has a line for each change.
func Describe(changes []Change) string {
	if len(changes) == 0 {
		return "AWS already matches the code."
	}
	lines := make([]string, len(changes))
	for number, change := range changes {
		lines[number] = change.String()
	}
	return strings.Join(lines, "\n")
}

// draft is what AWS calls a change set.
type draft struct {
	Status  string `json:"Status"`
	Reason  string `json:"StatusReason"`
	Changes []struct {
		Change Change `json:"ResourceChange"`
	} `json:"Changes"`
}

func (d draft) isDone() bool { return d.Status == draftIsReady || d.Status == draftFailed }

func (d draft) changes() ([]Change, error) {
	if d.Status == draftFailed && !noChanges.MatchString(d.Reason) {
		return nil, errors.New("AWS could not plan the change: " + d.Reason)
	}
	changes := make([]Change, len(d.Changes))
	for number, one := range d.Changes {
		changes[number] = one.Change
	}
	return changes, nil
}

// Plan lets AWS work out the changes in a draft, and deletes that draft again.
func (a Account) Plan(ctx context.Context, template Template) ([]Change, error) {
	_, isThere, err := a.find(ctx, template.Stack)
	if err != nil {
		return nil, err
	}
	name := fmt.Sprintf("sleipnr-plan-%d", time.Now().UnixNano())
	named := []string{"--stack-name", template.Stack, "--change-set-name", name}
	kind, cleanUp := "UPDATE", [][]string{slices.Concat([]string{"cloudformation", "delete-change-set"}, named)}
	if !isThere {
		// The draft makes an empty stack, which would be in the way later.
		kind, cleanUp = "CREATE", append(cleanUp, []string{"cloudformation", "delete-stack", "--stack-name", template.Stack})
	}
	if err := a.createDraft(ctx, template, kind, named); err != nil {
		return nil, err
	}
	found, err := a.compared(ctx, named)
	if err := errors.Join(err, a.cleanUp(ctx, cleanUp)); err != nil {
		return nil, err
	}
	return found.changes()
}

func (a Account) createDraft(ctx context.Context, template Template, kind string, named []string) error {
	values, err := json.Marshal(template.Values)
	if err != nil {
		return err
	}
	return withFile(template.Text, func(path string) error {
		_, err := a.Ask(ctx, slices.Concat(
			[]string{"cloudformation", "create-change-set"}, named,
			[]string{"--change-set-type", kind, "--template-body", "file://" + path}, template.Options,
			[]string{"--tags", "Key=sleipnr,Value=" + template.Server, "--parameters", string(values)},
		)...)
		return err
	})
}

// compared waits until AWS is done with it.
func (a Account) compared(ctx context.Context, named []string) (draft, error) {
	defer progress.Working(a.Says, "Waiting for AWS to compare")()
	ctx, cancel := context.WithTimeoutCause(ctx, giveUpAfter, fmt.Errorf(
		"gave up after %s waiting for AWS to compare, so run the same command again", giveUpAfter))
	defer cancel()
	for {
		found, err := Read[draft](a.Ask(ctx, slices.Concat([]string{"cloudformation", "describe-change-set"}, named)...))
		if err != nil || found.isDone() {
			return found, err
		}
		select {
		case <-ctx.Done():
			return draft{}, context.Cause(ctx)
		case <-time.After(lookEvery):
		}
	}
}

func (a Account) cleanUp(ctx context.Context, commands [][]string) error {
	ctx, cancel := context.WithTimeout(context.WithoutCancel(ctx), cleanUpWithin)
	defer cancel()
	var problems []error
	for _, words := range commands {
		_, err := a.Ask(ctx, words...)
		problems = append(problems, err)
	}
	return errors.Join(problems...)
}

// withFile is because the aws command wants a template as a file.
func withFile(text string, do func(path string) error) (err error) {
	folder, err := os.MkdirTemp("", "sleipnr-")
	if err != nil {
		return err
	}
	defer func() { err = errors.Join(err, os.RemoveAll(folder)) }()
	path := filepath.Join(folder, "template.yaml")
	if err := private.Replace(path, []byte(text)); err != nil {
		return err
	}
	return do(path)
}
