package check

import (
	"errors"
	"strings"
	"testing"
)

func TestTheReportSaysWhatFailedAndWhy(t *testing.T) {
	var out strings.Builder
	r := &report{out: &out}
	r.check("one", nil)
	r.check("two", errors.Join(errors.New("first"), errors.New("second")))
	r.inform("%s news", "good")
	expected := "ok    one\nFAIL  two\n      first\n      second\ninfo  good news\n"
	if out.String() != expected {
		t.Errorf("got %q", out.String())
	}
	if err := r.result(); err == nil || err.Error() != "1 of 2 tests failed" {
		t.Errorf("got %v", err)
	}
}

type closed struct{}

func (closed) Write([]byte) (int, error) { return 0, errors.New("nobody listens") }

func TestAReportThatGetsLostIsNoSuccess(t *testing.T) {
	r := &report{out: closed{}}
	r.check("one", nil)
	if err := r.result(); err == nil {
		t.Error("it passed")
	}
}
