package main

import (
	"context"
	"encoding/json/v2"
	"io"

	"github.com/dobosmarton/sleipnr/internal/mac/config"
	"github.com/dobosmarton/sleipnr/internal/mac/wake"
)

type wakeCommand func(context.Context, wake.Waker, io.Writer) error

var wakeCommands = map[string]wakeCommand{
	"plan":    do(wake.Waker.Plan),
	"apply":   do(wake.Waker.Apply),
	"renew":   do(wake.Waker.Renew),
	"phone":   do(wake.Waker.Phone),
	"watch":   do(wake.Waker.Watch),
	"unwatch": do(wake.Waker.Unwatch),
	"now":     do(wake.Waker.Now),
	"remove":  do(wake.Waker.Remove),

	"missing-on-mac":   answer(wake.Waker.MissingOnMac),
	"missing-on-phone": answer(wake.Waker.MissingOnPhone),
	"missing-call":     answer(wake.Waker.MissingCall),
	"remains":          answer(wake.Waker.Remains),
}

func do(action func(wake.Waker, context.Context) error) wakeCommand {
	return func(ctx context.Context, waker wake.Waker, _ io.Writer) error { return action(waker, ctx) }
}

func answer[T any](question func(wake.Waker, context.Context) (T, error)) wakeCommand {
	return func(ctx context.Context, waker wake.Waker, says io.Writer) error {
		found, err := question(waker, ctx)
		if err != nil {
			return err
		}
		return tellWizard(says, found)
	}
}

// tellWizard is for a question with one answer. infra/lib/mac_program.py reads it.
func tellWizard(says io.Writer, found any) error {
	return json.MarshalWrite(says, map[string]any{"answer": found})
}

func wakeUp(ctx context.Context, command string, arguments []string, says io.Writer) error {
	run, isOne := wakeCommands[command]
	if !isOne || len(arguments) != 1 {
		return errUse
	}
	here, err := findPlaces()
	if err != nil {
		return err
	}
	waker, err := wake.For(config.FilesOf(arguments[0]), wake.MacOf(here.home, here.self), says)
	if err != nil {
		return err
	}
	return run(ctx, waker, says)
}
