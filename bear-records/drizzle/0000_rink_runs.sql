CREATE TABLE rink_runs (
 run TEXT PRIMARY KEY,
 name TEXT NOT NULL,
 cleared INTEGER NOT NULL CHECK (cleared > 0),
 updated INTEGER NOT NULL UNIQUE
);
--> statement-breakpoint
CREATE INDEX rink_best ON rink_runs (cleared DESC, updated ASC);
