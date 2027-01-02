package tailscale

import (
	"bufio"
	"context"
	"encoding/json/v2"
	"errors"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"sync"
	"testing"

	"github.com/dobosmarton/sleipnr/internal/mac/config"
	"github.com/dobosmarton/sleipnr/internal/mac/keychain"
)

const (
	lentToken = "tskey-api-kLENT-madeup"
	newSecret = "tskey-client-kNEW-madeup"
	openToAll = `{"grants":[{"src":["*"],"dst":["*"],"ip":["*"]}]}`
	withTag   = `{"tagOwners":{"tag:server":["you@example.com"]}}`
	allRights = "policy_file feature_settings networking_settings dns devices:core"
)

// world is a Mac and a Tailscale that exist only for one test.
type world struct {
	*testing.T
	tailnet *Tailnet
	folder  string

	lock sync.Mutex
	// What was asked, without the questions for a token.
	log    []string
	tokens int
	// What Tailscale has.
	policy       string
	version      string
	needsApprove bool
	names, https bool
	devices      string
	keys         string
	rights       string
	askedFor     map[string]any
	// How it misbehaves.
	refuses map[string]int
	// It never answers this, and says so here.
	hangsAt      string
	hung         chan struct{}
	rejection    string
	changes      bool
	ignoresRules bool
}

func newWorld(t *testing.T) *world {
	t.Helper()
	w := &world{
		T: t, folder: t.TempDir(), policy: openToAll, version: `"v1"`, rights: allRights,
		devices: `[]`, keys: `[]`, refuses: map[string]int{}, hung: make(chan struct{}),
	}
	server := httptest.NewServer(http.HandlerFunc(w.serve))
	t.Cleanup(server.Close)
	script, err := filepath.Abs("testdata/security.sh")
	w.noError(err)
	w.noError(os.Symlink(script, w.path("security")))
	w.write("dev1.json", `{"name": "dev1", "region": "eu-north-1", "admin_profile": "admin", "projects": ["p1"]}`)
	w.write("dev1.tailnet.json", `{"keychain": "test", "login": "you@example.com", "mac": "100.64.0.1", "phone": "100.64.0.2",
		"projects": {"p1": "100.64.1.1", "p2": ""}}`)
	w.write("account", "kOWN")
	w.write("secret", "test-secret")
	w.tailnet = Of(config.FilesOf(w.path("dev1.json")), keychain.Keychain{Security: w.path("security")}, server.URL)
	return w
}

func (w *world) path(name string) string { return filepath.Join(w.folder, name) }

func (w *world) noError(err error) {
	w.Helper()
	if err != nil {
		w.Fatal(err)
	}
}

func (w *world) write(name, text string) {
	w.Helper()
	w.noError(os.WriteFile(w.path(name), []byte(text), 0o600))
}

func (w *world) read(name string) string {
	w.Helper()
	text, err := os.ReadFile(w.path(name))
	w.noError(err)
	return strings.TrimSpace(string(text))
}

// writes are those that change something at Tailscale.
func (w *world) writes() []string {
	w.lock.Lock()
	defer w.lock.Unlock()
	return slices.DeleteFunc(slices.Clone(w.log), func(one string) bool {
		return strings.HasPrefix(one, "GET") || one == "POST acl/validate"
	})
}

func (w *world) serve(says http.ResponseWriter, request *http.Request) {
	w.lock.Lock()
	defer w.lock.Unlock()
	body, err := io.ReadAll(request.Body)
	if err != nil {
		w.Error(err)
	}
	path := strings.TrimPrefix(request.URL.Path, "/api/v2/")
	if path == "oauth/token" {
		w.sellToken(says, string(body))
		return
	}
	what := request.Method + " " + strings.TrimPrefix(path, "tailnet/-/")
	w.log = append(w.log, what)
	expected := "Bearer test-token"
	if strings.Contains(path, "/keys") || request.Header.Get("Authorization") == "Bearer "+lentToken {
		expected = "Bearer " + lentToken
	}
	if got := request.Header.Get("Authorization"); got != expected {
		w.Errorf("%s: signed in with %q", what, got)
	}
	if what == w.hangsAt {
		w.hung <- struct{}{}
		<-request.Context().Done()
		return
	}
	if code := w.refuses[what]; code != 0 {
		says.Header().Set("Location", "/elsewhere")
		says.WriteHeader(code)
		return
	}
	w.answer(says, what, request.Header.Get("If-Match"), string(body))
}

func (w *world) sellToken(says http.ResponseWriter, form string) {
	w.tokens++
	if code := w.refuses["token"]; code != 0 {
		says.WriteHeader(code)
		return
	}
	if !strings.HasPrefix(form, "client_id=k") || !strings.Contains(form, "&client_secret=") {
		w.Errorf("the key was sent as %q", form)
	}
	w.say(says, `{"access_token": "test-token", "scope": "`+w.rights+`"}`)
}

func (w *world) answer(says http.ResponseWriter, what, version, body string) {
	switch what {
	case "GET acl":
		says.Header().Set("ETag", w.version)
		w.say(says, w.policy)
	case "POST acl/validate":
		w.say(says, w.rejection)
	case "POST acl":
		if w.changes || version != w.version {
			says.WriteHeader(http.StatusPreconditionFailed)
			return
		}
		if !w.ignoresRules {
			w.policy = body
		}
	case "GET settings":
		w.sayJSON(says, map[string]any{"devicesApprovalOn": w.needsApprove, "httpsEnabled": w.https, "other": 1})
	case "PATCH settings":
		w.needsApprove = w.needsApprove || body == `{"devicesApprovalOn":true}`
		w.https = w.https || body == `{"httpsEnabled":true}`
	case "GET dns/preferences":
		w.sayJSON(says, map[string]any{"magicDNS": w.names})
	case "POST dns/preferences":
		w.names = body == `{"magicDNS":true}`
	case "GET devices":
		w.say(says, `{"devices": `+w.devices+`}`)
	case "GET keys":
		w.say(says, `{"keys": `+w.keys+`}`)
	case "POST keys":
		if err := json.Unmarshal([]byte(body), &w.askedFor); err != nil {
			w.Error(err)
		}
		w.say(says, `{"id": "kNEW", "key": "`+newSecret+`"}`)
	}
}

func (w *world) say(says io.Writer, text string) {
	if _, err := io.WriteString(says, text); err != nil {
		w.Error(err)
	}
}

func (w *world) sayJSON(says io.Writer, value any) {
	if err := json.MarshalWrite(says, value); err != nil {
		w.Error(err)
	}
}

// wizard talks to the program as infra/lib/tailscale.py does.
type wizard struct {
	*world
	asks    *io.PipeWriter
	answers *bufio.Scanner
	// What it says when the wizard is gone.
	problems strings.Builder
	ended    chan error
	// What Ctrl-C does.
	stop context.CancelFunc
}

func (w *world) startWizard() *wizard {
	w.Helper()
	ctx, stop := context.WithCancel(w.Context())
	asked, asks := io.Pipe()
	answers, says := io.Pipe()
	started := &wizard{world: w, asks: asks, answers: bufio.NewScanner(answers), ended: make(chan error, 1), stop: stop}
	go func() {
		err := w.tailnet.Serve(ctx, asked, says, &started.problems)
		started.ended <- errors.Join(err, says.Close())
	}()
	return started
}

// leave is what happens when the wizard ends, or is stopped.
func (w *wizard) leave() (problems string) {
	w.Helper()
	w.noError(w.asks.Close())
	w.noError(<-w.ended)
	return w.problems.String()
}

func (w *wizard) ask(line string) (reply string) {
	w.Helper()
	_, err := io.WriteString(w.asks, line+"\n")
	w.noError(err)
	if !w.answers.Scan() {
		w.Fatalf("no answer to %s", line)
	}
	return w.answers.Text()
}

// expect is for an answer as JSON.
func (w *wizard) expect(line, answer string) {
	w.Helper()
	if got := w.ask(line); got != `{"answer":`+answer+`,"lacks_right":false}` {
		w.Errorf("%s: got %s", line, got)
	}
}

func (w *wizard) expectProblem(line, problem string) {
	w.Helper()
	if got := w.ask(line); !strings.Contains(got, `"problem":"`) || !strings.Contains(got, problem) {
		w.Errorf("%s: got %s", line, got)
	}
}
