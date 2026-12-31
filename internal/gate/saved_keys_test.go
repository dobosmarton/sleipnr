package gate

import (
	"path/filepath"
	"strings"
	"testing"

	"github.com/dobosmarton/sleipnr/internal/fakegithub"
)

func TestEveryRepositoryHasALineWithoutItsKey(t *testing.T) {
	site := fakegithub.Start(t)
	site.OpenRepository("me/app")
	s := newSettings(t, site.Address)
	var lines strings.Builder
	noError(t, DescribeKeys(t.Context(), "p1", filepath.Join(filepath.Dir(s.Repositories), "settings.json"), &lines))
	expected := `{"project":"p1","repository":"me/app","folder":"app","login":"me","expires":"2027-03-30","problem":""}
{"project":"p1","repository":"me/new","folder":"new","login":"","expires":"","problem":"there is none yet"}
`
	if lines.String() != expected {
		t.Errorf("got %s", lines.String())
	}
}
