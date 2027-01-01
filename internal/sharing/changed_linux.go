package sharing

import "syscall"

// changedAt is when Linux last touched the file or its details. No program can set it back.
func changedAt(system *syscall.Stat_t) int64 { return system.Ctim.Nano() }
