// standards checks source-derived test filenames, wrapping of returned library
// errors, operation-specific error context, and preservation of error causes.
package main

import (
	"bytes"
	"encoding/json"
	"flag"
	"fmt"
	"go/ast"
	"go/format"
	"go/parser"
	"go/token"
	"io/fs"
	"os"
	"path/filepath"
	"sort"
	"strconv"
	"strings"
)

type finding struct {
	File   string `json:"file"`
	Line   int    `json:"line"`
	Column int    `json:"column"`
	Rule   string `json:"rule"`
	Source string `json:"source"`
}

func main() { os.Exit(run(os.Args[1:])) }

func run(args []string) int {
	flags := flag.NewFlagSet("standards", flag.ContinueOnError)
	root := flags.String("root", ".", "source tree")
	baseline := flags.String("baseline", "", "exact JSON findings to allow (stale entries fail)")
	asJSON := flags.Bool("json", false, "print all findings as JSON; do not apply baseline")
	if err := flags.Parse(args); err != nil || flags.NArg() != 0 {
		return 2
	}
	findings, err := check(*root)
	if err != nil {
		fmt.Fprintln(os.Stderr, err)
		return 2
	}
	if *asJSON {
		encoder := json.NewEncoder(os.Stdout)
		encoder.SetIndent("", "  ")
		if err := encoder.Encode(findings); err != nil {
			fmt.Fprintln(os.Stderr, err)
			return 2
		}
		return 0
	}
	allowed := map[finding]bool{}
	if *baseline != "" {
		data, err := os.ReadFile(*baseline)
		if err != nil {
			fmt.Fprintln(os.Stderr, err)
			return 2
		}
		var entries []finding
		if err := json.Unmarshal(data, &entries); err != nil {
			fmt.Fprintln(os.Stderr, err)
			return 2
		}
		for _, entry := range entries {
			if allowed[entry] {
				fmt.Fprintln(os.Stderr, "duplicate baseline entry:", entry)
				return 2
			}
			allowed[entry] = true
		}
	}
	failed := false
	for _, item := range findings {
		if allowed[item] {
			delete(allowed, item)
			continue
		}
		fmt.Printf("%s:%d:%d: %s: %s\n", item.File, item.Line, item.Column, item.Rule, item.Source)
		failed = true
	}
	stale := make([]finding, 0, len(allowed))
	for item := range allowed {
		stale = append(stale, item)
	}
	sortFindings(stale)
	for _, item := range stale {
		fmt.Printf("%s:%d:%d: stale-baseline: %s\n", item.File, item.Line, item.Column, item.Rule)
		failed = true
	}
	if failed {
		return 1
	}
	fmt.Printf("standards: passed (%d exact baseline findings)\n", len(findings))
	return 0
}

func sortFindings(items []finding) {
	sort.Slice(items, func(i, j int) bool {
		a, b := items[i], items[j]
		if a.File != b.File {
			return a.File < b.File
		}
		if a.Line != b.Line {
			return a.Line < b.Line
		}
		if a.Column != b.Column {
			return a.Column < b.Column
		}
		return a.Rule < b.Rule
	})
}

func check(root string) ([]finding, error) {
	files := map[string]*ast.File{}
	fset := token.NewFileSet()
	// Walk source inputs, not build outputs. These are Go's own ignored directory names.
	err := filepath.WalkDir(root, func(path string, entry fs.DirEntry, walkErr error) error {
		if walkErr != nil {
			return walkErr
		}
		if entry.IsDir() {
			name := entry.Name()
			if path != root && (strings.HasPrefix(name, ".") || strings.HasPrefix(name, "_") || name == "vendor" || name == "testdata") {
				return filepath.SkipDir
			}
			return nil
		}
		if !strings.HasSuffix(path, ".go") {
			return nil
		}
		file, err := parser.ParseFile(fset, path, nil, parser.ParseComments)
		if err != nil {
			return fmt.Errorf("parse source %s: %w", path, err)
		}
		rel, err := filepath.Rel(root, path)
		if err != nil {
			return fmt.Errorf("resolve source path %s: %w", path, err)
		}
		files[filepath.ToSlash(rel)] = file
		return nil
	})
	if err != nil {
		return nil, fmt.Errorf("walk Go sources: %w", err)
	}
	findings := []finding{}
	for path, file := range files {
		add := func(node ast.Node, rule string) {
			position := fset.Position(node.Pos())
			var source bytes.Buffer
			if err := format.Node(&source, fset, node); err != nil {
				panic(err) // Parsed AST nodes must be printable.
			}
			findings = append(findings, finding{path, position.Line, position.Column, rule, source.String()})
		}
		if strings.HasSuffix(path, "_test.go") {
			stem := strings.TrimSuffix(filepath.Base(path), "_test.go")
			matched := false
			for source := range files {
				if filepath.Dir(source) != filepath.Dir(path) || strings.HasSuffix(source, "_test.go") {
					continue
				}
				base := strings.TrimSuffix(filepath.Base(source), ".go")
				matched = matched || stem == base || (strings.HasPrefix(stem, base+"_") && len(stem) > len(base)+1)
			}
			if !matched {
				findings = append(findings, finding{path, 1, 1, "test-filename", "no same-directory source foo.go for foo_test.go or foo_<scenario>_test.go"})
			}
			continue
		}
		imports := map[string]string{}
		for _, spec := range file.Imports {
			name, _ := strconv.Unquote(spec.Path.Value)
			alias := filepath.Base(name)
			if spec.Name != nil {
				alias = spec.Name.Name
			}
			imports[alias] = name
		}
		ast.Inspect(file, func(node ast.Node) bool {
			switch node := node.(type) {
			case *ast.CallExpr:
				pkg, function := importedCall(node, imports)
				switch {
				case pkg == "github.com/itsLeonB/ungerr" && (function == "Wrap" || function == "Wrapf"):
					if len(node.Args) < 2 || !operationContext(node.Args[1]) {
						add(node, "error-context")
					}
				case pkg == "github.com/itsLeonB/ungerr" && (function == "Unknown" || function == "Unknownf"):
					if mentionsError(node.Args) {
						add(node, "error-chain")
					}
				case pkg == "fmt" && function == "Errorf" && len(node.Args) > 1 && mentionsError(node.Args[1:]):
					if len(node.Args) == 0 || !strings.Contains(literal(node.Args[0]), "%w") {
						add(node, "error-chain")
					} else if !operationContext(node.Args[0]) {
						add(node, "error-context")
					}
				}
			case *ast.FuncDecl:
				checkReturns(node.Body, imports, add, nil)
			}
			return true
		})
	}
	sortFindings(findings)
	return findings, nil
}

func importedCall(call *ast.CallExpr, imports map[string]string) (string, string) {
	if selector, ok := call.Fun.(*ast.SelectorExpr); ok {
		if ident, ok := selector.X.(*ast.Ident); ok {
			return imports[ident.Name], selector.Sel.Name
		}
	}
	return "", ""
}

func literal(expr ast.Expr) string {
	if value, ok := expr.(*ast.BasicLit); ok && value.Kind == token.STRING {
		text, _ := strconv.Unquote(value.Value)
		return text
	}
	return ""
}

func operationContext(expr ast.Expr) bool {
	text := strings.TrimSpace(strings.ToLower(literal(expr)))
	for _, prefix := range []string{"error ", "failed to ", "failure ", "could not "} {
		text = strings.TrimPrefix(text, prefix)
	}
	text = strings.TrimSpace(strings.Split(text, ":")[0])
	words := strings.Fields(text)
	if len(words) < 2 {
		return false
	}
	verbs := " allocate allocating check checking close closing connect connecting consume consuming create creating decode decoding delete deleting detect detecting encode encoding execute executing finalize finalizing generate generating get getting initialize initializing insert inserting list listing load loading marshal marshaling open opening parse parsing publish publishing query querying read reading register registering repoint repointing resolve resolving retrieve retrieving run running schedule scheduling select selecting send sending set setting shut shutdown start starting store storing unmarshal unmarshaling update updating upload uploading upsert upserting validate validating verify verifying walk wrapping write writing "
	if !strings.Contains(verbs, " "+words[0]+" ") {
		return false
	}
	switch text {
	case "retrieving data", "updating data", "inserting new data", "deleting data", "operation failed", "something went wrong":
		return false
	}
	return true
}

func mentionsError(args []ast.Expr) bool {
	found := false
	for _, arg := range args {
		ast.Inspect(arg, func(node ast.Node) bool {
			if ident, ok := node.(*ast.Ident); ok && (ident.Name == "err" || strings.HasSuffix(ident.Name, "Err") || strings.HasSuffix(ident.Name, "Error")) {
				found = true
			}
			return true
		})
	}
	return found
}

func checkReturns(body *ast.BlockStmt, imports map[string]string, add func(ast.Node, string), inherited map[*ast.Object]bool) {
	if body == nil {
		return
	}
	// shortcut: prove only direct block reassignments; review other control flow and alias/type flow.
	origins := map[*ast.Object]bool{}
	for object := range inherited {
		origins[object] = true
	}
	wrapped := map[*ast.AssignStmt]bool{}
	blocks := map[*ast.AssignStmt]*ast.BlockStmt{}
	var loops []ast.Node
	hasGoto := false
	ast.Inspect(body, func(node ast.Node) bool {
		switch node := node.(type) {
		case *ast.FuncLit:
			return false
		case *ast.BlockStmt:
			for _, stmt := range node.List {
				if assign, ok := stmt.(*ast.AssignStmt); ok {
					blocks[assign] = node
				}
			}
		case *ast.ForStmt, *ast.RangeStmt:
			loops = append(loops, node)
		case *ast.BranchStmt:
			hasGoto = hasGoto || node.Tok == token.GOTO
		case *ast.AssignStmt:
			if len(node.Rhs) == 1 {
				if call, ok := node.Rhs[0].(*ast.CallExpr); ok {
					pkg, function := importedCall(call, imports)
					wrapped[node] = pkg == "github.com/itsLeonB/ungerr" && (function == "Wrap" || function == "Wrapf") ||
						pkg == "fmt" && function == "Errorf" && len(call.Args) > 0 && strings.Contains(literal(call.Args[0]), "%w")
					if pkg != "" && !strings.HasPrefix(pkg, "github.com/itsLeonB/cashback/") && !wrapped[node] {
						for _, lhs := range node.Lhs {
							if ident, ok := lhs.(*ast.Ident); ok && ident.Obj != nil && mentionsError([]ast.Expr{ident}) {
								origins[ident.Obj] = true
							}
						}
					}
				}
			}
		}
		return true
	})
	wrappers := map[*ast.Object]*ast.BlockStmt{}
	ast.Inspect(body, func(node ast.Node) bool {
		switch node := node.(type) {
		case *ast.FuncLit:
			checkReturns(node.Body, imports, add, origins)
			return false
		case *ast.AssignStmt:
			for _, lhs := range node.Lhs {
				if ident, ok := lhs.(*ast.Ident); ok && ident.Obj != nil {
					delete(wrappers, ident.Obj)
					if wrapped[node] && !hasGoto {
						wrappers[ident.Obj] = blocks[node]
					}
				}
			}
		case *ast.ReturnStmt:
			for _, expr := range node.Results {
				if ident, ok := expr.(*ast.Ident); ok && origins[ident.Obj] {
					block := wrappers[ident.Obj]
					protected := block != nil && block.Pos() < node.Pos() && node.End() < block.End()
					for _, loop := range loops {
						if loop.Pos() < node.Pos() && node.End() < loop.End() && (block == nil || block.Pos() < loop.Pos()) {
							protected = false
						}
					}
					if !protected {
						add(node, "library-error-wrap")
						break
					}
				}
			}
		}
		return true
	})
}
