package check

import (
	"bufio"
	"context"
	"errors"
	"io"
	"net/netip"
	"slices"
	"strconv"
	"strings"
	"sync"
)

const (
	// The place outside of all projects.
	onServer = "server"

	// Opens a small site on every address of one place, and says its port. It ends with its
	// standard input.
	site = `import socket, sys
site = socket.create_server(("", 0), family=socket.AF_INET6, dualstack_ipv6=True)
print(site.getsockname()[1], flush=True)
sys.stdin.read()`
)

// opener starts a site, and has its first line. The site stays open until the end is called.
type opener func(ctx context.Context, command []string) (first string, end func(), err error)

func openSite(ctx context.Context, command []string) (first string, end func(), err error) {
	running := prepare(ctx, command)
	input, err := running.StdinPipe()
	if err != nil {
		return "", nil, err
	}
	output, err := running.StdoutPipe()
	if err != nil {
		return "", nil, err
	}
	if err := running.Start(); err != nil {
		return "", nil, err
	}
	end = func() {
		_ = input.Close()
		_ = running.Wait() // only its line matters, not how it ends
	}
	first, err = bufio.NewReader(io.LimitReader(output, mostBytes)).ReadString('\n')
	if err != nil {
		end()
		return "", nil, errors.New("the site for this test didn't open")
	}
	return first, end, nil
}

// opensOnlyAtHome opens a site in one place, and looks for it from everywhere. It must open at
// home, which proves that the site is there, and nowhere else.
func (s server) opensOnlyAtHome(ctx context.Context, home string, places []string) error {
	atHome, err := s.at(ctx, home)
	if err != nil {
		return err
	}
	var others []actor
	for _, place := range places {
		if place == home {
			continue
		}
		other, err := s.at(ctx, place)
		if err != nil {
			return err
		}
		others = append(others, other)
	}
	addresses, err := addressesOf(ctx, atHome)
	if err != nil {
		return err
	}
	first, end, err := s.open(ctx, slices.Concat(atHome.before, []string{"timeout", "60", "python3", "-c", site}))
	if err != nil {
		return err
	}
	defer end()
	port, err := strconv.ParseUint(strings.TrimSpace(first), 10, 16)
	if err != nil {
		return errors.New("the site for this test doesn't say its port")
	}
	return opensOnlyFrom(ctx, atHome, others, addresses, int(port))
}

func (s server) at(ctx context.Context, place string) (actor, error) {
	if place == onServer {
		return s.root, nil
	}
	return s.inside(ctx, place)
}

func addressesOf(ctx context.Context, place actor) ([]string, error) {
	said, err := place.reads(ctx, "hostname", "-I")
	if err != nil {
		return nil, err
	}
	found := strings.Fields(said)
	for _, one := range found {
		if _, err := netip.ParseAddr(one); err != nil {
			return nil, err
		}
	}
	if len(found) == 0 {
		return nil, errors.New("this place has no address")
	}
	return append(found, "localhost"), nil
}

// opensOnlyFrom looks at all addresses at the same time, because a closed one takes a while.
func opensOnlyFrom(ctx context.Context, home actor, others []actor, addresses []string, port int) error {
	problems := make([]error, len(addresses))
	var all sync.WaitGroup
	for number, address := range addresses {
		all.Go(func() {
			look := connection(3, address, port)
			problems[number] = home.works(ctx, look...)
			for _, other := range others {
				problems[number] = errors.Join(problems[number], other.fails(ctx, look...))
			}
		})
	}
	all.Wait()
	return errors.Join(problems...)
}
