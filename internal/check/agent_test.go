package check

import (
	"slices"
	"testing"
)

func TestANameOfADeviceStaysInItsLine(t *testing.T) {
	for label, expected := range map[string]string{
		"Mac": "Mac", "": "An app", " My\n ok    Mac\t": "My ok Mac", "\x1b[2J": "[2J", "é 日本": "é 日本",
	} {
		if got := plain(label); got != expected {
			t.Errorf("%q: got %q", label, got)
		}
	}
}

func TestAnAppThatIsNotConnectedWasNotTested(t *testing.T) {
	lines, _ := newFakeServer(t).check()
	expected := "iPhone is not connected, so its Remote Control setting was not tested"
	if !slices.Contains(lines["info"], expected) || slices.Contains(lines["ok"], "p1 can't control Rex on iPhone") {
		t.Errorf("got %q", lines)
	}
}

func TestWithoutAnAppThereIsNothingToTest(t *testing.T) {
	f := newFakeServer(t)
	for _, project := range theProjects {
		says("session of "+project+": rex client ls --json", `{"clients": []}`)(f)
	}
	if _, err := f.check(); err != nil {
		t.Errorf("got %v", err)
	}
}
