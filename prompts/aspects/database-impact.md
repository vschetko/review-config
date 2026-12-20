## Database impact (`database-impact`)

Is the change safe for the data and the database in production? Look at migrations (locking, long rewrites, dropping or renaming columns still in use, irreversible steps, data backfills), missing indexes for new queries, constraints the code relies on but the schema doesn't enforce, and transactions around multi-step writes.
