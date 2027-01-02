package tailscale

import (
	"slices"
	"strings"
	"testing"
)

func TestOnlyWhatIsNearAChangeIsShown(t *testing.T) {
	before := strings.Split("a b c d e f g h i j k l m n", " ")
	after := strings.Split("a b c d X f g h i j k l m n Y", " ")
	expected := []string{
		"  b", "  c", "  d", "- e", "+ X", "  f", "  g", "  h", "  ...",
		"  l", "  m", "  n", "+ Y",
	}
	if got := onlyAroundChanges(compare(before, after)); !slices.Equal(got, expected) {
		t.Errorf("got %q", got)
	}
}

func TestTheOrderOfNamesIsNoDifference(t *testing.T) {
	got, err := differences(
		map[string]any{"b": []any{"x", "y"}, "a": 1},
		struct {
			A int      `json:"a"`
			B []string `json:"b"`
		}{1, []string{"x", "y"}},
	)
	if err != nil || len(got) > 0 {
		t.Errorf("got %q, %v", got, err)
	}
	// In a list, it is.
	if got, err = differences([]string{"x", "y"}, []string{"y", "x"}); err != nil || len(got) == 0 {
		t.Errorf("got %q, %v", got, err)
	}
}

func TestNothingAndSomethingDiffer(t *testing.T) {
	got, err := differences(nil, map[string]int{"a": 1})
	if err != nil || !slices.Equal(got, []string{"- null", "+ {", `+   "a": 1`, "+ }"}) {
		t.Errorf("got %q, %v", got, err)
	}
}
