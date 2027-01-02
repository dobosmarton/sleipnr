package wake

import (
	"context"
	"encoding/json/v2"
	"errors"
	"fmt"
	"io/fs"
	"os"
	"path/filepath"
	"runtime"
	"slices"
	"strings"
	"testing"

	"github.com/dobosmarton/sleipnr/infra/aws"
	"github.com/dobosmarton/sleipnr/internal/mac/config"
	"github.com/dobosmarton/sleipnr/internal/mac/keychain"
	"github.com/dobosmarton/sleipnr/internal/mac/stacks"
)

const madeUpAddress = "https://made-up.example/"

// home is a Mac and an AWS account that exist only for one test.
type home struct {
	*testing.T
	Waker
	folder string
	said   *strings.Builder
	// What the function in AWS got, by the names in its template. Empty until it was deployed.
	deployed string
	// The secret that the Keychain had at that moment.
	savedBefore string
	// What AWS says instead of deploying or deleting.
	refusal error
	// What the function in AWS has said about calls from the iPhone.
	calls string
}

func newHome(t *testing.T) *home {
	t.Helper()
	h := &home{T: t, folder: t.TempDir(), said: &strings.Builder{}, calls: "[]"}
	script, err := filepath.Abs("testdata/mac.sh")
	h.noError(err)
	for _, name := range []string{"security", "launchctl", "shortcuts", "open"} {
		h.noError(os.Symlink(script, h.path(name)))
	}
	h.noError(os.Mkdir(h.path("icloud"), 0o700))
	h.write("dev1.json", `{"name": "dev1", "region": "eu-north-1", "admin_profile": "admin", "projects": ["p1"]}`)
	mac := Mac{
		Keychain:  keychain.Keychain{Security: h.path("security")},
		PhoneList: PhoneList(h.path("icloud")),
		Shortcuts: Shortcuts{h.path("shortcuts"), h.path("open")},
		SignedIn:  h.signedIn,
		Self:      "/code/build/sleipnr",
	}
	mac.Programs.Launchctl, mac.Programs.Folder, mac.Programs.Logs = h.path("launchctl"), h.path("agents"), h.path("logs")
	h.Waker, err = For(config.FilesOf(h.path("dev1.json")), mac, h.said)
	h.noError(err)
	return h
}

func (h *home) signedIn(profile, region string) stacks.Ask {
	h.Helper()
	if profile != "admin" || region != "eu-north-1" {
		h.Errorf("it signs in as %s in %s", profile, region)
	}
	return func(_ context.Context, words ...string) ([]byte, error) {
		switch words[1] {
		case "deploy":
			h.deployed, h.savedBefore = strings.Join(words, "\n"), h.savedAccess().Secret
			return nil, h.refusal
		case "delete-stack":
			if h.refusal == nil {
				h.deployed = ""
			}
			return nil, h.refusal
		case "describe-stacks":
			return h.describe(words[3])
		case "get-template":
			return json.Marshal(map[string]string{"TemplateBody": aws.WakeTemplate})
		case "filter-log-events":
			if !slices.Contains(words, "/sleipnr/wake-dev1") || !slices.Contains(words, `"iPhone called."`) {
				return nil, fmt.Errorf("nobody asks AWS for %q", words)
			}
			return []byte(`{"events": ` + h.calls + `}`), nil
		case "describe-change-set":
			return []byte(`{"Status": "CREATE_COMPLETE", "Changes": [{"ResourceChange": {"Action": "Modify"}}]}`), nil
		case "create-change-set", "delete-change-set", "wait":
			return nil, nil
		default:
			return nil, fmt.Errorf("nobody asks AWS for %q", words)
		}
	}
}

// describe knows the server. The function is there once it was deployed.
func (h *home) describe(stack string) ([]byte, error) {
	if stack == "wake-dev1" && h.deployed == "" {
		return nil, errors.New("Stack with id wake-dev1 does not exist")
	}
	values, err := json.Marshal(h.values())
	h.noError(err)
	return []byte(`{"Stacks": [{"StackStatus": "UPDATE_COMPLETE", "Parameters": ` + string(values) + `, "Outputs": [
		{"OutputKey": "InstanceId", "OutputValue": "i-1"},
		{"OutputKey": "Address", "OutputValue": "` + madeUpAddress + `"}]}]}`), nil
}

// values are those that the function was deployed with. The code comes last, and has line breaks.
func (h *home) values() (values []stacks.Value) {
	_, list, _ := strings.Cut(h.deployed, "--parameter-overrides\n")
	for len(list) > 0 {
		name, rest, _ := strings.Cut(list, "=")
		text, next, _ := strings.Cut(rest, "\n")
		if name == "Code" {
			text, next = rest, ""
		}
		values, list = append(values, stacks.Value{Name: name, Text: text}), next
	}
	return values
}

func (h *home) path(name string) string { return filepath.Join(h.folder, name) }

func (h *home) noError(err error) {
	h.Helper()
	if err != nil {
		h.Fatal(err)
	}
}

func (h *home) write(name, text string) {
	h.Helper()
	h.noError(os.WriteFile(h.path(name), []byte(text), 0o600))
}

// read has nothing if there is no such file.
func (h *home) read(name string) string {
	h.Helper()
	text, err := os.ReadFile(h.path(name))
	if err != nil && !errors.Is(err, fs.ErrNotExist) {
		h.Fatal(err)
	}
	return string(text)
}

func (h *home) savedAccess() (saved access) {
	h.Helper()
	if text := h.read("secret"); text != "" {
		h.noError(json.Unmarshal([]byte(text), &saved))
	}
	return saved
}

// learn gives this Mac what it takes to wake the server.
func (h *home) learn(access access) {
	h.Helper()
	h.noError(h.saveAccess(h.Context(), access))
}

func (h *home) expectSaid(words string) {
	h.Helper()
	if !strings.Contains(h.said.String(), words) {
		h.Errorf("it said %q", h.said)
	}
}

func needsMacOS(t *testing.T) {
	t.Helper()
	if runtime.GOOS != "darwin" {
		t.Skip("macOS writes the settings for this")
	}
}
