// Package door is the project's side of the gatekeeper. It brings the project's Git and the
// wishes of its agent there. It has no rights and knows no key.
package door

import (
	"bufio"
	"context"
	"encoding/json/jsontext"
	"encoding/json/v2"
	"errors"
	"fmt"
	"io"
	"maps"
	"net"
	"os"
	"os/exec"
	"os/user"
	"strings"
	"syscall"

	"github.com/dobosmarton/sleipnr/internal/protocol"
)

// PlaceVariable is where tests put another place. It gives no rights, because the gatekeeper
// has the rules.
const PlaceVariable = "SLEIPNR_GATE"

// BringGit is what Git runs as git-remote-sleipnr for the project's own repositories on GitHub.
// It returns when the gatekeeper has said everything. Git may keep its end open then.
func BringGit(ctx context.Context, remote, address string, requests io.Reader, answers io.Writer) error {
	repository, isOwn := ownRepository(address)
	if !isOwn {
		return leaveToGit(remote, onGitHub(address))
	}
	// Git first asks what this can do, and then for a connection to one service.
	wishes := bufio.NewReader(requests)
	for {
		line, err := wishes.ReadString('\n')
		if err != nil && !errors.Is(err, io.EOF) {
			return err
		}
		words := strings.Fields(line)
		if len(words) == 0 {
			return nil // Git has no more wishes
		}
		switch {
		case words[0] == "capabilities":
			if _, err := io.WriteString(answers, "connect\n\n"); err != nil {
				return err
			}
		case words[0] == "connect" && len(words) == 2:
			// What the reader has already is for the gatekeeper too, so it stays in between.
			request := protocol.Request{Do: protocol.Wish(words[1]), Repository: repository}
			return passOnEverything(ctx, request, wishes, answers)
		}
	}
}

func passOnEverything(ctx context.Context, request protocol.Request, requests io.Reader, answers io.Writer) error {
	gate, err := connect(ctx, request)
	if err != nil {
		return err
	}
	defer func() { _ = gate.Close() }()
	if _, err := io.WriteString(answers, "\n"); err != nil { // means: connected
		return err
	}
	go func() {
		// If the gatekeeper hangs up in between, its answer has the reason.
		_, _ = io.Copy(gate, requests)
		_ = gate.CloseWrite()
	}()
	// Without this wrapper, Go hands the copying to Linux. If Git is slower than the network, that
	// way asks again and again whether Git is ready, and keeps the processor busy.
	if _, err := io.Copy(struct{ io.Writer }{answers}, gate); err != nil {
		return unreachable(err)
	}
	return nil
}

// leaveToGit is as if there was no rule: Git reads it from GitHub itself, without a key. It
// only returns if that fails.
func leaveToGit(remote, address string) error {
	git, err := exec.LookPath("git")
	if err != nil {
		return err
	}
	return syscall.Exec(git, []string{"git", "remote-https", remote, address}, os.Environ()) //nolint:gosec // Git asked for this
}

// ask has what came out of a wish. If the gatekeeper says no, the error is its reason.
func ask(ctx context.Context, wish protocol.Wish, details arguments) (jsontext.Value, error) {
	name, err := json.Marshal(wish)
	if err != nil {
		return nil, err
	}
	request := maps.Clone(details)
	request["do"] = name // whatever the agent gave there
	gate, err := connect(ctx, request)
	if err != nil {
		return nil, err
	}
	defer func() { _ = gate.Close() }()
	answer, err := io.ReadAll(gate)
	if err != nil {
		return nil, unreachable(err)
	}
	return protocol.DecodeAnswer(answer)
}

// connect also sends the first line. It says what the project wants.
func connect(ctx context.Context, request any) (*net.UnixConn, error) {
	line, err := protocol.EncodeLine(request)
	if err != nil {
		return nil, err
	}
	path, err := place()
	if err != nil {
		return nil, err
	}
	gate, err := new(net.Dialer).DialUnix(ctx, "unix", nil, &net.UnixAddr{Name: path, Net: "unix"})
	if err != nil {
		return nil, unreachable(err)
	}
	if _, err := gate.Write(line); err != nil {
		_ = gate.Close()
		return nil, unreachable(err)
	}
	return gate, nil
}

func place() (string, error) {
	if other := os.Getenv(PlaceVariable); other != "" {
		return other, nil
	}
	project, err := user.Current()
	if err != nil {
		return "", err
	}
	return fmt.Sprintf("/run/sleipnr-github/%s/gate", project.Username), nil
}

func unreachable(problem error) error {
	return protocol.Refuse("The gatekeeper can't be reached: %v", problem)
}
