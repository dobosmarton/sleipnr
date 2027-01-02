package main

import (
	"context"
	"encoding/json/v2"
	"errors"
	"flag"
	"fmt"
	"io"
	"slices"

	"github.com/dobosmarton/sleipnr/internal/mac/config"
	"github.com/dobosmarton/sleipnr/internal/mac/filesync"
	"github.com/dobosmarton/sleipnr/internal/mac/notice"
	"github.com/dobosmarton/sleipnr/internal/mac/tailnet"
)

// How many words follow each command.
var wordsAfter = map[string]int{"once": 2, "compare": 2, "watch": 2, "start-over": 2, "allow-full-keys": 3}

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

// answer is for the wizard. infra/lib/file_sync.py reads it.
type answer struct {
	News    []string `json:"news"`
	Folders []folder `json:"folders"`
}

type folder struct {
	Name      string            `json:"name"`
	Different int               `json:"different"`
	Refused   map[string]string `json:"refused"`
	Text      string            `json:"text"`
}

func writeForWizard(says io.Writer, report filesync.Report) error {
	folders := make([]folder, len(report.Results))
	for number, result := range report.Results {
		folders[number] = folder{result.Folder, result.Different, result.Refused, result.String()}
	}
	return json.MarshalWrite(says, answer{report.News, folders})
}
