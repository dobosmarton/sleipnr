package wake

import (
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"errors"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/dobosmarton/sleipnr/infra/aws"
)

func TestAWSOnlyGetsTheHashOfTheSecret(t *testing.T) {
	h := newHome(t)
	h.noError(h.Apply(t.Context()))
	saved := h.savedAccess()
	hash := sha256.Sum256([]byte(saved.Secret))
	if strings.Contains(h.deployed, saved.Secret) || !strings.Contains(h.deployed, "\nSecretHash="+hex.EncodeToString(hash[:])+"\n") {
		t.Errorf("AWS got %s", h.deployed)
	}
	if h.savedBefore != saved.Secret || saved.Address != madeUpAddress {
		t.Errorf("before AWS worked, %t, and now the address is %q", h.savedBefore == saved.Secret, saved.Address)
	}
	if strings.Contains(h.read("heard"), saved.Secret) || strings.Contains(h.said.String(), saved.Secret) {
		t.Error("others can read the secret")
	}
	h.expectSaid(applied)
}

func TestEverySecretIsLongAndNew(t *testing.T) {
	first, second := newAccess().Secret, newAccess().Secret
	if bytes, err := base64.RawURLEncoding.DecodeString(first); err != nil || len(bytes) != secretBytes || first == second {
		t.Errorf("got %q and %q, %v", first, second, err)
	}
}

func TestApplyKeepsTheSecretAndRenewDoesNot(t *testing.T) {
	old := access{"old", madeUpAddress}
	h := newHome(t)
	h.isApplied(old)
	h.noError(h.Apply(t.Context()))
	if saved := h.savedAccess(); saved != old {
		t.Errorf("apply saved %v", saved)
	}
	h.noError(h.Renew(t.Context()))
	if saved := h.savedAccess(); saved.Secret == old.Secret || saved.Address != madeUpAddress {
		t.Errorf("renew saved %v", saved)
	}
}

func TestAFailureDoesNotLoseTheSecret(t *testing.T) {
	h := newHome(t)
	h.refusal = errors.New("not allowed")
	if err := h.Apply(t.Context()); !errors.Is(err, h.refusal) {
		t.Errorf("got %v", err)
	}
	if saved := h.savedAccess(); saved.Secret == "" || saved.Secret != h.savedBefore {
		t.Errorf("saved is %v", saved)
	}
	// AWS still has the function of before, so this Mac can go on waking the server.
	old := access{"old", madeUpAddress}
	h.isApplied(old)
	if err := h.Apply(t.Context()); err == nil || h.savedAccess() != old {
		t.Errorf("got %v, and saved is %v", err, h.savedAccess())
	}
}

// A new secret would end every iPhone that has the old one.
func TestALockedKeychainMakesNoNewSecret(t *testing.T) {
	h := newHome(t)
	h.isApplied(access{"old", madeUpAddress})
	h.write("locked", "")
	for name, do := range map[string]func() error{
		"plan": func() error { return h.Plan(t.Context()) }, "apply": func() error { return h.Apply(t.Context()) },
		"now": func() error { return h.Now(t.Context()) },
	} {
		if err := do(); err == nil || !strings.Contains(err.Error(), "did not open") {
			t.Errorf("%s: got %v", name, err)
		}
	}
	if h.savedAccess().Secret != "old" || h.deployed != "" {
		t.Errorf("saved is %v, and AWS got %q", h.savedAccess(), h.deployed)
	}
}

func TestSomethingElseInTheKeychainStays(t *testing.T) {
	for _, text := range []string{"my own words", `{}`} {
		h := newHome(t)
		h.write("secret", text)
		if err := h.Apply(t.Context()); err == nil || strings.Contains(err.Error(), text) {
			t.Errorf("got %v", err)
		}
		if h.read("secret") != text {
			t.Errorf("%s is gone", text)
		}
	}
}

func TestAPlanChangesNothing(t *testing.T) {
	h := newHome(t)
	h.noError(h.Plan(t.Context()))
	if h.read("secret") != "" || h.deployed != "" {
		t.Errorf("saved is %q, and AWS got %q", h.read("secret"), h.deployed)
	}
	h.expectSaid("Modify")
}

func TestTheTemplateAsksForTheseValues(t *testing.T) {
	template, err := newHome(t).template(t.Context(), "secret")
	if err != nil {
		t.Fatal(err)
	}
	for _, value := range template.Values {
		if !strings.Contains(template.Text, "\n  "+value.Name+":\n") || value.Text == "" {
			t.Errorf("%s has %q", value.Name, value.Text)
		}
	}
	const mostOfAWS = 4096
	if size := len(aws.WakeFunction); size == 0 || size > mostOfAWS {
		t.Errorf("the function has %d bytes", size)
	}
}

func TestANewSecretReachesAnIPhoneThatWakesThisServer(t *testing.T) {
	for _, isListed := range []bool{true, false} {
		h := newHome(t)
		if isListed {
			h.noError(h.mac.PhoneList.save("dev1", access{"old", madeUpAddress}))
		}
		h.noError(h.Renew(t.Context()))
		list := h.read("icloud/" + listName)
		if isListed != strings.Contains(list, h.savedAccess().Secret) || strings.Contains(list, `"old"`) {
			t.Errorf("listed before: %t, and now the iPhone has %s", isListed, list)
		}
		if isListed != strings.Contains(h.said.String(), oldListHint) {
			t.Errorf("listed before: %t, and it said %s", isListed, h.said)
		}
	}
}

func TestBeforeAWSHasTheFunctionNothingIsSetUp(t *testing.T) {
	for _, saved := range []string{"", `{"secret": "one", "address": ""}`} {
		h := newHome(t)
		if saved != "" {
			h.write("secret", saved)
		}
		for name, do := range map[string]func() error{
			"phone": func() error { return h.Phone(t.Context()) }, "watch": func() error { return h.Watch(t.Context()) },
			"now": func() error { return h.Now(t.Context()) },
		} {
			if err := do(); err == nil || !strings.Contains(err.Error(), "run apply first") {
				t.Errorf("%s: got %v", name, err)
			}
		}
		if h.read("icloud/"+listName) != "" || strings.Contains(h.read("heard"), "launchctl") {
			t.Errorf("macOS heard %s", h.read("heard"))
		}
	}
}

func TestOpeningRexStartsThisProgram(t *testing.T) {
	needsMacOS(t)
	h := newHome(t)
	h.isApplied(access{"the-secret", madeUpAddress})
	h.noError(h.Watch(t.Context()))
	command := h.watcher().Command
	expected := []string{"com.superlogical.rex", "/code/build/sleipnr", "wake", "now", h.path("dev1.json")}
	if got := command[len(command)-5:]; strings.Join(got, "\n") != strings.Join(expected, "\n") {
		t.Errorf("got %q", got)
	}
	settings := h.read("agents/sleipnr.wake-dev1.plist")
	if settings == "" || strings.Contains(settings, "the-secret") || strings.Contains(settings, madeUpAddress) {
		t.Errorf("every program on this Mac could read %s", settings)
	}
	h.noError(h.Unwatch(t.Context()))
	if left, err := os.ReadDir(h.path("agents")); err != nil || len(left) != 0 {
		t.Errorf("got %v, %v", left, err)
	}
}

func TestTheIPhoneGetsTheListAndTheShortcut(t *testing.T) {
	needsMacOS(t)
	h := newHome(t)
	h.isApplied(access{"the-secret", madeUpAddress})
	h.noError(h.Phone(t.Context()))
	if list := h.read("icloud/" + listName); !strings.Contains(list, "the-secret") {
		t.Errorf("the list is %s", list)
	}
	if opened := h.read("opened"); !strings.HasPrefix(opened, "bplist00") {
		t.Errorf("it opened %q", opened)
	}
	// The app takes the name of the shortcut from the file.
	_, file, _ := strings.Cut(h.read("heard"), "open ")
	if filepath.Base(strings.TrimSpace(file)) != "Sleipnr Wake.shortcut" {
		t.Errorf("macOS heard %s", h.read("heard"))
	}
	h.expectSaid("Click Add Shortcut")
}

func TestAShortcutThatIsThereIsNotOfferedAgain(t *testing.T) {
	h := newHome(t)
	h.isApplied(access{"the-secret", madeUpAddress})
	h.write("added", "Another one\nSleipnr Wake\n")
	h.noError(h.Phone(t.Context()))
	if h.read("opened") != "" || !strings.Contains(h.read("icloud/"+listName), "the-secret") {
		t.Errorf("macOS heard %s", h.read("heard"))
	}
	h.expectSaid(oldListHint)
}
