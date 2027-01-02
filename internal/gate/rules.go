package gate

import (
	"fmt"
	"slices"
	"strconv"
	"strings"
	"unicode"
	"unicode/utf8"

	"github.com/dobosmarton/sleipnr/internal/protocol"
)

// This file says what an agent may push, and where it may write. Nothing in it talks to Git or
// GitHub, so every rule is easy to test.

const (
	branches   = "refs/heads/"
	ofTheAgent = "agent/"
	// GitHub runs what is in here, with rights that the agent doesn't have.
	workflows = ".github/workflows"
	// A shared folder can have thousands of files.
	mostFilesShown = 20
)

// change is one line of a push. An ID of only zeros means that there is nothing.
type change struct {
	old string
	new string
	ref string
}

func (c change) isNew() bool      { return isNothing(c.old) }
func (c change) isDeletion() bool { return isNothing(c.new) }
func (c change) branch() string   { return strings.TrimPrefix(c.ref, branches) }

func isNothing(id string) bool { return strings.Trim(id, "0") == "" }

// question is what you say yes to. The gatekeeper lets through exactly this and nothing else.
type question struct {
	Branch string `json:"branch"`
	Commit string `json:"commit"`
}

// checkName has the reason if this can't be pushed, whatever is in it.
func checkName(c change) error {
	if name := readable(c.ref); name != c.ref {
		return protocol.Refuse("The name of this branch has characters that can't be shown: %s. Use another one.", name)
	}
	if !strings.HasPrefix(c.ref, branches+ofTheAgent) {
		return protocol.Refuse("%s is not yours. Push to a branch that starts with %s, and open a pull request.",
			c.ref, ofTheAgent)
	}
	if c.isDeletion() {
		return protocol.Refuse("%s stays. Only a person deletes branches.", c.branch())
	}
	return nil
}

// wouldLoseCommits is the reason against replacing what is on a branch.
func wouldLoseCommits(c change) error {
	return protocol.Refuse("%s has other commits on GitHub, and they stay. Merge them, or push to a new branch.",
		c.branch())
}

// mergesTooMany is the reason against a merge of three branches or more. Git can't say what such
// a merge changes itself.
func mergesTooMany(c change) error {
	return protocol.Refuse("%s has a merge of more than two branches. Merge them one at a time.", c.branch())
}

// checkPaths has the reason if the agent may not change one of these files.
func checkPaths(paths []string) error {
	var found []string
	for _, path := range paths {
		if isRunByGitHub(path) {
			found = append(found, readable(path))
		}
	}
	if len(found) == 0 {
		return nil
	}
	slices.Sort(found)
	return protocol.Refuse("Only a person changes what GitHub runs: %s.", strings.Join(found, ", "))
}

// isRunByGitHub is also true for a link that stands in for one of the two folders.
func isRunByGitHub(path string) bool {
	return path == ".github" || path == workflows || strings.HasPrefix(path, workflows+"/")
}

// checkSource has the reason if the agent can't open a pull request from this branch.
func checkSource(branch string) error {
	if !strings.HasPrefix(branch, ofTheAgent) {
		return protocol.Refuse("%s is not yours. Your branches start with %s.", branch, ofTheAgent)
	}
	return nil
}

// checkWriting has the reason if the agent can't write in the pull request from this branch.
// What it writes appears under your name. Someone else can use the same name for a branch in a
// copy of the repository, so that doesn't count.
func checkWriting(branch string, isFromHere bool) error { //nolint:revive // it is a fact to check, and doesn't switch anything
	if !isFromHere || !strings.HasPrefix(branch, ofTheAgent) {
		return protocol.Refuse("This pull request is not yours. You can only write in those from this "+
			"repository's branches that start with %s.", ofTheAgent)
	}
	return nil
}

// checkPrivate has the reason if everyone could read these files after the push. No yes helps,
// because a yes is quickly said, and what was public once stays known.
func checkPrivate(c change, files []string) error {
	if len(files) == 0 {
		return nil
	}
	return protocol.Refuse("Everyone can read this repository, and %s has private files or copies of them: %s. "+
		"Take them out of each new commit. Deleting them in a later one is not enough. Only the person you "+
		"work for can publish them, from their own computer.", c.branch(), strings.Join(shown(files), ", "))
}

// questionsAbout has one for each branch that GitHub doesn't have yet.
func questionsAbout(changes []change) []question {
	var questions []question
	for _, one := range changes {
		if one.isNew() {
			questions = append(questions, question{one.branch(), one.new})
		}
	}
	return questions
}

func shown(files []string) []string {
	names := make([]string, 0, len(files))
	for _, file := range slices.Sorted(slices.Values(files)) {
		names = append(names, readable(file))
	}
	if more := len(names) - mostFilesShown; more > 0 {
		return append(names[:mostFilesShown], fmt.Sprintf("and %d more", more))
	}
	return names
}

// readable keeps a name from changing how the text around it looks.
func readable(name string) string {
	isStrange := func(sign rune) bool { return !unicode.IsPrint(sign) }
	if utf8.ValidString(name) && !strings.ContainsFunc(name, isStrange) {
		return name
	}
	return strconv.QuoteToASCII(name)
}
