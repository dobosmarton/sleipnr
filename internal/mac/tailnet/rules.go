package tailnet

import (
	"slices"

	"github.com/dobosmarton/sleipnr/internal/mac/config"
)

const (
	admin = "ubuntu"
	mac   = "mac"
	phone = "phone"
	// The ports for setup and for Rex.
	setupPort = "22"
	rexPort   = "443"
)

// Policy is the access rules of a whole tailnet, with Tailscale's own names.
type Policy struct {
	Hosts     map[string]string   `json:"hosts"`
	TagOwners map[string][]string `json:"tagOwners"`
	Grants    []Grant             `json:"grants"`
	SSH       []SSHRule           `json:"ssh"`
	// Tests are run by Tailscale before it takes the rules.
	Tests    []AccessTest `json:"tests"`
	SSHTests []SSHTest    `json:"sshTests"`
}

// Grant lets these devices start a connection to those.
type Grant struct {
	From  []string `json:"src"`
	To    []string `json:"dst"`
	Ports []string `json:"ip"`
}

// SSHRule is about the accounts on a server.
type SSHRule struct {
	Action   SSHAction `json:"action"`
	From     []string  `json:"src"`
	To       []string  `json:"dst"`
	Accounts []string  `json:"users"`
}

// SSHAction is what it takes to get in.
type SSHAction string

const (
	// Confirm wants your confirmation in the browser, every 12 hours.
	Confirm SSHAction = "check"
	// Accept doesn't.
	Accept SSHAction = "accept"
)

// AccessTest says what a device must reach, and what it must not.
type AccessTest struct {
	From   string   `json:"src"`
	Accept []string `json:"accept,omitempty"`
	Deny   []string `json:"deny,omitempty"`
}

// SSHTest says the same about accounts.
type SSHTest struct {
	From    string   `json:"src"`
	To      []string `json:"dst"`
	Accept  []string `json:"accept,omitempty"`
	Confirm []string `json:"check"`
	Deny    []string `json:"deny"`
}

// ClosedPolicy lets nothing reach anything. The tag stays, because the key is tied to it.
func ClosedPolicy(config config.Tailnet) Policy {
	return Policy{TagOwners: map[string][]string{ServerTag: {config.Login}}}
}

// PolicyFor allows only what is listed here. Everything else in the tailnet is blocked.
func PolicyFor(config config.Tailnet) Policy {
	policy := ClosedPolicy(config)
	policy.Hosts = map[string]string{mac: config.Mac, phone: config.Phone}
	policy.Grants = []Grant{{[]string{mac}, []string{ServerTag}, []string{"tcp:" + setupPort}}}
	online := onlineProjects(config)
	for _, name := range online {
		policy.Hosts[name] = config.Projects[name]
	}
	if len(online) > 0 {
		policy.Grants = append(policy.Grants, Grant{[]string{mac, phone}, online, []string{"tcp:" + rexPort}})
	}
	policy.Tests = accessTests(online)
	policy.SSH, policy.SSHTests = sshRules(config)
	return policy
}

func onlineProjects(config config.Tailnet) []string {
	return slices.DeleteFunc(config.ProjectNames(), func(name string) bool { return config.Projects[name] == "" })
}

func accessTests(online []string) []AccessTest {
	rexOf := make([]string, len(online))
	for number, name := range online {
		rexOf[number] = name + ":" + rexPort
	}
	setup := ServerTag + ":" + setupPort
	// What only answers, and never asks.
	devices := []string{mac + ":" + setupPort, phone + ":" + rexPort}

	tests := []AccessTest{{From: ServerTag, Deny: slices.Concat(devices, rexOf)}}
	if len(online) > 0 {
		tests = append(tests, AccessTest{From: mac, Accept: slices.Concat([]string{setup}, rexOf)})
	}
	tests = append(tests, AccessTest{From: phone, Accept: rexOf, Deny: []string{setup}})
	for number, name := range online {
		others := slices.Delete(slices.Clone(rexOf), number, number+1)
		tests = append(tests, AccessTest{From: name, Deny: slices.Concat(devices, []string{setup}, others)})
	}
	return tests
}

func sshRules(from config.Tailnet) ([]SSHRule, []SSHTest) {
	var tested, untested []string
	for _, name := range from.TestedFileAccounts {
		tested = append(tested, config.FileAccount(name))
	}
	for _, name := range from.ProjectNames() {
		if !slices.Contains(from.TestedFileAccounts, name) {
			untested = append(untested, config.FileAccount(name))
		}
	}
	you, server := []string{from.Login}, []string{ServerTag}
	confirmed := slices.Concat([]string{admin}, from.ProjectNames(), untested)

	rules := []SSHRule{{Confirm, you, server, confirmed}}
	if len(tested) > 0 {
		rules = append(rules, SSHRule{Accept, you, server, tested})
	}
	return rules, []SSHTest{{From: from.Login, To: server, Accept: tested, Confirm: confirmed, Deny: []string{"root"}}}
}
