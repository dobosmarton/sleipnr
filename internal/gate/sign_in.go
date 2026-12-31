package gate

import "fmt"

const (
	gitHubHost = "github.com"
	// Git asks a small program for the sign-in. The key itself isn't in the command.
	keyVariable   = "SLEIPNR_GITHUB_TOKEN"
	answerProgram = `!f() { echo username=x-access-token; echo "password=$` + keyVariable + `"; }; f`
)

// signInFor is the environment in which Git opens this one address with this key.
//
// It counts more than what is set for the account that runs Git: another sign-in, an SSH key,
// or a rule that changes addresses.
func signInFor(repository, address, key string) []string {
	settings := [][2]string{
		{fmt.Sprintf("url.https://%s/%s.git.insteadOf", gitHubHost, repository), address},
		// Empty means: forget every program that was set to answer before.
		{"credential.helper", ""},
		{fmt.Sprintf("credential.https://%s.helper", gitHubHost), answerProgram},
	}
	environment := []string{keyVariable + "=" + key, fmt.Sprintf("GIT_CONFIG_COUNT=%d", len(settings))}
	for number, one := range settings {
		environment = append(environment,
			fmt.Sprintf("GIT_CONFIG_KEY_%d=%s", number, one[0]),
			fmt.Sprintf("GIT_CONFIG_VALUE_%d=%s", number, one[1]))
	}
	return environment
}
