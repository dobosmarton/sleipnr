package stacks

import (
	"context"
	"errors"
	"fmt"
	"regexp"
	"slices"
	"strings"

	"github.com/dobosmarton/sleipnr/internal/mac/progress"
)

const (
	// A stack that could not be created. AWS has already deleted what was in it.
	neverCreated = "ROLLBACK_COMPLETE"
	// The reason in the first event of each try to change a stack.
	startOfATry = "User Initiated"
)

// All that the aws command says when AWS began to work on a stack and then failed.
var noReason = regexp.MustCompile(`Waiter \w+ failed|Failed to create/update the stack`)

// Deploy creates the stack, or updates it if something changed.
func (a Account) Deploy(ctx context.Context, template Template) error {
	stack, isThere, err := a.find(ctx, template.Stack)
	if err != nil {
		return err
	}
	if isThere && stack.Status == neverCreated {
		if err := a.Delete(ctx, template.Stack); err != nil {
			return err
		}
	} else if isThere {
		if changes, err := a.Plan(ctx, template); err != nil || len(changes) == 0 {
			return err
		}
	}
	return a.create(ctx, template)
}

func (a Account) create(ctx context.Context, template Template) error {
	var values []string
	for _, value := range template.Values {
		values = append(values, value.Name+"="+value.Text)
	}
	if len(values) > 0 {
		values = append([]string{"--parameter-overrides"}, values...)
	}
	defer progress.Working(a.Says, "AWS is setting up "+template.Stack)()
	return withFile(template.Text, func(path string) error {
		return a.change(ctx, template.Stack, slices.Concat(
			[]string{"cloudformation", "deploy", "--stack-name", template.Stack, "--template-file", path}, template.Options,
			[]string{"--tags", "sleipnr=" + template.Server}, values,
		))
	})
}

// Delete waits until the stack is gone, with everything that it made.
func (a Account) Delete(ctx context.Context, name string) error {
	defer progress.Working(a.Says, "AWS is deleting "+name)()
	named := []string{"--stack-name", name}
	return a.change(
		ctx, name,
		slices.Concat([]string{"cloudformation", "delete-stack"}, named),
		slices.Concat([]string{"cloudformation", "wait", "stack-delete-complete"}, named),
	)
}

// change runs these commands. If AWS fails, the error has its reasons.
func (a Account) change(ctx context.Context, name string, commands ...[]string) error {
	for _, words := range commands {
		_, err := a.Ask(ctx, words...)
		if err == nil {
			continue
		}
		if noReason.MatchString(err.Error()) {
			return fmt.Errorf("%s: %w", name, a.reasonOf(ctx, name, err))
		}
		return err
	}
	return nil
}

// reasonOf has each reason of the last try once. Without any, the error stays as it was.
func (a Account) reasonOf(ctx context.Context, name string, failed error) error {
	type events struct {
		NewestFirst []struct {
			Status string `json:"ResourceStatus"`
			Reason string `json:"ResourceStatusReason"`
		} `json:"StackEvents"`
	}
	found, err := Read[events](a.Ask(ctx, "cloudformation", "describe-stack-events", "--stack-name", name))
	if err != nil {
		return errors.Join(failed, err)
	}
	var reasons []string
	for _, event := range found.NewestFirst {
		if event.Reason == startOfATry {
			break
		}
		if strings.HasSuffix(event.Status, "_FAILED") && event.Reason != "" && !slices.Contains(reasons, event.Reason) {
			reasons = append(reasons, event.Reason)
		}
	}
	if len(reasons) == 0 {
		return failed
	}
	return errors.New(strings.Join(reasons, "\n"))
}
