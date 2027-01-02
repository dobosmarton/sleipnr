package tailnet

import (
	"fmt"
	"maps"
	"slices"
	"strings"
	"testing"

	"github.com/dobosmarton/sleipnr/internal/mac/config"
)

// tailnetOf has this many projects on the tailnet, and one that is not on it yet.
func tailnetOf(count int) config.Tailnet {
	projects := map[string]string{fmt.Sprintf("p%d", count+1): ""}
	for number := 1; number <= count; number++ {
		projects[fmt.Sprintf("p%d", number)] = fmt.Sprintf("100.64.1.%d", number)
	}
	return config.Tailnet{Keychain: "test", Login: "you@example.com", Mac: "100.64.0.1", Phone: "100.64.0.2", Projects: projects}
}

// allows is a small model of Tailscale's rules: whatever no grant lists is blocked.
func allows(policy Policy, from, target string) bool {
	end := strings.LastIndex(target, ":")
	return slices.ContainsFunc(policy.Grants, func(one Grant) bool {
		return slices.Contains(one.From, from) && slices.Contains(one.To, target[:end]) &&
			slices.Contains(one.Ports, "tcp:"+target[end+1:])
	})
}

func ownTestsPass(policy Policy) bool {
	return !slices.ContainsFunc(policy.Tests, func(one AccessTest) bool {
		isOpen := func(target string) bool { return allows(policy, one.From, target) }
		isClosed := func(target string) bool { return !isOpen(target) }
		return slices.ContainsFunc(one.Accept, isClosed) || slices.ContainsFunc(one.Deny, isOpen)
	})
}

func TestOnlyTheMacAndPhoneStartConnections(t *testing.T) {
	for count := range 13 {
		policy := PolicyFor(tailnetOf(count))
		if !ownTestsPass(policy) {
			t.Errorf("%d projects: the tests in the rules fail", count)
		}
		for _, grant := range policy.Grants {
			for _, from := range grant.From {
				if from != mac && from != phone {
					t.Errorf("%d projects: %s starts connections", count, from)
				}
			}
		}
	}
}

func TestItsOwnTestsCatchARuleThatOpensTooMuch(t *testing.T) {
	for _, one := range []struct{ from, target, port string }{
		{"p1", "p2", "443"},
		{"p3", "p1", "443"},
		{"p2", ServerTag, "22"},
		{"p2", mac, "22"},
		{"p2", phone, "443"},
		{ServerTag, mac, "22"},
		{ServerTag, phone, "443"},
		{ServerTag, "p1", "443"},
		{phone, ServerTag, "22"},
	} {
		policy := PolicyFor(tailnetOf(3))
		policy.Grants = append(policy.Grants, Grant{[]string{one.from}, []string{one.target}, []string{"tcp:" + one.port}})
		if ownTestsPass(policy) {
			t.Errorf("%v is not caught", one)
		}
	}
}

func TestAProjectWithoutAnAddressGetsAnAccountButNoAccess(t *testing.T) {
	policy := PolicyFor(tailnetOf(0))
	if accounts := policy.SSH[0].Accounts; !slices.Equal(accounts, []string{"ubuntu", "p1", "p1-files"}) {
		t.Errorf("got %q", accounts)
	}
	if hosts := slices.Sorted(maps.Keys(policy.Hosts)); !slices.Equal(hosts, []string{mac, phone}) {
		t.Errorf("got %q", hosts)
	}
	if len(policy.Grants) != 1 || policy.Grants[0].To[0] != ServerTag {
		t.Errorf("got %v", policy.Grants)
	}
}

func TestProjectsAreInTheOrderOfTheirNumbers(t *testing.T) {
	policy := PolicyFor(tailnetOf(10))
	if to := policy.Grants[1].To; to[1] != "p2" || to[9] != "p10" {
		t.Errorf("got %q", to)
	}
}

func TestUntilAFileAccountIsTestedItNeedsYourConfirmation(t *testing.T) {
	rules := PolicyFor(tailnetOf(1)).SSH
	if len(rules) != 1 || rules[0].Action != Confirm || !slices.Contains(rules[0].Accounts, "p1-files") {
		t.Errorf("got %v", rules)
	}
}

func TestOnlyTheTestedFileAccountWorksWithout(t *testing.T) {
	config := tailnetOf(1)
	config.TestedFileAccounts = []string{"p1"}
	policy := PolicyFor(config)
	confirmed := []string{"ubuntu", "p1", "p2", "p2-files"}
	if len(policy.SSH) != 2 || policy.SSH[0].Action != Confirm || policy.SSH[1].Action != Accept {
		t.Fatalf("got %v", policy.SSH)
	}
	if !slices.Equal(policy.SSH[0].Accounts, confirmed) || !slices.Equal(policy.SSH[1].Accounts, []string{"p1-files"}) {
		t.Errorf("got %v", policy.SSH)
	}
	test := policy.SSHTests[0]
	if !slices.Equal(test.Accept, []string{"p1-files"}) || !slices.Equal(test.Confirm, confirmed) || !slices.Equal(test.Deny, []string{"root"}) {
		t.Errorf("got %v", test)
	}
}
