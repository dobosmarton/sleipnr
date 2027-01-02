package filesync

import (
	"bufio"
	"bytes"
	"context"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/dobosmarton/sleipnr/internal/mac/config"
	"github.com/dobosmarton/sleipnr/internal/mac/tailnet"
	"github.com/dobosmarton/sleipnr/internal/sharing"
	"github.com/dobosmarton/sleipnr/internal/wire"
)

// answering greets, and then gives these answers, one for each request.
func answering(t *testing.T, answers ...string) *Connection {
	t.Helper()
	return serve(t, func(requests io.Reader, to io.Writer) error {
		from := bufio.NewReader(requests)
		if _, err := io.WriteString(to, wire.Greeting+"\n"); err != nil {
			return err
		}
		for _, answer := range answers {
			if _, err := from.ReadString('\n'); err != nil {
				return err
			}
			if _, err := io.WriteString(to, answer); err != nil {
				return err
			}
		}
		return nil
	})
}

func expectBrokeOff(t *testing.T, err error, reason string) {
	t.Helper()
	if !errors.Is(err, errBrokeOff) || !strings.Contains(err.Error(), reason) {
		t.Errorf("got %v", err)
	}
}

const emptyFolder = `"id":"1","to_server":[],"both_ways":[],"files":{},"missing":[],"links":[],"left_out":{}`

func TestALookMustBeComplete(t *testing.T) {
	folders, err := answering(t, `{"folders":{"app":{`+emptyFolder+`,"more":1}}}`+"\n").look()
	if err != nil || folders["app"].ID != "1" {
		t.Fatalf("got %v, %v", folders, err)
	}
	many := strings.Repeat(`"%d":"",`, sharing.MaxFiles+1)
	numbers := make([]any, sharing.MaxFiles+1)
	for number := range numbers {
		numbers[number] = number
	}
	tooMany := strings.TrimSuffix(fmt.Sprintf(many, numbers...), ",")
	tooManyNames := strings.TrimSuffix(strings.Repeat(`"a",`, sharing.MaxFiles+1), ",")
	for _, answer := range []string{
		`{}`, `[]`, `{"folders":null}`, `{"folders":{"app":{}}}`, `secret`,
		strings.Replace(emptyFolder, `"links":[]`, `"links":null`, 1),
		strings.Replace(emptyFolder, `"links":[],`, ``, 1),
		strings.Replace(emptyFolder, `"files":{}`, `"files":{"secret":1}`, 1),
		strings.Replace(emptyFolder, `"id":"1"`, `"id":"`+strings.Repeat("1", 65)+`"`, 1),
		strings.Replace(emptyFolder, `"files":{}`, `"files":{`+tooMany+`}`, 1),
		strings.Replace(emptyFolder, `"left_out":{}`, `"left_out":{`+tooMany+`}`, 1),
		strings.Replace(emptyFolder, `"missing":[]`, `"missing":[`+tooManyNames+`]`, 1),
		strings.Replace(emptyFolder, `"links":[]`, `"links":[`+tooManyNames+`]`, 1),
	} {
		if strings.HasPrefix(answer, `"`) {
			answer = `{"folders":{"app":{` + answer + `}}}`
		}
		_, err := answering(t, answer+"\n").look()
		expectBrokeOff(t, err, "wrong answer")
		if strings.Contains(err.Error(), "secret") {
			t.Errorf("the log has words of the server: %v", err)
		}
	}
}

func TestAFileFromTheServerHasItsLimits(t *testing.T) {
	file, err := answering(t, `{"size":3,"modified":5}`+"\nnew").get("app", "a")
	if err != nil || string(file.Contents) != "new" || file.Modified != 5 {
		t.Errorf("got %v, %v", file, err)
	}
	for _, answer := range []string{
		`{}`, `{"size":1}`, `{"size":-1,"modified":0}`, `{"size":1,"modified":-1}`, `{"size":"1","modified":0}`,
		fmt.Sprintf(`{"size":%d,"modified":0}`, sharing.MaxFileBytes+1),
		fmt.Sprintf(`{"size":1,"modified":%d}`, wire.LatestTime+1),
	} {
		_, err := answering(t, answer+"\nnew").get("app", "a")
		expectBrokeOff(t, err, "wrong answer")
	}
}

func TestAServerThatGoesToSleepEndsTheConnection(t *testing.T) {
	_, err := answering(t).look()
	expectBrokeOff(t, err, "")
	_, err = answering(t, "").look()
	expectBrokeOff(t, err, "")
	_, err = answering(t, `{"size":3,"modified":5}`+"\nne").get("app", "a")
	expectBrokeOff(t, err, "a file broke off")
}

func TestALargeFileMayTakeLonger(t *testing.T) {
	late := func(t *testing.T) *Connection {
		t.Helper()
		connection := serve(t, func(requests io.Reader, to io.Writer) error {
			from := bufio.NewReader(requests)
			_, _ = io.WriteString(to, wire.Greeting+"\n")
			_, _ = from.ReadString('\n')
			go func() { _, _ = io.Copy(io.Discard, from) }()
			time.Sleep(200 * time.Millisecond)
			_, err := io.WriteString(to, `{"done":true}`+"\n")
			return err
		})
		connection.patience = 20 * time.Millisecond
		return connection
	}
	file := sharing.File{Contents: make([]byte, minBytesPerSecond)}
	if isDone, err := late(t).put("app", "base.db", file, nil); err != nil || !isDone {
		t.Errorf("got %t, %v", isDone, err)
	}
	_, err := late(t).put("app", "base.db", sharing.File{}, nil)
	expectBrokeOff(t, err, "took too long")
}

// useSSH puts this script in the place of the real one.
func useSSH(t *testing.T, script string) {
	t.Helper()
	folder := t.TempDir()
	noError(t, os.WriteFile(filepath.Join(folder, "ssh"), []byte("#!/bin/sh\n"+script), 0o700))
	t.Setenv("PATH", folder+":"+os.Getenv("PATH"))
	t.Setenv("TMPDIR", t.TempDir())
}

var server = tailnet.Device{Addresses: []string{"100.64.0.1"}, HostKeys: []string{"ssh-ed25519 AAAA"}}

func TestConnectUsesTheAccountThatCanDoNothingElse(t *testing.T) {
	used := filepath.Join(t.TempDir(), "used")
	useSSH(t, `echo "$*" > '`+used+`'; echo '`+wire.Greeting+`'; read -r _; echo '{"done":true}'; exec sleep 60`)
	started := time.Now()
	noError(t, Connect(t.Context(), server, "p1", func(connection *Connection) error {
		isDone, err := connection.delete("app", "a", nil)
		if !isDone {
			t.Error("it wasn't asked")
		}
		return err
	}))
	if time.Since(started) > 30*time.Second {
		t.Error("it waited for ssh to end by itself")
	}
	words, err := os.ReadFile(used)
	if err != nil || !strings.HasSuffix(string(words), "p1-files@100.64.0.1 files\n") {
		t.Errorf("got %q, %v", words, err)
	}
	if left, err := os.ReadDir(os.Getenv("TMPDIR")); err != nil || len(left) > 0 {
		t.Errorf("it left %v, %v", left, err)
	}
}

func TestConnectNeedsTheGreeting(t *testing.T) {
	never := func(*Connection) error { t.Error("it is connected"); return nil }
	for script, reason := range map[string]string{
		"echo 'Welcome to Ubuntu'":          "wrong answer",
		"exit 1":                            "closed it",
		"echo '" + wire.Greeting + " more'": "wrong answer",
	} {
		useSSH(t, script)
		expectBrokeOff(t, Connect(t.Context(), server, "p1", never), reason)
	}
}

func TestConnectEndsWithTheProgram(t *testing.T) {
	useSSH(t, `echo '`+wire.Greeting+`'; exec sleep 60`)
	ctx, stop := context.WithCancel(t.Context())
	err := Connect(ctx, server, "p1", func(connection *Connection) error {
		stop()
		_, err := connection.look()
		return err
	})
	expectBrokeOff(t, err, "")
}

// Whatever a server answers, it changes nothing but shared files that may come back.
func FuzzAnswersOnlyChangeWhatMayComeBack(f *testing.F) {
	const look = `{"folders":{"app":{"id":"1","to_server":[".env","keys"],"both_ways":["list.yaml","notes"],` +
		`"files":{%q:%q},"missing":[],"links":[],"left_out":{}}}}` + "\n"
	got := `{"size":3,"modified":5}` + "\nnew" + `{"done":true}` + "\n"
	fingerprint := sharing.Fingerprint([]byte("new"))
	for _, name := range []string{"notes/new.md", "list.yaml", ".env", "../out.md", "notes/../../out.md", "keys/one", "/out.md", "notes/KEYS"} {
		f.Add([]byte(fmt.Sprintf(look, name, fingerprint) + got + got))
	}
	f.Add([]byte(strings.Replace(fmt.Sprintf(look, "notes/a.md", fingerprint), `"missing":[]`, `"missing":["notes"]`, 1)))
	f.Fuzz(func(t *testing.T, answers []byte) {
		home := side{t, t.TempDir()}
		home.write("app/.env", "key")
		home.write("app/keys/one", "key")
		home.write("app/notes/a.md", "mine")
		source := config.Source{Place: home.path("app"), PrivateFiles: []string{".env", "keys"}, SharedFiles: []string{"list.yaml", "notes"}}
		files := config.Files{Name: "dev1", Folder: home.path("private")}
		save(t, home.path("private/dev1.json"), map[string]any{
			"name": "dev1", "region": "eu-north-1", "admin_profile": "admin", "projects": []string{"p1"}, "sources": map[string]any{"p1": []any{source}},
		})
		server := &Connection{io.Discard, wire.NewReader(bytes.NewReader(answers)), func() {}, answerWithin}
		_, _ = New(files, "p1").Sync(t.Context(), server)
		home.expect("app/.env", "key")
		home.expect("app/keys/one", "key")
		noError(t, fs.WalkDir(os.DirFS(home.folder), ".", func(name string, entry fs.DirEntry, err error) error {
			inApp, isInApp := strings.CutPrefix(name, "app/")
			isOurs := name == "private/dev1.json" || strings.HasPrefix(name, "private/shared/dev1/p1/")
			if err == nil && !entry.IsDir() && !isOurs && (!isInApp || !source.Shared().MayReachServer(inApp)) {
				t.Errorf("there is %q now", name)
			}
			return err
		}))
	})
}
