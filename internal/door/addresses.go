package door

import (
	"encoding/json/v2"
	"fmt"
	"io"
	"maps"
	"os"
	"slices"
	"strings"
)

// Git gets a rule for each repository of the project. Rules only compare how an address starts,
// so the one for me/app also catches me/app-two. A colon keeps the rest apart:
//
//	https://github.com/me/app.git      becomes  sleipnr::me/app:.git
//	https://github.com/me/app-two.git  becomes  sleipnr::me/app:-two.git

const gitHub = "https://github.com/"

var (
	starts = []string{gitHub, "git@github.com:", "ssh://git@github.com/"}
	// What can follow the name of a repository in its address.
	endings = []string{"", "/", ".git", ".git/"}
)

// WriteRules turns the list that github.sh saves for the gatekeeper into settings for Git.
func WriteRules(listPath string, settings io.Writer) error {
	text, err := os.ReadFile(listPath)
	if err != nil {
		return err
	}
	var folders map[string]string
	if err := json.Unmarshal(text, &folders); err != nil {
		return fmt.Errorf("%s is damaged: %w", listPath, err)
	}
	_, err = io.WriteString(settings, rulesFor(slices.Sorted(maps.Keys(folders))))
	return err
}

func rulesFor(repositories []string) string {
	var rules strings.Builder
	for _, repository := range repositories {
		fmt.Fprintf(&rules, "[url \"sleipnr::%s:\"]\n", repository)
		for _, start := range starts {
			fmt.Fprintf(&rules, "\tinsteadOf = %s%s\n", start, repository)
		}
	}
	return rules.String()
}

// ownRepository says no if only the start is the same. Git leaves out "sleipnr::" when it asks.
func ownRepository(address string) (repository string, isOwn bool) {
	repository, ending, _ := strings.Cut(address, ":")
	return repository, slices.Contains(endings, ending)
}

// onGitHub is what the address was before the rule.
func onGitHub(address string) string { return gitHub + strings.Replace(address, ":", "", 1) }
