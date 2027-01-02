package webpatch

/*
#include <stdlib.h>
char *towerVaultNames(void);
char *towerVaultRead(const char *name);
int towerVaultWrite(const char *name, const char *text);
*/
import "C"

import (
	"encoding/json"
	"fmt"
	"os"
	"sync"
	"unsafe"
)

// Keychain 是系统钥匙串；自动测试时只在内存里，不碰用户的。
type Keychain struct {
	mu   sync.Mutex
	fake map[string]string
}

func (k *Keychain) testing() bool {
	if testing && k.fake == nil {
		k.fake = map[string]string{}
		_ = json.Unmarshal([]byte(os.Getenv("TOWER_LITE_TEST_LOGINS")), &k.fake)
	}
	return testing
}

func (k *Keychain) Names() (names []string) {
	k.mu.Lock()
	defer k.mu.Unlock()
	if k.testing() {
		for name := range k.fake {
			names = append(names, name)
		}
		return names
	}
	raw := C.towerVaultNames()
	defer C.free(unsafe.Pointer(raw))
	_ = json.Unmarshal([]byte(C.GoString(raw)), &names)
	return names
}

func (k *Keychain) Read(name string) []byte {
	k.mu.Lock()
	defer k.mu.Unlock()
	if k.testing() {
		return []byte(k.fake[name])
	}
	n, free := text(name)
	defer free()
	raw := C.towerVaultRead(n)
	defer C.free(unsafe.Pointer(raw))
	return []byte(C.GoString(raw))
}

func (k *Keychain) Write(name string, data []byte) error {
	k.mu.Lock()
	defer k.mu.Unlock()
	if k.testing() {
		k.fake[name] = string(data)
		return nil
	}
	n, free := text(name)
	defer free()
	d, free2 := text(string(data))
	defer free2()
	if code := C.towerVaultWrite(n, d); code != 0 {
		return fmt.Errorf("钥匙串错误 %d", int(code))
	}
	return nil
}
