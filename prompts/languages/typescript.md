# TypeScript and JavaScript notes

- **Correctness:** unhandled promise rejections and missing `await`; `==` vs `===`; `any` and non-null assertions (`!`) hiding real nulls; stale closures in React hooks; missing or wrong hook dependency lists; mutating state in place; `Array.prototype.sort` without a comparator on numbers.
- **Tests:** tests that pass without awaiting the behaviour; snapshots that lock in a bug; mocks that replace the unit under test; missing coverage for error and loading states.
- **Performance:** re-renders from unstable props or inline objects, effects that refetch on every render, large lists without virtualisation, bundle growth from whole-library imports.
- **Security:** `dangerouslySetInnerHTML` and `innerHTML` with untrusted data; `eval`/`new Function`; user input in URLs, redirects or `href` (`javascript:`); secrets in client bundles; postMessage without an origin check.
- **API compatibility:** changed request or response shapes, removed exports, changed message types shared with a server (including generated protocol files).
- **Style:** follow the project's ESLint and Prettier config; component and hook naming; types that model the domain rather than `any`.
