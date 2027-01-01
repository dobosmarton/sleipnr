package setup

import (
	"bytes"
	"embed"
	"io/fs"
	"path"
	"strings"
	"text/template"

	"github.com/dobosmarton/sleipnr/infra"
)

const (
	library = "/usr/local/lib/sleipnr"
	// The gatekeeper, and a project's way to it.
	installedProgram = library + "/sleipnr-server"
)

// files has what the server gets. Those in files/server have the same path there.
//
//go:embed files
var files embed.FS

// scripts are the ones of infra/, and where each of them goes.
var scripts = map[string]string{
	"scripts/network.sh":      "/usr/local/sbin/sleipnr-network",
	"scripts/idle.sh":         "/usr/local/sbin/sleipnr-idle",
	"scripts/claude_login.sh": "/usr/local/bin/sleipnr-claude-login",
	"scripts/file_door.py":    "/usr/local/bin/sleipnr-file-door",
	"scripts/exchange.py":     library + "/exchange.py",
	"lib/frames.py":           library + "/lib/frames.py",
	"lib/json_shapes.py":      library + "/lib/json_shapes.py",
	"lib/shared_folder.py":    library + "/lib/shared_folder.py",
	"lib/shared_list.py":      library + "/lib/shared_list.py",
}

// installFiles brings everything that is the same for all projects.
func (m machine) installFiles(server string) error {
	for name, place := range scripts {
		contents, err := infra.ForServer.ReadFile(name)
		if err != nil {
			return err
		}
		if err := m.write(place, contents, modeOf(place)); err != nil {
			return err
		}
	}
	details := struct{ Server string }{server}
	err := fs.WalkDir(files, "files/server", func(name string, entry fs.DirEntry, err error) error {
		if err != nil || entry.IsDir() {
			return err
		}
		return m.install(strings.TrimPrefix(name, "files/server/"), details)
	})
	if err != nil {
		return err
	}
	// The home of accounts that have none, and the lists of shared files.
	for _, folder := range []string{library + "/empty", "/etc/sleipnr/files"} {
		if err := m.makeFolder(folder); err != nil {
			return err
		}
	}
	return nil
}

func (m machine) install(name string, details any) error {
	return m.fill("server/"+name, "/"+name, details)
}

// fill writes one of the files, with the details in it.
func (m machine) fill(name, place string, details any) error {
	text, err := fs.ReadFile(files, "files/"+name)
	if err != nil {
		return err
	}
	draft, err := template.New(name).Option("missingkey=error").Parse(string(text))
	if err != nil {
		return err
	}
	var filled bytes.Buffer
	if err := draft.Execute(&filled, details); err != nil {
		return err
	}
	return m.write(place, filled.Bytes(), modeOf(place))
}

// modeOf knows by the folder what is a program, because Go doesn't keep the modes of files.
func modeOf(place string) fs.FileMode {
	switch path.Dir(place) {
	case "/usr/local/bin", "/usr/local/sbin":
		return forRunning
	default:
		return forEveryone
	}
}
