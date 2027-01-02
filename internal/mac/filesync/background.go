package filesync

import (
	"os/exec"
	"path/filepath"

	"github.com/dobosmarton/sleipnr/internal/mac/background"
	"github.com/dobosmarton/sleipnr/internal/mac/config"
)

const systemFolders = "/usr/bin:/bin:/usr/sbin:/sbin"

// InBackground is the program that syncs a project from now on. There is one for each, so that no project
// keeps another one waiting. It never wakes the server, and asks you nothing. Self is this program.
func InBackground(files config.Files, project, self string) (background.Program, error) {
	path, err := filepath.Abs(files.Path())
	if err != nil {
		return background.Program{}, err
	}
	code, err := background.CodeOf(self)
	if err != nil {
		return background.Program{}, err
	}
	return background.Program{
		Label:       "sleipnr.files-" + files.Name + "-" + project,
		Command:     []string{self, "files", "watch", path, project},
		Log:         "sleipnr-files.log",
		Environment: map[string]string{"PATH": folderOfTailscale() + ":" + systemFolders, "SLEIPNR_CODE": code},
	}, nil
}

// folderOfTailscale is where your terminal finds it. A program in the background doesn't know that.
func folderOfTailscale() string {
	tailscale, err := exec.LookPath("tailscale")
	if err != nil {
		return "/usr/local/bin"
	}
	return filepath.Dir(tailscale)
}
