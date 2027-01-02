// Package plist makes files in the format that macOS has for settings. Apple's own plutil writes them.
package plist

import (
	"bytes"
	"context"
	"fmt"
	"os/exec"
	"strings"
)

const plutil = "/usr/bin/plutil"

// Text is for what people may want to read.
func Text(ctx context.Context, settings []byte) ([]byte, error) {
	return convert(ctx, "xml1", settings)
}

// Binary is what most programs of Apple write.
func Binary(ctx context.Context, settings []byte) ([]byte, error) {
	return convert(ctx, "binary1", settings)
}

// convert takes the settings as JSON.
func convert(ctx context.Context, format string, settings []byte) ([]byte, error) {
	command := exec.CommandContext(ctx, plutil, "-convert", format, "-o", "-", "-") //nolint:gosec // the format is one of the two above
	command.Stdin = bytes.NewReader(settings)
	var problem strings.Builder
	command.Stderr = &problem
	converted, err := command.Output()
	if err != nil {
		return nil, fmt.Errorf("macOS did not take these settings: %w %s", err, strings.TrimSpace(problem.String()))
	}
	return converted, nil
}
