# Registry

A model publication has an immutable exchange manifest and a mutable catalog state. Offline validation creates either validated or rejected records. A reviewer may advance a validated version to approved. Live deployment state comes from the route transaction. An operator may archive a version after all serving and rollback references are removed.

The champion serves the default traffic. The challenger identifies a second approved model in shadow or canary. Rollback uses an expected route generation to guard stale requests. Readiness verifies the serving artifact digest. The portable scorer accepts only bounded numerical JSON with the known feature schema.
