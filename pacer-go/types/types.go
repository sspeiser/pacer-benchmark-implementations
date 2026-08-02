package types

// Context key for storing path-derived IDs in request context.
type ctxKey int

const (
	_ ctxKey = iota
	// PathIDKey is used to store a run ID from dispatcher routes.
	PathIDKey
)
