package browser

import (
	"net"
	"os"

	"golang.org/x/sys/unix"
)

// mine 核对连过来的是不是同一个用户。
func mine(client *net.UnixConn) bool {
	raw, err := client.SyscallConn()
	if err != nil {
		return false
	}
	ok := false
	_ = raw.Control(func(fd uintptr) {
		cred, err := unix.GetsockoptXucred(int(fd), unix.SOL_LOCAL, unix.LOCAL_PEERCRED)
		ok = err == nil && int(cred.Uid) == os.Getuid()
	})
	return ok
}
