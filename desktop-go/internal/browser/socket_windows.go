package browser

import "errors"

// Folder、Listen 在 Windows 上还没做。
func Folder() (string, error) { return "", errors.New("还没做 Windows") }

func Listen(string, string, func(Request) Reply) (func(), error) {
	return nil, errors.New("还没做 Windows")
}
