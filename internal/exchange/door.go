package exchange

import (
	"context"
	"errors"
	"fmt"
	"io"
	"net"
	"os"
	"os/user"
	"strconv"
	"strings"
)

// Door is what the file account of a project starts instead of a shell, such as p1-files. All it
// does is connect the Mac to the exchange of this project. The account has no other rights, not
// even to the project's files.
type Door struct {
	// Place is where the exchange listens.
	Place string
}

// OwnDoor is the one for the account that runs this.
func OwnDoor() (Door, error) {
	account, err := user.LookupId(strconv.Itoa(os.Getuid()))
	if err != nil {
		return Door{}, err
	}
	return doorOf(account.Username), nil
}

func doorOf(account string) Door {
	project := strings.TrimSuffix(account, "-files")
	return Door{fmt.Sprintf("/run/sleipnr-files/%s/exchange", project)}
}

// PassOn returns when the exchange has said everything. The Mac may keep its end open then.
func (d Door) PassOn(ctx context.Context, requests *os.File, answers io.Writer) error {
	isOne, err := isTerminal(requests)
	if err != nil {
		return err
	}
	if isOne {
		return errors.New("this account only exchanges shared files, so it opens no terminal")
	}
	exchange, err := new(net.Dialer).DialUnix(ctx, "unix", nil, &net.UnixAddr{Name: d.Place, Net: "unix"})
	if err != nil {
		return err
	}
	defer func() { _ = exchange.Close() }()
	go func() {
		// If the exchange hangs up in between, its answers end too.
		_, _ = io.Copy(exchange, struct{ io.Reader }{requests})
		_ = exchange.CloseWrite()
	}()
	// These wrappers keep the copying in Go, for the reason that internal/door has.
	_, err = io.Copy(struct{ io.Writer }{answers}, exchange)
	return err
}

// isTerminal is also true for other devices, except for the one that stands for nothing.
func isTerminal(file *os.File) (bool, error) {
	details, err := file.Stat()
	if err != nil {
		return false, err
	}
	nothing, err := os.Stat(os.DevNull)
	if err != nil {
		return false, err
	}
	return details.Mode()&os.ModeCharDevice != 0 && !os.SameFile(details, nothing), nil
}
