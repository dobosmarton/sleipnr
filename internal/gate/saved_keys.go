package gate

import (
	"context"
	"io"

	"github.com/dobosmarton/sleipnr/internal/github"
	"github.com/dobosmarton/sleipnr/internal/protocol"
)

const noKeyYet = "there is none yet"

// DescribeKeys tells the wizard whether the saved keys of a project still work: one line for
// each repository. The keys themselves are not part of it.
func DescribeKeys(ctx context.Context, project, settingsPath string, lines io.Writer) error {
	s, err := readSettings(settingsPath)
	if err != nil {
		return err
	}
	for _, repository := range s.names() {
		checked, err := s.checkKeyOf(ctx, repository)
		if err != nil {
			return err
		}
		line, err := protocol.EncodeLine(struct {
			Project    string `json:"project"`
			Repository string `json:"repository"`
			Folder     string `json:"folder"`
			github.KeyCheck
		}{project, repository, s.folders[repository], checked})
		if err != nil {
			return err
		}
		if _, err := lines.Write(line); err != nil {
			return err
		}
	}
	return nil
}

func (s *settings) checkKeyOf(ctx context.Context, repository string) (github.KeyCheck, error) {
	key, err := s.keyOf(repository)
	if err != nil {
		return github.KeyCheck{}, err
	}
	if key == "" {
		return github.KeyCheck{Problem: noKeyYet}, nil
	}
	return github.CheckKey(ctx, github.Site{Web: s.GitHub, API: s.API}, repository, key)
}
