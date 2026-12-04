package main

import (
	"encoding/json"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
)

func TestCLIProcess(t *testing.T) {
	if os.Getenv("STANDARDS_CLI_TEST") != "1" {
		return
	}
	for i, arg := range os.Args {
		if arg == "--" {
			os.Exit(run(os.Args[i+1:]))
		}
	}
	os.Exit(2)
}

func invoke(t *testing.T, root string, args ...string) (string, bool) {
	t.Helper()
	cmd := exec.Command(os.Args[0], append([]string{"-test.run=^TestCLIProcess$", "--", "-root", root}, args...)...)
	cmd.Env = append(os.Environ(), "STANDARDS_CLI_TEST=1")
	out, err := cmd.CombinedOutput()
	return string(out), err == nil
}

func TestCLIFilename(t *testing.T) {
	for _, tc := range []struct {
		name string
		file string
		pass bool
	}{
		{"source", "foo_test.go", true},
		{"scenario", "foo_edge_test.go", true},
		{"wrong source", "bar_test.go", false},
		{"not a prefix", "foobar_test.go", false},
		{"empty scenario", "foo__test.go", false},
	} {
		t.Run(tc.name, func(t *testing.T) {
			root := t.TempDir()
			writeFixture(t, root, "foo.go", "package sample\n")
			writeFixture(t, root, tc.file, "package sample\n")
			out, pass := invoke(t, root)
			if pass != tc.pass || (!pass && !strings.Contains(out, tc.file+":1:1: test-filename")) {
				t.Fatalf("pass=%v, output=%s", pass, out)
			}
		})
	}
}

func TestCLIWrapping(t *testing.T) {
	for _, tc := range []struct {
		name string
		body string
		rule string
	}{
		{"raw library", `_, err := os.Open("missing"); return err`, "library-error-wrap"},
		{"aliased import", `_, err := files.Open("missing"); return err`, "library-error-wrap"},
		{"preserve std chain", `_, err := os.Open("missing"); return fmt.Errorf("open receipt: %w", err)`, ""},
		{"preserve ungerr cause", `_, err := os.Open("missing"); return ungerr.Wrap(err, "open receipt")`, ""},
		{"format ungerr cause", `_, err := os.Open("missing"); return ungerr.Wrapf(err, "open receipt %s", "id")`, ""},
		{"reassigned ungerr wrapper", `_, err := os.Open("missing"); if err != nil { err = ungerr.Wrap(err, "open receipt"); return err }; return nil`, ""},
		{"reassigned formatted ungerr wrapper", `_, err := os.Open("missing"); err = ungerr.Wrapf(err, "open receipt %s", "id"); return err`, ""},
		{"reassigned std wrapper", `_, err := os.Open("missing"); err = fmt.Errorf("open receipt: %w", err); return err`, ""},
		{"reassigned wrapper bad context", `_, err := os.Open("missing"); err = ungerr.Wrap(err, "operation failed"); return err`, "error-context"},
		{"reassigned formatted wrapper bad context", `_, err := os.Open("missing"); err = ungerr.Wrapf(err, "operation failed: %s", "id"); return err`, "error-context"},
		{"reassigned std wrapper bad context", `_, err := os.Open("missing"); err = fmt.Errorf("operation failed: %w", err); return err`, "error-context"},
		{"reassigned std wrapper dropped chain", `_, err := os.Open("missing"); err = fmt.Errorf("open receipt: %v", err); return err`, "error-chain"},
		{"raw return before wrapper", `_, err := os.Open("missing"); if true { return err }; err = ungerr.Wrap(err, "open receipt"); return nil`, "library-error-wrap"},
		{"conditional wrapper", `_, err := os.Open("missing"); if true { err = ungerr.Wrap(err, "open receipt") }; return err`, "library-error-wrap"},
		{"wrapper in other branch", `_, err := os.Open("missing"); if true { err = ungerr.Wrap(err, "open receipt") } else { return err }; return nil`, "library-error-wrap"},
		{"raw reassignment after wrapper", `_, err := os.Open("missing"); err = ungerr.Wrap(err, "open receipt"); _, err = os.Open("another"); return err`, "library-error-wrap"},
		{"conditional raw reassignment", `_, err := os.Open("missing"); err = ungerr.Wrap(err, "open receipt"); if true { _, err = os.Open("another") }; return err`, "library-error-wrap"},
		{"noncall reassignment after wrapper", `_, err := os.Open("missing"); err = ungerr.Wrap(err, "open receipt"); err = otherErr; return err`, "library-error-wrap"},
		{"nested return after wrapper", `_, err := os.Open("missing"); err = ungerr.Wrap(err, "open receipt"); if true { return err }; return nil`, ""},
		{"closure cannot wrap outer error", `_, err := os.Open("missing"); _ = func() { err = ungerr.Wrap(err, "open receipt") }; return err`, "library-error-wrap"},
		{"closure cannot replace outer wrapper", `_, err := os.Open("missing"); err = ungerr.Wrap(err, "open receipt"); _ = func() { _, err = os.Open("another") }; return err`, ""},
		{"closure cannot mark outer return", `var splitErr error; _ = func() { splitErr = ungerr.Unknownf("unsupported calculation method: %s", "method") }; return splitErr`, ""},
		{"closure captured raw error", `_, err := os.Open("missing"); _ = func() error { return err }; return nil`, "library-error-wrap"},
		{"closure captured reassigned wrapper", `_, err := os.Open("missing"); _ = func() error { err = ungerr.Wrap(err, "open receipt"); return err }; return nil`, ""},
		{"closure own raw error", `_ = func() error { _, err := os.Open("missing"); return err }; return nil`, "library-error-wrap"},
		{"closure own reassigned wrapper", `_ = func() error { _, err := os.Open("missing"); err = ungerr.Wrap(err, "open receipt"); return err }; return nil`, ""},
		{"loop cannot retain outer wrapper", `_, err := os.Open("missing"); err = ungerr.Wrap(err, "open receipt"); for { if true { return err }; _, err = os.Open("another") }`, "library-error-wrap"},
		{"loop direct wrapper", `for { _, err := os.Open("missing"); err = ungerr.Wrap(err, "open receipt"); return err }`, ""},
		{"goto may skip wrapper", `_, err := os.Open("missing"); goto done; err = ungerr.Wrap(err, "open receipt"); done: return err`, "library-error-wrap"},
		{"assigned ungerr wrapper", `_, err := os.Open("missing"); wrappedErr := ungerr.Wrap(err, "open receipt"); return wrappedErr`, ""},
		{"assigned formatted ungerr wrapper", `_, err := os.Open("missing"); wrappedErr := ungerr.Wrapf(err, "open receipt %s", "id"); return wrappedErr`, ""},
		{"assigned std wrapper", `_, err := os.Open("missing"); wrappedErr := fmt.Errorf("open receipt: %w", err); return wrappedErr`, ""},
		{"assigned wrapper still checks context", `wrappedErr := ungerr.Wrap(err, "operation failed"); return wrappedErr`, "error-context"},
		{"generic context", `return ungerr.Wrap(err, "operation failed")`, "error-context"},
		{"empty context", `return ungerr.Wrap(err, "")`, "error-context"},
		{"no operation", `return ungerr.Wrap(err, "database error")`, "error-context"},
		{"generic data", `return ungerr.Wrap(err, "error retrieving data")`, "error-context"},
		{"constant context", `return ungerr.Wrap(err, appconstant.ErrDataSelect)`, "error-context"},
		{"dynamic context", `return ungerr.Wrap(err, message)`, "error-context"},
		{"dropped std chain", `return fmt.Errorf("open receipt: %v", err)`, "error-chain"},
		{"dropped ungerr cause", `return ungerr.Unknownf("open receipt: %v", err)`, "error-chain"},
		{"typed domain error", `return ungerr.NotFoundError("receipt")`, ""},
		{"new error", `return fmt.Errorf("receipt is missing")`, ""},
		{"internal forwarding", `err := service.Run(); return err`, ""},
		{"shadowed error", `_, err := os.Open("missing"); if true { err := service.Run(); return err }; return ungerr.Wrap(err, "open receipt")`, ""},
	} {
		t.Run(tc.name, func(t *testing.T) {
			root := t.TempDir()
			writeFixture(t, root, "foo.go", "package sample\nimport (\"os\"; files \"os\"; \"fmt\"; \"github.com/itsLeonB/ungerr\"; \"github.com/itsLeonB/cashback/internal/domain/service\")\nfunc sample() error { "+tc.body+" }\n")
			out, pass := invoke(t, root)
			if pass != (tc.rule == "") || (tc.rule != "" && !strings.Contains(out, "foo.go:3:")) || (tc.rule != "" && !strings.Contains(out, ": "+tc.rule+":")) {
				t.Fatalf("pass=%v, want rule %q, output=%s", pass, tc.rule, out)
			}
		})
	}
}

func TestCLIBaselineAndOrder(t *testing.T) {
	root := t.TempDir()
	writeFixture(t, root, "z_test.go", "package sample\n")
	writeFixture(t, root, "a_test.go", "package sample\n")
	first, pass := invoke(t, root, "-json")
	if !pass {
		t.Fatal(first)
	}
	second, _ := invoke(t, root, "-json")
	if first != second || strings.Index(first, "a_test.go") > strings.Index(first, "z_test.go") {
		t.Fatalf("nondeterministic findings: %s / %s", first, second)
	}
	baseline := filepath.Join(root, "baseline.json")
	writeFixture(t, root, "baseline.json", first)
	if out, pass := invoke(t, root, "-baseline", baseline); !pass {
		t.Fatal(out)
	}
	writeFixture(t, root, "a.go", "package sample\n")
	if out, pass := invoke(t, root, "-baseline", baseline); pass || !strings.Contains(out, "a_test.go:1:1: stale-baseline") {
		t.Fatalf("stale baseline accepted: %s", out)
	}
	var entries []finding
	if err := json.Unmarshal([]byte(first), &entries); err != nil {
		t.Fatal(err)
	}
	entries[1].Source = "not the exact diagnostic"
	data, err := json.Marshal(entries[1:])
	if err != nil {
		t.Fatal(err)
	}
	writeFixture(t, root, "baseline.json", string(data))
	if out, pass := invoke(t, root, "-baseline", baseline); pass || !strings.Contains(out, "test-filename:") || !strings.Contains(out, "stale-baseline:") {
		t.Fatalf("inexact baseline accepted: %s", out)
	}
}

func TestCLIParseFailure(t *testing.T) {
	root := t.TempDir()
	writeFixture(t, root, "broken.go", "package")
	if out, pass := invoke(t, root); pass || !strings.Contains(out, "broken.go") {
		t.Fatalf("bad syntax accepted: %s", out)
	}
}

func writeFixture(t *testing.T, root, name, source string) {
	t.Helper()
	path := filepath.Join(root, name)
	if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(path, []byte(source), 0o600); err != nil {
		t.Fatal(err)
	}
}
