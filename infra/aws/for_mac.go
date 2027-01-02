// Package aws has the files in this folder that the program on the Mac brings to AWS.
package aws

import _ "embed"

// WakeTemplate is for the stack that wakes a server.
//
//go:embed wake.yaml
var WakeTemplate string

// WakeFunction is the code in it that runs in AWS.
//
//go:embed wake_function.py
var WakeFunction string
