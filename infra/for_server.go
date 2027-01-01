// Package infra has the scripts in this folder that the setup brings to a server.
package infra

import "embed"

// ForServer has them under their names in this folder.
//
//go:embed scripts/network.sh scripts/idle.sh scripts/claude_login.sh
var ForServer embed.FS
