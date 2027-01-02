package main

import (
	"context"
	"encoding/json/v2"
	"errors"
	"flag"
	"fmt"
	"io"
	"os"
	"slices"

	"github.com/dobosmarton/sleipnr/internal/mac/background"
	"github.com/dobosmarton/sleipnr/internal/mac/config"
	"github.com/dobosmarton/sleipnr/internal/mac/filesync"
	"github.com/dobosmarton/sleipnr/internal/mac/notice"
	"github.com/dobosmarton/sleipnr/internal/mac/tailnet"
)

// How many words follow each command.
var wordsAfter = map[string]int{
	"once": 2, "compare": 2, "watch": 2, "start": 2, "stop": 2, "background": 2, "start-over": 2, "allow-full-keys": 3,
}

func files(ctx context.Context, command string, arguments []string, says, problems io.Writer) error {
	flags := flag.NewFlagSet(command, flag.ContinueOnError)
	flags.SetOutput(io.Discard)
	isForWizard := flags.Bool("json", false, "")
	if flags.Parse(arguments) != nil || flags.NArg() == 0 || flags.NArg() != wordsAfter[command] {
		return errUse
	}
	one := project{config.FilesOf(flags.Arg(0)), flags.Arg(1)}
	write := writeForPerson
	if *isForWizard {
		write = writeForWizard
	}
	switch command {
	case "once":
		report, err := one.ask(ctx, (*filesync.Project).Sync)
		return errors.Join(err, write(says, report))
	case "compare":
		report, err := one.ask(ctx, (*filesync.Project).Compare)
		return errors.Join(err, write(says, report))
	case "watch":
		notify := func(news string) { notice.Show(ctx, news) }
		filesync.New(one.files, one.name).Watch(ctx, one.connect, notify, problems)
		return nil
	case "start":
		return one.start(ctx)
	case "stop":
		return one.stop(ctx)
	case "background":
		return one.tellState(ctx, says)
	case "start-over":
		return filesync.StartOver(ctx, one.files, one.name)
	case "allow-full-keys":
		return filesync.AllowFullKeys(ctx, one.files, one.name, flags.Arg(2))
	default:
		return errUse
	}
}

type project struct {
	files config.Files
	name  string
}

func (p project) connect(ctx context.Context, do func(*filesync.Connection) error) error {
	device, err := tailnet.FindServer(ctx, p.files.Name)
	if err != nil {
		return err
	}
	return filesync.Connect(ctx, device, p.name, do)
}

func (p project) start(ctx context.Context) error {
	programs, program, err := p.inBackground()
	if err != nil {
		return err
	}
	return programs.Install(ctx, program)
}

func (p project) stop(ctx context.Context) error {
	programs, program, err := p.inBackground()
	if err != nil {
		return err
	}
	return programs.Remove(ctx, program.Label)
}

func (p project) tellState(ctx context.Context, says io.Writer) error {
	programs, program, err := p.inBackground()
	if err != nil {
		return err
	}
	state, err := programs.Look(ctx, program)
	if err != nil {
		return err
	}
	return tellWizard(says, state)
}

// inBackground is an error for a project that the config doesn't have.
func (p project) inBackground() (programs background.Programs, program background.Program, err error) {
	server, err := p.files.Server()
	if err != nil {
		return programs, program, err
	}
	if _, err := server.Sharing(p.name); err != nil {
		return programs, program, err
	}
	home, err := os.UserHomeDir()
	if err != nil {
		return programs, program, err
	}
	self, err := os.Executable()
	if err != nil {
		return programs, program, err
	}
	program, err = filesync.InBackground(p.files, p.name, self)
	return background.Of(home), program, err
}

type question func(*filesync.Project, context.Context, *filesync.Connection) (filesync.Report, error)

// ask has the folders that worked also if there was a problem with another.
func (p project) ask(ctx context.Context, question question) (report filesync.Report, err error) {
	err = p.connect(ctx, func(server *filesync.Connection) (err error) {
		report, err = question(filesync.New(p.files, p.name), ctx, server)
		return err
	})
	return report, err
}

func writeForPerson(says io.Writer, report filesync.Report) error {
	lines := slices.Clone(report.News)
	for _, result := range report.Results {
		lines = append(lines, result.Folder+": "+result.String())
	}
	for _, line := range lines {
		if _, err := fmt.Fprintln(says, line); err != nil {
			return err
		}
	}
	return nil
}

// report is for the wizard. infra/lib/file_sync.py reads it.
type report struct {
	News    []string `json:"news"`
	Folders []folder `json:"folders"`
}

type folder struct {
	Name      string            `json:"name"`
	Different int               `json:"different"`
	Refused   map[string]string `json:"refused"`
	Text      string            `json:"text"`
}

func writeForWizard(says io.Writer, found filesync.Report) error {
	folders := make([]folder, len(found.Results))
	for number, result := range found.Results {
		folders[number] = folder{result.Folder, result.Different, result.Refused, result.String()}
	}
	return json.MarshalWrite(says, report{found.News, folders})
}
