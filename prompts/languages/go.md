# Go notes

- **Correctness:** ignored or shadowed `err`; `defer` in loops and `defer` before the error check; loop variables captured by goroutines in code built for Go < 1.22; nil maps written to; slices aliasing after `append`; `time.Time` compared with `==`; integer overflow on conversion.
- **Tests:** table tests whose cases never reach the changed branch; `t.Parallel()` with shared state; missing `-race`-relevant coverage for concurrent code; tests that sleep instead of synchronising.
- **Performance:** allocations in hot loops, `fmt.Sprintf` for simple concatenation on hot paths, unbounded goroutines or channels, missing `context` cancellation, holding a mutex across I/O.
- **Security:** `database/sql` queries built with `fmt.Sprintf`; `exec.Command` with user input; `filepath.Join` with untrusted paths (traversal); `InsecureSkipVerify`; `math/rand` for secrets; unbounded `io.ReadAll` on request bodies.
- **API compatibility:** exported identifiers removed, renamed or given new parameters; changed struct field tags or JSON names; changed error values that callers compare with `errors.Is`.
- **Style:** follow `gofmt` and the project's linters; errors wrapped with `%w` and context; package names and receivers consistent with the code around them.
