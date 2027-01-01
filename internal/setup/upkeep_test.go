package setup

import "testing"

func TestANewServerCountsAsInUse(t *testing.T) {
	f := newFakeServer(t)
	f.put("/run/sleipnr-idle", "an older note")
	f.mustSetUp()
	if got := f.read("/run/sleipnr-idle"); got != "3600 0 3600 yes\n" {
		t.Errorf("got %q", got)
	}
}

func TestTheServerKnowsItsOwnName(t *testing.T) {
	for before, after := range map[string]string{
		"127.0.0.1 localhost\n":                      "127.0.0.1 localhost\n127.0.1.1 dev1\n",
		"127.0.0.1 localhost":                        "127.0.0.1 localhost\n127.0.1.1 dev1\n",
		"127.0.1.1 dev1.internal dev1\n::1 a\n":      "127.0.1.1 dev1.internal dev1\n::1 a\n",
		"127.0.1.1\tdev1\n":                          "127.0.1.1\tdev1\n",
		"127.0.1.1 dev10\n# dev1\n::1 localhost\n\n": "127.0.1.1 dev10\n# dev1\n::1 localhost\n127.0.1.1 dev1\n",
	} {
		f := newFakeServer(t)
		f.put("/etc/hosts", before)
		f.mustSetUp()
		if got := f.read("/etc/hosts"); got != after {
			t.Errorf("%q became %q", before, got)
		}
	}
}
