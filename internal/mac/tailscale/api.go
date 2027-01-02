package tailscale

import (
	"context"
	"net/http"
	"slices"
	"strings"
	"time"
)

// "-" stands for the tailnet that the key belongs to.
const (
	own            = "tailnet/-/"
	rulesOf        = own + "acl"
	settingsOf     = own + "settings"
	dnsOf          = own + "dns/preferences"
	keysOf         = own + "keys"
	devicesOf      = own + "devices"
	rightToDNS     = "dns"
	rightToDevices = "devices:core"
)

// What the key of the wizard must be allowed to do, by Tailscale's own names.
var rights = []string{"policy_file", "feature_settings", "networking_settings", rightToDNS, rightToDevices}

// --- Rules ---

// settings are those that belong to the rules. Nil is for one that Tailscale doesn't say.
type settings struct {
	NeedsApproval *bool `json:"devicesApprovalOn"`
}

// state is what Tailscale has now.
type state struct {
	policy   any
	settings settings
	version  string
}

func (a access) read(ctx context.Context) (state, error) {
	said, err := a.call(ctx, http.MethodGet, rulesOf, nil)
	if err != nil {
		return state{}, err
	}
	policy, err := parse[any](said, "rules")
	if err != nil {
		return state{}, err
	}
	now, err := ask[settings](ctx, a, settingsOf, "settings")
	return state{policy, now, said.version}, err
}

// --- Names ---

// namesAreOn is about MagicDNS, which gives devices a name, and HTTPS, which gives that name a
// certificate.
func (a access) namesAreOn(ctx context.Context) (bool, error) {
	if err := a.need(rightToDNS); err != nil {
		return false, err
	}
	dns, err := ask[struct {
		IsOn bool `json:"magicDNS"`
	}](ctx, a, dnsOf, "names")
	if err != nil {
		return false, err
	}
	https, err := ask[struct {
		IsOn bool `json:"httpsEnabled"`
	}](ctx, a, settingsOf, "settings")
	return dns.IsOn && https.IsOn, err
}

func (a access) turnOnNames(ctx context.Context) error {
	if _, err := a.call(ctx, http.MethodPost, dnsOf, map[string]bool{"magicDNS": true}); err != nil {
		return err
	}
	_, err := a.call(ctx, http.MethodPatch, settingsOf, map[string]bool{"httpsEnabled": true})
	return err
}

// --- Devices ---

// device is one as Tailscale itself knows it, also before it is approved.
type device struct {
	ID         string   `json:"nodeId"`
	DNSName    string   `json:"name"`
	Owner      string   `json:"user"`
	IsApproved bool     `json:"authorized"`
	Created    string   `json:"created"`
	Tags       []string `json:"tags"`
}

func (d device) name() string {
	first, _, _ := strings.Cut(d.DNSName, ".")
	return first
}

// since is empty if Tailscale doesn't say it.
func (d device) since() string {
	created, err := time.Parse(time.RFC3339, d.Created)
	if err != nil {
		return ""
	}
	return created.UTC().Format("2 January, 15:04 UTC")
}

func (a access) devices(ctx context.Context) ([]device, error) {
	found, err := ask[struct {
		Devices []device `json:"devices"`
	}](ctx, a, devicesOf, "devices")
	// Without a device that is there, or its ID, an older one could look like a new one.
	isWhole := found.Devices != nil && !slices.ContainsFunc(found.Devices, func(one device) bool { return one.ID == "" })
	if err == nil && !isWhole {
		err = unreadable("devices")
	}
	return found.Devices, err
}

func (a access) devicesNamed(ctx context.Context, names []string) ([]device, error) {
	found, err := a.devices(ctx)
	return slices.DeleteFunc(found, func(one device) bool { return !slices.Contains(names, one.name()) }), err
}

func (a access) approve(ctx context.Context, one device) error {
	if err := a.need(rightToDevices); err != nil {
		return err
	}
	_, err := a.call(ctx, http.MethodPost, "device/"+one.ID+"/authorized", map[string]bool{"authorized": true})
	return err
}

func (a access) remove(ctx context.Context, one device) error {
	if err := a.need(rightToDevices); err != nil {
		return err
	}
	_, err := a.call(ctx, http.MethodDelete, "device/"+one.ID, nil)
	return err
}

// ask reads one thing.
func ask[T any](ctx context.Context, a access, resource, what string) (found T, err error) {
	said, err := a.call(ctx, http.MethodGet, resource, nil)
	if err != nil {
		return found, err
	}
	return parse[T](said, what)
}
