package gate

import (
	"os"
	"slices"
	"strings"
)

// Settings of the server and of the account don't count, and nothing asks for a password. Git
// speaks English, because its words are compared here.
var alone = []string{
	"GIT_CONFIG_NOSYSTEM=1",
	"GIT_CONFIG_GLOBAL=/dev/null",
	"GIT_TERMINAL_PROMPT=0",
	"LC_ALL=C",
}

// While Git checks a push, no branch of our copy may change. A program that Git starts for a
// repository on the same computer would take that for its own rule.
const onlyAboutOurCopy = "GIT_QUARANTINE_PATH"

// environmentWith is what this program has, with other values. Of two with the same name, Git
// takes the first, so the old ones have to go.
func environmentWith(values ...[]string) []string {
	added := slices.Concat(values...)
	replaced := map[string]bool{onlyAboutOurCopy: true}
	for _, one := range added {
		replaced[nameOf(one)] = true
	}
	kept := slices.DeleteFunc(os.Environ(), func(one string) bool { return replaced[nameOf(one)] })
	return append(kept, added...)
}

func nameOf(variable string) string {
	name, _, _ := strings.Cut(variable, "=")
	return name
}
