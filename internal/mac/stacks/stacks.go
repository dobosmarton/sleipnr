// Package stacks creates and updates what a server has in AWS. AWS makes each stack from a template.
package stacks

import (
	"context"
	"encoding/json/v2"
	"errors"
	"fmt"
	"io"
	"os"
	"os/exec"
	"regexp"
	"slices"
	"strings"
	"time"
)

// How AWS says what became of a stack.
const (
	// It could not be created, and AWS has already deleted what was in it.
	neverCreated = "ROLLBACK_COMPLETE"
	// A plan that was interrupted leaves a stack behind that holds nothing but a draft.
	onlyADraft  = "REVIEW_IN_PROGRESS"
	noSuchStack = "does not exist"
)

// Ask runs the aws command with these words, and has what it answers.
type Ask func(ctx context.Context, words ...string) ([]byte, error)

// Account is one in AWS.
type Account struct {
	Ask Ask
	// Says hears what takes a while.
	Says io.Writer
}

// Stack is what AWS has.
type Stack struct {
	Status  string   `json:"StackStatus"`
	Values  []Value  `json:"Parameters"`
	Outputs []output `json:"Outputs"`
}

type output struct {
	Key   string `json:"OutputKey"`
	Value string `json:"OutputValue"`
}

// Template is a stack as the code wants it.
type Template struct {
	Stack string
	// Text is the template itself.
	Text   string
	Values []Value
	// Server is the name that AWS shows next to the costs.
	Server string
	// Options are for the aws command, such as what the stack may create.
	Options []string
}

// Value is one that the template asks for.
type Value struct {
	Name string `json:"ParameterKey"`
	Text string `json:"ParameterValue"`
}

// SignedIn asks with one profile of the aws command.
func SignedIn(profile, region string) Ask {
	where := []string{"--profile", profile, "--region", region, "--output", "json"}
	return func(ctx context.Context, words ...string) ([]byte, error) {
		aws := exec.CommandContext(ctx, "aws", slices.Concat(words, where)...) //nolint:gosec // its words come from this code and the config
		aws.Env = append(os.Environ(), "AWS_PAGER=")
		aws.WaitDelay = time.Second
		said, err := aws.Output()
		return said, problemOf(ctx, err)
	}
}

func problemOf(ctx context.Context, err error) error {
	if err == nil {
		return nil
	}
	if ctx.Err() != nil {
		return context.Cause(ctx)
	}
	if errors.Is(err, exec.ErrNotFound) {
		return errors.New("there is no program called aws on this Mac")
	}
	failed, hasEnded := errors.AsType[*exec.ExitError](err)
	if !hasEnded || len(failed.Stderr) == 0 {
		return fmt.Errorf("aws did not work: %w", err)
	}
	return errors.New(withoutAccount(strings.TrimSpace(string(failed.Stderr))))
}

var digits = regexp.MustCompile(`\d+`)

// withoutAccount is because people show others what went wrong.
func withoutAccount(text string) string {
	const lengthOfAnAccount = 12
	return digits.ReplaceAllStringFunc(text, func(number string) string {
		if len(number) == lengthOfAnAccount {
			return "<account>"
		}
		return number
	})
}

// Read takes what Ask has. An answer can hold a sign-in link, so it must not reach the message.
func Read[T any](said []byte, err error) (answer T, _ error) {
	if err != nil {
		return answer, err
	}
	if json.Unmarshal(said, &answer) != nil {
		return answer, errors.New("AWS gave an answer that this program doesn't know")
	}
	return answer, nil
}

// Existing is an error if there is no such stack.
func (a Account) Existing(ctx context.Context, name string) (Stack, error) {
	stack, isThere, err := a.find(ctx, name)
	if err == nil && !isThere {
		err = fmt.Errorf("AWS has no stack called %s yet, so run server.py apply", name)
	}
	return stack, err
}

// Has is whether there is such a stack.
func (a Account) Has(ctx context.Context, name string) (bool, error) {
	_, isThere, err := a.find(ctx, name)
	return isThere, err
}

// Matches compares what AWS has with the code. Unlike a plan, this makes no draft.
func (a Account) Matches(ctx context.Context, template Template) (bool, error) {
	stack, isThere, err := a.find(ctx, template.Stack)
	if err != nil || !isThere || !stack.isDone() {
		return false, err
	}
	type deployed struct {
		Text string `json:"TemplateBody"`
	}
	found, err := Read[deployed](a.Ask(ctx, "cloudformation", "get-template", "--stack-name", template.Stack))
	if err != nil {
		return false, err
	}
	return withoutComments(found.Text) == withoutComments(template.Text) && stack.hasAll(template.Values), nil
}

// withoutComments is because AWS sees no change in them. It keeps the older text, so a template with
// another comment would never match. This is not for a template that has a script inside.
func withoutComments(template string) string {
	lines := slices.DeleteFunc(strings.Split(template, "\n"), func(line string) bool {
		return strings.HasPrefix(strings.TrimSpace(line), "#")
	})
	return strings.TrimSpace(strings.Join(lines, "\n"))
}

func (s Stack) isDone() bool {
	return strings.HasSuffix(s.Status, "_COMPLETE") && s.Status != neverCreated
}

// hasAll leaves out what has a default in the template, because that is a part of its text.
func (s Stack) hasAll(wanted []Value) bool {
	for _, one := range wanted {
		if !slices.ContainsFunc(s.Values, one.isSame) {
			return false
		}
	}
	return true
}

// isSame is because AWS drops the line break at the end of a value, such as the code of a function.
func (v Value) isSame(other Value) bool {
	return v.Name == other.Name && strings.TrimSpace(v.Text) == strings.TrimSpace(other.Text)
}

func (a Account) find(ctx context.Context, name string) (_ Stack, isThere bool, err error) {
	type stacks struct {
		Stacks []Stack `json:"Stacks"`
	}
	found, err := Read[stacks](a.Ask(ctx, "cloudformation", "describe-stacks", "--stack-name", name))
	if err != nil && strings.Contains(err.Error(), noSuchStack) {
		return Stack{}, false, nil
	}
	if err != nil {
		return Stack{}, false, err
	}
	if len(found.Stacks) != 1 {
		return Stack{}, false, fmt.Errorf("AWS has %d stacks called %s", len(found.Stacks), name)
	}
	return found.Stacks[0], found.Stacks[0].Status != onlyADraft, nil
}

// Output is what the template says about what it made.
func (s Stack) Output(key string) (string, error) {
	for _, output := range s.Outputs {
		if output.Key == key {
			return output.Value, nil
		}
	}
	return "", fmt.Errorf("the stack has no output named %s", key)
}
