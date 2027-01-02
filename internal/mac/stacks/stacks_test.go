package stacks

import (
	"context"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"
	"testing/synctest"
	"time"
)

var template = Template{
	Stack: "wake-dev1", Text: "Resources: {}\n", Values: []Value{{"Name", "dev1"}, {"Code", "a = 1\nb = \"=\"\n"}},
	Server: "dev1", Options: []string{"--capabilities", "CAPABILITY_NAMED_IAM"},
}

// fakeAWS answers each command with what the test says. Without an answer, it says nothing.
type fakeAWS struct {
	*testing.T
	answers map[string]string
	// What goes wrong, by command.
	problems map[string]error
	asked    [][]string
	// The template, as AWS got it.
	text string
}

func (f *fakeAWS) ask(ctx context.Context, words ...string) ([]byte, error) {
	f.Helper()
	f.asked = append(f.asked, words)
	for number, word := range words {
		if word == "--template-body" || word == "--template-file" {
			text, err := os.ReadFile(strings.TrimPrefix(words[number+1], "file://"))
			if err != nil {
				f.Error(err)
			}
			f.text = string(text)
		}
	}
	if ctx.Err() != nil {
		return nil, context.Cause(ctx)
	}
	return []byte(f.answers[words[1]]), f.problems[words[1]]
}

// commands are only the second words, such as describe-stacks.
func (f *fakeAWS) commands() []string {
	var commands []string
	for _, words := range f.asked {
		commands = append(commands, words[1])
	}
	return commands
}

func (f *fakeAWS) expect(commands ...string) {
	f.Helper()
	if got := f.commands(); !slices.Equal(got, commands) {
		f.Errorf("AWS heard %q", got)
	}
}

func (f *fakeAWS) account() Account { return Account{f.ask, io.Discard} }

var errNoStack = errors.New("Stack with id wake-dev1 does not exist")

func stackWith(status string) string { return `{"Stacks": [{"StackStatus": "` + status + `"}]}` }

const change = `{"Status": "CREATE_COMPLETE", "StatusReason": null, "Changes": [{"Type": "Resource", "ResourceChange": {` +
	`"Action": "Modify", "LogicalResourceId": "Function", "ResourceType": "AWS::Lambda::Function", "Replacement": "True"}}]}`

func TestAPlanLeavesNothingBehind(t *testing.T) {
	for _, test := range []struct {
		name, kind string
		problem    error
		commands   []string
	}{
		{"an older stack", "UPDATE", nil, []string{
			"describe-stacks", "create-change-set", "describe-change-set", "delete-change-set",
		}},
		{"no stack", "CREATE", errNoStack, []string{
			"describe-stacks", "create-change-set", "describe-change-set", "delete-change-set", "delete-stack",
		}},
	} {
		t.Run(test.name, func(t *testing.T) {
			aws := &fakeAWS{
				T: t, answers: map[string]string{"describe-stacks": stackWith("CREATE_COMPLETE"), "describe-change-set": change},
				problems: map[string]error{"describe-stacks": test.problem},
			}
			changes, err := aws.account().Plan(t.Context(), template)
			if expected := "Modify  Function (AWS::Lambda::Function)  REPLACES IT: its data is lost"; err != nil || Describe(changes) != expected {
				t.Errorf("got %q, %v", Describe(changes), err)
			}
			aws.expect(test.commands...)
			if words := strings.Join(aws.asked[1], " "); aws.text != template.Text || !strings.Contains(words, "--change-set-type "+test.kind) ||
				!strings.Contains(words, `{"ParameterKey":"Code","ParameterValue":"a = 1\nb = \"=\"\n"}`) {
				t.Errorf("AWS got %q and %q", words, aws.text)
			}
			// Somebody else may have a draft there too.
			if draft := aws.asked[1][5]; !strings.HasPrefix(draft, "sleipnr-plan-") || aws.asked[3][5] != draft {
				t.Errorf("it made %s and deleted %q", draft, aws.asked[3])
			}
		})
	}
}

func TestAPlanSaysWhatAWSCouldNotDo(t *testing.T) {
	for reason, expected := range map[string]string{
		"The submitted information didn't contain changes. Submit different information.": "",
		"No updates are to be performed.":                                                 "",
		"Template error":                                                                  "AWS could not plan the change: Template error",
	} {
		aws := &fakeAWS{T: t, answers: map[string]string{
			"describe-stacks": stackWith("CREATE_COMPLETE"), "describe-change-set": `{"Status": "FAILED", "StatusReason": "` + reason + `"}`,
		}}
		changes, err := aws.account().Plan(t.Context(), template)
		if len(changes) > 0 || (expected == "") != (err == nil) || (err != nil && err.Error() != expected) {
			t.Errorf("%s: got %v, %v", reason, changes, err)
		}
	}
}

func TestAPlanWithoutChangesSaysSo(t *testing.T) {
	if said := Describe(nil); said != "AWS already matches the code." {
		t.Errorf("got %q", said)
	}
}

func TestAPlanWaitsUntilAWSIsDone(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		aws := &fakeAWS{T: t, answers: map[string]string{
			"describe-stacks": stackWith("CREATE_COMPLETE"), "describe-change-set": `{"Status": "CREATE_IN_PROGRESS"}`,
		}}
		started := time.Now()
		_, err := aws.account().Plan(t.Context(), template)
		if err == nil || !strings.Contains(err.Error(), "gave up") || time.Since(started) != giveUpAfter {
			t.Errorf("got %v after %s", err, time.Since(started))
		}
		if commands := aws.commands(); commands[len(commands)-1] != "delete-change-set" {
			t.Error("the draft is still there")
		}
	})
}

func TestTheDraftGoesAlsoAfterCtrlC(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		aws := &fakeAWS{T: t, answers: map[string]string{
			"describe-stacks": stackWith("CREATE_COMPLETE"), "describe-change-set": `{"Status": "CREATE_IN_PROGRESS"}`,
		}}
		ctx, stop := context.WithCancelCause(t.Context())
		enough := errors.New("enough")
		time.AfterFunc(time.Second, func() { stop(enough) })
		if _, err := aws.account().Plan(ctx, template); !errors.Is(err, enough) || err.Error() != "enough" {
			t.Errorf("got %v", err)
		}
		aws.expect("describe-stacks", "create-change-set", "describe-change-set", "delete-change-set")
	})
}

func TestOnlyWhatChangedIsDeployed(t *testing.T) {
	const noChange = `{"Status": "FAILED", "StatusReason": "No updates are to be performed."}`
	for _, test := range []struct {
		name, status, draft string
		commands            []string
	}{
		{"the same", "UPDATE_COMPLETE", noChange, []string{"describe-stacks", "describe-stacks", "create-change-set", "describe-change-set", "delete-change-set"}},
		{"another one", "UPDATE_COMPLETE", change, []string{"describe-stacks", "describe-stacks", "create-change-set", "describe-change-set", "delete-change-set", "deploy"}},
		{"never created", "ROLLBACK_COMPLETE", "", []string{"describe-stacks", "delete-stack", "wait", "deploy"}},
		{"only a draft", "REVIEW_IN_PROGRESS", "", []string{"describe-stacks", "deploy"}},
	} {
		t.Run(test.name, func(t *testing.T) {
			aws := &fakeAWS{T: t, answers: map[string]string{"describe-stacks": stackWith(test.status), "describe-change-set": test.draft}}
			if err := aws.account().Deploy(t.Context(), template); err != nil {
				t.Error(err)
			}
			aws.expect(test.commands...)
			if last := aws.asked[len(aws.asked)-1]; last[1] == "deploy" && (aws.text != template.Text || !slices.Equal(last[6:], []string{
				"--capabilities", "CAPABILITY_NAMED_IAM", "--tags", "sleipnr=dev1", "--parameter-overrides", "Name=dev1", "Code=a = 1\nb = \"=\"\n",
			})) {
				t.Errorf("AWS got %q and %q", last, aws.text)
			}
		})
	}
}

func TestAFailureHasTheReasonsOfTheLastTry(t *testing.T) {
	const events = `{"StackEvents": [
		{"ResourceStatus": "DELETE_FAILED", "ResourceStatusReason": "The token is invalid"},
		{"ResourceStatus": "DELETE_FAILED", "ResourceStatusReason": "The token is invalid"},
		{"ResourceStatus": "DELETE_IN_PROGRESS", "ResourceStatusReason": null},
		{"ResourceStatus": "DELETE_IN_PROGRESS", "ResourceStatusReason": "User Initiated"},
		{"ResourceStatus": "DELETE_FAILED", "ResourceStatusReason": "An older reason"}]}`
	failed := errors.New("Waiter StackDeleteComplete failed: matched DELETE_FAILED")
	for _, test := range []struct {
		name, events string
		problem      error
		expected     string
	}{
		{"with reasons", events, failed, "wake-dev1: The token is invalid"},
		{"without any", `{"StackEvents": []}`, failed, "wake-dev1: " + failed.Error()},
		{"with a reason of its own", events, errors.New("access denied"), "access denied"},
	} {
		t.Run(test.name, func(t *testing.T) {
			aws := &fakeAWS{
				T: t, answers: map[string]string{"describe-stack-events": test.events}, problems: map[string]error{"wait": test.problem},
			}
			if err := aws.account().Delete(t.Context(), "wake-dev1"); err == nil || err.Error() != test.expected {
				t.Errorf("got %v", err)
			}
		})
	}
}

func TestAnAnswerThatItDoesNotKnowIsNotShown(t *testing.T) {
	for _, answer := range []string{`{"Stacks": "https://example.com/sign-in"}`, "https://example.com/sign-in", `{}`, `{"Stacks": []}`} {
		aws := &fakeAWS{T: t, answers: map[string]string{"describe-stacks": answer}}
		if stack, err := aws.account().Existing(t.Context(), "wake-dev1"); err == nil || strings.Contains(err.Error(), "example") {
			t.Errorf("%s: got %v, %v", answer, stack, err)
		}
	}
}

func TestAStackMustBeThere(t *testing.T) {
	aws := &fakeAWS{T: t, problems: map[string]error{"describe-stacks": errNoStack}}
	if _, err := aws.account().Existing(t.Context(), "wake-dev1"); err == nil || !strings.Contains(err.Error(), "no stack called wake-dev1") {
		t.Errorf("got %v", err)
	}
}

func TestAMissingOutputIsAProblem(t *testing.T) {
	if _, err := (Stack{}).Output("Address"); err == nil {
		t.Error("it found an output")
	}
}

// useAWS puts this script in the place of the real command.
func useAWS(t *testing.T, script string) {
	t.Helper()
	folder := t.TempDir()
	if err := os.WriteFile(filepath.Join(folder, "aws"), []byte("#!/bin/sh\n"+script), 0o700); err != nil {
		t.Fatal(err)
	}
	t.Setenv("PATH", folder+":/usr/bin:/bin")
}

func TestTheCommandIsSignedIn(t *testing.T) {
	useAWS(t, `echo "$* ${AWS_PAGER-unset}"`)
	said, err := SignedIn("admin", "eu-north-1")(t.Context(), "sts", "get-caller-identity")
	if expected := "sts get-caller-identity --profile admin --region eu-north-1 --output json \n"; err != nil || string(said) != expected {
		t.Errorf("got %q, %v", said, err)
	}
}

func TestProblemsHideTheAccount(t *testing.T) {
	for script, expected := range map[string]string{
		"echo 'role 000000000000 denied, try 1' >&2; exit 255": "role <account> denied, try 1",
		"echo '0000000000001 is longer' >&2; exit 1":           "0000000000001 is longer",
		"exit 3": "aws did not work: exit status 3",
	} {
		useAWS(t, script)
		if _, err := SignedIn("admin", "eu-north-1")(t.Context(), "sts"); err == nil || err.Error() != expected {
			t.Errorf("%s: got %v", script, err)
		}
	}
	t.Setenv("PATH", t.TempDir())
	if _, err := SignedIn("admin", "eu-north-1")(t.Context(), "sts"); fmt.Sprint(err) != "there is no program called aws on this Mac" {
		t.Errorf("got %v", err)
	}
}

func TestOnlyTheSameTextAndValuesMatchTheCode(t *testing.T) {
	const values = `{"ParameterKey": "Name", "ParameterValue": "dev1"}, {"ParameterKey": "Code", "ParameterValue": "a = 1\nb = \"=\""}`
	for _, test := range []struct {
		name, status, text, values string
		matches                    bool
	}{
		// AWS drops the last line break of a value, and lists those that have a default.
		{"the same", "CREATE_COMPLETE", "Resources: {}", values + `, {"ParameterKey": "Days", "ParameterValue": "30"}`, true},
		// For AWS that is no change, so it would keep the older text after each update.
		{"another comment", "CREATE_COMPLETE", "# older\nResources: {}\n  # older", values, true},
		{"another text", "CREATE_COMPLETE", "Resources: {Older: {}}", values, false},
		{"another value", "CREATE_COMPLETE", "Resources: {}", strings.Replace(values, "dev1", "dev2", 1), false},
		{"another name", "CREATE_COMPLETE", "Resources: {}", strings.Replace(values, "Name", "Title", 1), false},
		{"a value is missing", "CREATE_COMPLETE", "Resources: {}", `{"ParameterKey": "Name", "ParameterValue": "dev1"}`, false},
		{"failed", "UPDATE_FAILED", "Resources: {}", values, false},
		{"busy", "UPDATE_IN_PROGRESS", "Resources: {}", values, false},
		{"never created", "ROLLBACK_COMPLETE", "Resources: {}", values, false},
		{"only a draft", "REVIEW_IN_PROGRESS", "Resources: {}", values, false},
	} {
		t.Run(test.name, func(t *testing.T) {
			aws := &fakeAWS{T: t, answers: map[string]string{
				"describe-stacks": `{"Stacks": [{"StackStatus": "` + test.status + `", "Parameters": [` + test.values + `]}]}`,
				"get-template":    `{"TemplateBody": "` + strings.ReplaceAll(test.text, "\n", `\n`) + `"}`,
			}}
			if matches, err := aws.account().Matches(t.Context(), template); err != nil || matches != test.matches {
				t.Errorf("got %t, %v", matches, err)
			}
		})
	}
	aws := &fakeAWS{T: t, problems: map[string]error{"describe-stacks": errNoStack}}
	if matches, err := aws.account().Matches(t.Context(), template); err != nil || matches {
		t.Errorf("without a stack: got %t, %v", matches, err)
	}
}
