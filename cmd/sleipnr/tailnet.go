package main

import (
	"context"
	"io"

	"github.com/dobosmarton/sleipnr/internal/mac/config"
	"github.com/dobosmarton/sleipnr/internal/mac/keychain"
	"github.com/dobosmarton/sleipnr/internal/mac/tailscale"
)

// streams are where the wizard asks, and where it and you hear the answers.
type streams struct {
	asks           io.Reader
	says, problems io.Writer
}

func changeTailnet(ctx context.Context, command string, arguments []string, with streams) error {
	if len(arguments) != 1 {
		return errUse
	}
	tailnet := tailscale.Of(config.FilesOf(arguments[0]), keychain.OfMacOS, tailscale.Host)
	switch command {
	case "show":
		return tailnet.Show(with.says)
	case "plan":
		return tailnet.Plan(ctx, with.says)
	case "apply":
		return tailnet.Apply(ctx, with.says)
	case "serve":
		return tailnet.Serve(ctx, with.asks, with.says, with.problems)
	default:
		return errUse
	}
}
