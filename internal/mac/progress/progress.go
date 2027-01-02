// Package progress shows that something takes a while.
package progress

import (
	"fmt"
	"io"
	"os"
	"sync"
	"time"
)

// The start of the line, without what was there.
const clean = "\r\x1b[2K"

// Working says what it is, until you call done. In a terminal, the line moves and is gone afterwards.
func Working(says io.Writer, what string) (done func()) {
	if isTerminal(says) {
		return moving(says, what)
	}
	_, _ = fmt.Fprintln(says, what, "...")
	return func() {}
}

func moving(says io.Writer, what string) (done func()) {
	started := time.Now()
	stop, stopped := make(chan struct{}), make(chan struct{})
	go func() {
		defer close(stopped)
		everySecond := time.NewTicker(time.Second)
		defer everySecond.Stop()
		for {
			_, _ = fmt.Fprintf(says, "%s%s ... %s", clean, what, time.Since(started).Round(time.Second))
			select {
			case <-everySecond.C:
			case <-stop:
				_, _ = fmt.Fprint(says, clean)
				return
			}
		}
	}()
	return sync.OnceFunc(func() {
		close(stop)
		<-stopped // or its last words could come in between what you say next
	})
}

func isTerminal(says io.Writer) bool {
	file, isFile := says.(*os.File)
	if !isFile {
		return false
	}
	details, err := file.Stat()
	return err == nil && details.Mode()&os.ModeCharDevice != 0
}
