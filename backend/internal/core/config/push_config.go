package config

import (
	"github.com/itsLeonB/ungerr"
	"github.com/kelseyhightower/envconfig"
)

type Push struct {
	VapidPublicKey  string `split_words:"true"`
	VapidPrivateKey string `split_words:"true"`
	VapidSubject    string `split_words:"true"`
}

func LoadPush() (Push, error) {
	var cfg Push
	if err := envconfig.Process(cfg.Prefix(), &cfg); err != nil {
		return Push{}, ungerr.Wrap(err, "error loading push config")
	}
	if (cfg.VapidPublicKey != "" || cfg.VapidPrivateKey != "" || cfg.VapidSubject != "") && !cfg.Enabled() {
		return Push{}, ungerr.Unknown("PUSH_VAPID_PUBLIC_KEY, PUSH_VAPID_PRIVATE_KEY, and PUSH_VAPID_SUBJECT must all be set or all be empty")
	}
	return cfg, nil
}

func (p Push) Enabled() bool {
	return p.VapidPublicKey != "" && p.VapidPrivateKey != "" && p.VapidSubject != ""
}

func (Push) Prefix() string {
	return "PUSH"
}
