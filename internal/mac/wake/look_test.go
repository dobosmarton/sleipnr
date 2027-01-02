package wake

import (
	"context"
	"errors"
	"strings"
	"testing"

	"github.com/dobosmarton/sleipnr/infra/aws"
)

func (h *home) expectMissing(question func(context.Context) (Missing, error), expected Missing) {
	h.Helper()
	if missing, err := question(h.Context()); err != nil || missing != expected {
		h.Errorf("got %q and %v instead of %q", missing, err, expected)
	}
}

func TestWhatIsMissingOnTheMacComesOneByOne(t *testing.T) {
	needsMacOS(t)
	h := newHome(t)
	h.expectMissing(h.MissingOnMac, Function)
	h.noError(h.Apply(t.Context()))
	h.expectMissing(h.MissingOnMac, Watcher)
	h.noError(h.Watch(t.Context()))
	h.expectMissing(h.MissingOnMac, Nothing)
	older := h.watcher()
	older.Command = []string{"/bin/echo"}
	h.noError(h.mac.Programs.Install(t.Context(), older))
	h.expectMissing(h.MissingOnMac, Watcher)
	// AWS has the hash of another secret now.
	h.learn(access{"another", madeUpAddress})
	h.expectMissing(h.MissingOnMac, NewestFunction)
}

func TestWhatIsMissingOnTheIPhoneComesOneByOne(t *testing.T) {
	h := newHome(t)
	h.expectMissing(h.MissingOnPhone, Function)
	h.expectMissing(h.MissingCall, Function)
	h.learn(access{"old", madeUpAddress})
	h.expectMissing(h.MissingOnPhone, PhoneEntry)
	h.noError(h.mac.PhoneList.save("dev1", h.savedAccess()))
	h.write("added", "Sleipnr Wake (old)\n")
	h.expectMissing(h.MissingOnPhone, TheShortcut)
	h.write("added", "Another one\nSleipnr Wake\n")
	h.expectMissing(h.MissingOnPhone, Nothing)
	h.expectMissing(h.MissingCall, Call)
	h.calls = `[{"message": "iPhone called. dev1 was stopped."}]`
	h.expectMissing(h.MissingCall, Nothing)
	// The list still has the old secret.
	h.learn(access{"new", madeUpAddress})
	h.expectMissing(h.MissingOnPhone, PhoneEntry)
}

// With other words there, no call would ever be found.
func TestCallsAreWhereTheFunctionWritesThem(t *testing.T) {
	group := strings.Replace(newHome(t).logGroup(), "dev1", "${Name}", 1)
	if !strings.Contains(aws.WakeTemplate, `LogGroupName: !Sub "`+group+`"`) {
		t.Errorf("the template has no log called %s", group)
	}
	words := strings.Replace(phoneCalled, "iPhone", "{caller}", 1)
	if !strings.Contains(aws.WakeFunction, `print(f"`+words) {
		t.Errorf("the function never writes %s", words)
	}
}

func TestALockedKeychainIsNotAMissingFunction(t *testing.T) {
	h := newHome(t)
	h.write("locked", "")
	for _, question := range []func(context.Context) (Missing, error){h.MissingOnMac, h.MissingOnPhone, h.MissingCall} {
		if missing, err := question(t.Context()); err == nil {
			t.Errorf("got %q", missing)
		}
	}
	if remains, err := h.Remains(t.Context()); err == nil {
		t.Errorf("got %t", remains)
	}
}

func TestEachThingThatIsLeftCounts(t *testing.T) {
	needsMacOS(t)
	for name, leave := range map[string]func(*home) error{
		"nothing":  func(*home) error { return nil },
		"secret":   func(h *home) error { return h.saveAccess(h.Context(), access{"old", ""}) },
		"list":     func(h *home) error { return h.mac.PhoneList.save("dev1", access{"old", madeUpAddress}) },
		"watcher":  func(h *home) error { return h.mac.Programs.Install(h.Context(), h.watcher()) },
		"function": func(h *home) error { h.deployed = "deploy"; return nil },
	} {
		t.Run(name, func(t *testing.T) {
			h := newHome(t)
			h.noError(leave(h))
			if remains, err := h.Remains(t.Context()); err != nil || remains != (name != "nothing") {
				t.Errorf("got %t, %v", remains, err)
			}
			h.noError(h.Remove(t.Context()))
			if remains, err := h.Remains(t.Context()); err != nil || remains {
				t.Errorf("afterwards, got %t, %v", remains, err)
			}
		})
	}
}

func TestTheSecretStaysUntilTheFunctionIsGone(t *testing.T) {
	needsMacOS(t)
	h := newHome(t)
	h.noError(h.Apply(t.Context()))
	h.noError(h.Watch(t.Context()))
	h.refusal = errors.New("not allowed")
	if err := h.Remove(t.Context()); !errors.Is(err, h.refusal) || h.read("secret") == "" {
		t.Errorf("got %v, and saved is %q", err, h.read("secret"))
	}
	if strings.Contains(h.said.String(), "gone") {
		t.Errorf("it said %s", h.said)
	}
	h.refusal = nil
	h.noError(h.Remove(t.Context()))
	if h.read("secret") != "" || h.deployed != "" {
		t.Errorf("saved is %q, and AWS has %q", h.read("secret"), h.deployed)
	}
}
