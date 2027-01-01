// Command sleipnr-server is everything of Sleipnr that runs on a server.
//
// Its parts trust each other as little as if they were separate programs: what a part may do
// comes from the account that starts it, never from this file.
package main

import (
	"context"
	"fmt"
	"io"
	"os"
	"os/signal"
	"syscall"

	"github.com/dobosmarton/sleipnr/internal/check"
	"github.com/dobosmarton/sleipnr/internal/door"
	"github.com/dobosmarton/sleipnr/internal/exchange"
	"github.com/dobosmarton/sleipnr/internal/gate"
	"github.com/dobosmarton/sleipnr/internal/protocol"
	"github.com/dobosmarton/sleipnr/internal/setup"
)

const usage = `This program belongs to Sleipnr. Its parts start it themselves:

  gate SETTINGS               answers one connection from a project
  check-push                  decides about one push, as a hook of Git
  saved-keys PROJECT SETTINGS says whether the keys of a project still work
  git-rules LIST              writes the rules that lead a project's Git to its gatekeeper
  git-remote REMOTE ADDRESS   brings a project's Git to its gatekeeper
  agent-tools                 offers the gatekeeper's tools to an agent
  file-door                   lets the Mac reach the exchange of a project, and nothing else
  exchange-files WORK LIST    reads and writes the shared files of a project, for the Mac
  check MAC PROJECT...        tests that this server is complete and closed, as root
  setup ID SERVER PROJECT...  installs Sleipnr on this server, as root
  prepare-home                brings a project what its agent needs, as that project
`

const (
	failed   = 1
	wrongUse = 2
)

func main() {
	// Nothing catches the signals to stop. These parts mostly wait for input, and would miss them.
	os.Exit(run(context.Background(), os.Args[0], os.Args[1:]))
}

func run(ctx context.Context, program string, arguments []string) int {
	if len(arguments) == 0 {
		fmt.Fprint(os.Stderr, usage)
		return wrongUse
	}
	var err error
	switch command, rest := arguments[0], arguments[1:]; {
	case command == "gate" && len(rest) == 1:
		err = answer(ctx, gate.Gate{Program: program, SettingsPath: rest[0]}, os.Stdin, os.Stdout)
	case command == gate.CheckPushCommand && len(rest) == 0:
		err = gate.CheckPush(ctx, os.Getenv(gate.SettingsVariable), os.Getenv(gate.RepositoryVariable), os.Stdin)
	case command == "saved-keys" && len(rest) == 2:
		err = gate.DescribeKeys(ctx, rest[0], rest[1], os.Stdout)
	case command == "git-rules" && len(rest) == 1:
		err = door.WriteRules(rest[0], os.Stdout)
	case command == "git-remote" && len(rest) == 2:
		err = door.BringGit(ctx, rest[0], rest[1], os.Stdin, os.Stdout)
	case command == "agent-tools" && len(rest) == 0:
		err = door.ServeTools(ctx, os.Stdin, os.Stdout)
	case command == "file-door" && len(rest) == 0:
		err = openFileDoor(ctx, os.Stdin, os.Stdout)
	case command == "exchange-files" && len(rest) == 2:
		err = exchange.New(rest[0], rest[1]).Serve(os.Stdin, os.Stdout)
	case command == "check" && len(rest) >= 2:
		err = check.Run(ctx, rest[0], rest[1:], os.Stdout)
	case command == "setup" && len(rest) >= 3:
		err = setup.Run(ctx, setup.Order{ID: rest[0], Server: rest[1], Projects: rest[2:], Program: program}, os.Stdout)
	case command == setup.PrepareHomeCommand && len(rest) == 0:
		err = setup.PrepareHome(ctx, os.Getenv("HOME"), os.Stdout)
	default:
		fmt.Fprint(os.Stderr, usage)
		return wrongUse
	}
	if err != nil {
		fmt.Fprintln(os.Stderr, err)
		return failed
	}
	return 0
}

// answer also tells the project if something is wrong.
func answer(ctx context.Context, g gate.Gate, requests io.Reader, answers io.Writer) error {
	// Without this, Go ends the program when the project has hung up, and the log has no reason.
	signal.Notify(make(chan os.Signal, 1), syscall.SIGPIPE)
	err := g.Answer(ctx, requests, answers)
	if err != nil {
		// The project may have hung up already. Then the reason is only in the log.
		_, _ = answers.Write(protocol.EncodeRefusal(err.Error()))
	}
	return err
}

func openFileDoor(ctx context.Context, requests *os.File, answers io.Writer) error {
	own, err := exchange.OwnDoor()
	if err != nil {
		return err
	}
	return own.PassOn(ctx, requests, answers)
}
