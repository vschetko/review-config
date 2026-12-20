# Ruby and Rails notes

- **Correctness:** `find_by` and `first` return nil; `update`/`save` return false instead of raising; `update_all`, `delete_all` and `insert_all` skip validations and callbacks; `Time.now` vs `Time.current`; integer division; frozen string literals; `||=` with false values.
- **Tests:** RSpec examples with no expectation; `let` that is never used; factories that hide the case under test; system specs that pass without waiting.
- **Performance:** N+1 queries (associations in loops without `includes`); `.all.each` instead of `find_each`; `count` vs `size` on loaded relations; queries in views and serializers.
- **Security:** string interpolation in `where`, `order`, `find_by_sql`, `pluck`; `html_safe`, `raw` and `<%==`; `permit!` and unpermitted mass assignment; `skip_before_action` on authentication or CSRF; `send`/`constantize` on user input; `redirect_to params[...]`; secrets in `config/` outside credentials.
- **Database impact:** `remove_column` while code still reads it (use `ignored_columns` first); `change_column` and `rename_column` on large tables; `add_index` without considering lock time; `null: false` without a default on existing rows; data changes inside schema migrations.
- **Style:** follow the project's RuboCop config; prefer the project's existing service and concern patterns.
