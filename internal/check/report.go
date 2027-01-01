package check

import (
	"errors"
	"fmt"
	"io"
	"strings"
)

// report writes one line for each test. A failed one also gets its reason, in a line of its own.
type report struct {
	out    io.Writer
	all    int
	failed int
	// Without the report, nobody knows what the tests found.
	lost error
}

func (r *report) check(what string, problem error) {
	r.all++
	if problem == nil {
		r.write("ok    %s\n", what)
		return
	}
	r.failed++
	reasons := strings.ReplaceAll(problem.Error(), "\n", "\n      ")
	r.write("FAIL  %s\n      %s\n", what, reasons)
}

// inform is for news that is no failure.
func (r *report) inform(format string, details ...any) {
	r.write("info  %s\n", fmt.Sprintf(format, details...))
}

func (r *report) write(format string, details ...any) {
	_, err := fmt.Fprintf(r.out, format, details...)
	r.lost = errors.Join(r.lost, err)
}

func (r *report) result() error {
	if r.failed > 0 {
		return errors.Join(fmt.Errorf("%d of %d tests failed", r.failed, r.all), r.lost)
	}
	return r.lost
}
