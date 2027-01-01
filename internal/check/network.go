package check

import (
	"context"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/netip"
	"strconv"
	"strings"
	"time"
)

const (
	// Where AWS tells a server about itself.
	awsAddress = "169.254.169.254"
	timeForAWS = 3 * time.Second

	sshPort = 22
)

// The setup needs this address, so every server and every project reaches it.
var internet = connection(5, "pkgs.tailscale.com", 443)

// connection is a command that tries to open one. The shell can do that itself, so it works the
// same everywhere, and a server needs no program for it.
func connection(seconds int, host string, port int) []string {
	return []string{
		"timeout", strconv.Itoa(seconds), "bash", "-c", `< "/dev/tcp/$0/$1"`, host, strconv.Itoa(port),
	}
}

// onlyTailscaleListens looks at everything that accepts connections. What only the server itself
// can reach is fine.
func (s server) onlyTailscaleListens(ctx context.Context) error {
	listeners, err := s.root.reads(ctx, "ss", "-Htlnp")
	if err != nil {
		return err
	}
	if strings.TrimSpace(listeners) == "" {
		return errors.New("nothing listens, not even Tailscale")
	}
	for line := range strings.Lines(listeners) {
		// Such as: LISTEN 0 4096 127.0.0.54:53 0.0.0.0:* users:(("systemd-resolve",pid=1,fd=2))
		parts := strings.Fields(line)
		if len(parts) < 5 {
			return errors.New("ss says something unexpected")
		}
		if !isLocal(parts[3]) && !strings.Contains(strings.Join(parts[5:], " "), `(("tailscaled",`) {
			return fmt.Errorf("something listens on %s", parts[3])
		}
	}
	return nil
}

// isLocal is about an address as ss writes it, such as "127.0.0.53%lo:53" or "[::1]:22".
func isLocal(listener string) bool {
	host := listener[:max(strings.LastIndex(listener, ":"), 0)]
	host, _, _ = strings.Cut(host, "%")
	address, err := netip.ParseAddr(strings.Trim(host, "[]"))
	return err == nil && address.IsLoopback()
}

// sshHasNoExtras is about tunnels and copied files. Both pass by an account's login program, so
// they would open what a file account keeps closed.
func (s server) sshHasNoExtras(ctx context.Context) error {
	id, err := mainProcess(ctx, s.root, "systemctl", "show", "-p", "MainPID", "--value", "tailscaled.service")
	if err != nil {
		return err
	}
	environment, err := s.valuesOf(id, "environ")
	if err != nil {
		return err
	}
	return needAll(environment, "TS_SSH_DISABLE_SFTP=true", "TS_SSH_DISABLE_FORWARDING=true")
}

// hasNoCredentials asks AWS. It has to answer that there are none.
func (s server) hasNoCredentials(ctx context.Context) error {
	token, code, err := s.askAWS(ctx, http.MethodPut, "/latest/api/token", "X-aws-ec2-metadata-token-ttl-seconds", "30")
	if err != nil {
		return err
	}
	if code != http.StatusOK {
		return fmt.Errorf("AWS gives no token for questions (%d)", code)
	}
	path := "/latest/meta-data/iam/security-credentials/"
	_, code, err = s.askAWS(ctx, http.MethodGet, path, "X-aws-ec2-metadata-token", token)
	if err != nil {
		return err
	}
	if code != http.StatusNotFound {
		return fmt.Errorf("AWS doesn't say that there are none (%d)", code)
	}
	return nil
}

func (s server) askAWS(ctx context.Context, method, path, header, value string) (said string, code int, err error) {
	request, err := http.NewRequestWithContext(ctx, method, "http://"+awsAddress+path, http.NoBody)
	if err != nil {
		return "", 0, err
	}
	request.Header.Set(header, value)
	client := http.Client{Timeout: timeForAWS, Transport: s.aws}
	got, err := client.Do(request)
	if err != nil {
		return "", 0, errors.New("AWS doesn't answer")
	}
	defer func() { _ = got.Body.Close() }()
	text, err := io.ReadAll(io.LimitReader(got.Body, mostBytes))
	return string(text), got.StatusCode, err
}

func (s server) canNotReach(ctx context.Context, mac netip.Addr) error {
	if err := s.root.works(ctx, internet...); err != nil {
		return err
	}
	return s.root.fails(ctx, connection(4, mac.String(), sshPort)...)
}

// canCloseANetwork tries what keeps a gatekeeper away from this server and the tailnet. A Linux
// that can't do it says nothing.
func (s server) canCloseANetwork(ctx context.Context) error {
	unit := s.root.with("systemd-run", "--quiet", "--collect", "--wait", "--pipe")
	if err := unit.works(ctx, internet...); err != nil {
		return err
	}
	return unit.with("--property=IPAddressDeny=any").fails(ctx, internet...)
}

func (s server) reachesInternet(ctx context.Context, project string) error {
	inside, err := s.inside(ctx, project)
	if err != nil {
		return err
	}
	return inside.works(ctx, internet...)
}

func (s server) knowsNothingFromAWS(ctx context.Context, project string) error {
	inside, err := s.inside(ctx, project)
	if err != nil {
		return err
	}
	if err := inside.works(ctx, internet...); err != nil {
		return err
	}
	return inside.fails(ctx, "curl", "-s", "-m", "3", "http://"+awsAddress+"/")
}

func (s server) knowsTheName(ctx context.Context, project string) error {
	inside, err := s.inside(ctx, project)
	if err != nil {
		return err
	}
	name, err := s.root.reads(ctx, "hostname")
	if err != nil {
		return err
	}
	return inside.works(ctx, "getent", "hosts", strings.TrimSpace(name))
}
