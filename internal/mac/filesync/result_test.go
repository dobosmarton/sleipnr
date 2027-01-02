package filesync

import (
	"strings"
	"testing"
)

func TestALongNameHidesNothing(t *testing.T) {
	for name, expected := range map[string]string{
		"notes/a.md":                     "notes/a.md",
		strings.Repeat("ö", longestName): strings.Repeat("ö", longestName),
		"notes/" + strings.Repeat("x", 200) + "/the end of it.md": "notes/" + strings.Repeat("x", 43) + "…" + strings.Repeat("x", 13) + "/the end of it.md",
	} {
		if got := short(name); got != expected {
			t.Errorf("%q: got %q", name, got)
		}
		result := Result{Refused: map[string]string{name: isProgram}, Busy: []string{name}}
		if text := result.String(); strings.Count(text, expected+" ") != 2 {
			t.Errorf("%q: got %q", name, text)
		}
	}
}
