# macOS 桌面消息采集端

只读取已经显示在屏幕通知区域内的文字；不会操作微信或飞书，不读其数据库/内存，也不使用任何聊天协议。

## 配置与启动

1. 将 `config.example.json` 复制到 `.local/desktop-monitor/monitor.json`，填写 Telegram chat ID（`current` 表示环境变量中的 Tower 当前通道，`tower-board` 表示本机 Tower 看板 chat）、可选的 `telegram_thread`、需要排除的会话/关键词以及右上角通知区域的**物理像素**坐标。微信与飞书的通知默认都会转发；只有 `block` 中明确列出的会话或关键词会被排除。
2. 在 macOS「隐私与安全性」中只授予固定的 `TowerDesktopMonitor.app` Screen Recording；不要授予 Full Disk Access 或系统录音。
3. 将原生桥接编译进这个固定 app bundle（路径或签名变化会需要重新授权）：

```zsh
swiftc -parse-as-library tower_plugins/desktop_monitor/macos_probe.swift -o \\
  .local/desktop-monitor/TowerDesktopMonitor.app/Contents/MacOS/tower-monitor-bridge
codesign --force --sign - .local/desktop-monitor/TowerDesktopMonitor.app
```

4. 先验配置和权限；在安全测试群验证完之前，保持 `ocr_enabled: false`：

```zsh
python3 -m tower_plugins.desktop_monitor.cli --config .local/desktop-monitor/monitor.json validate-config
python3 -m tower_plugins.desktop_monitor.cli --config .local/desktop-monitor/monitor.json \\
  --helper .local/desktop-monitor/TowerDesktopMonitor.app/Contents/MacOS/tower-monitor-bridge probe
```

通过测试后把 `ocr_enabled` 改为 `true`，才启动：

```zsh
python3 -m tower_plugins.desktop_monitor.cli --config .local/desktop-monitor/monitor.json \\
  --helper .local/desktop-monitor/TowerDesktopMonitor.app/Contents/MacOS/tower-monitor-bridge \\
  --status-file .local/desktop-monitor/status.json run
```

OCR 只识别配置区域内明确出现 `WeChat`/`微信` 或 `Feishu`/`飞书` 标识的横幅；识别不到应用标识时会丢弃，避免把其他应用内容误转发。长文本、图片、语音、锁屏、睡眠和微信/飞书关闭通知均不保证可见。

运行时每两秒识别一次每个 `notifications-N` 区域（`N` 是 `probe` 返回的 display index）；同一轮每个显示器只截一次小区域，不会轮询整屏或分别为微信、飞书重复截屏。

## 数据与回滚

默认仅在内存中短暂保留正文；运行状态只含计数、时间和哈希。不会保存截图或消息正文。停止进程并在系统设置撤销 Screen Recording 即可回滚。
