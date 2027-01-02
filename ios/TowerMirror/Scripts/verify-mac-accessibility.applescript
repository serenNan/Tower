-- 用法：先在 Tower Mac 聚焦输入框，再运行 osascript Scripts/verify-mac-accessibility.applescript。
-- 脚本会激活 Tower Mac，检查其中上次聚焦的控件。
-- 仅写入临时文字并恢复原值，不按回车、不触发发送；建议先用隔离测试页验收。
on run
    tell application "System Events"
        set tower to first application process whose bundle identifier is "com.serennan.towermirror.mac"
        set frontmost of tower to true
        delay 0.2
        set focusedElement to value of attribute "AXFocusedUIElement" of tower
        set focusedRole to value of attribute "AXRole" of focusedElement
        if focusedRole is not "AXTextArea" then error "FAIL AXRole=" & focusedRole number 1
        set writable to settable of attribute "AXValue" of focusedElement
        if not writable then error "FAIL AXValueWritable=false" number 1
        set originalValue to value of attribute "AXValue" of focusedElement
        set selectionReadable to exists attribute "AXSelectedTextRange" of focusedElement
        if selectionReadable then set selectionRange to value of attribute "AXSelectedTextRange" of focusedElement
        if not selectionReadable then error "FAIL AXSelectedTextRangeReadable=false" number 1
        if selectionRange is missing value then error "FAIL AXSelectedTextRangeReadable=false" number 1
        set probeValue to originalValue & "Tower AX 验收测试"
        try
            set value of attribute "AXValue" of focusedElement to probeValue
            set readBack to value of attribute "AXValue" of focusedElement
            set value of attribute "AXValue" of focusedElement to originalValue
            if readBack is not probeValue then error "FAIL AXValueRoundTrip=false" number 1
            if (value of attribute "AXValue" of focusedElement) is not originalValue then error "FAIL AXValueRestored=false" number 1
        on error reason number code
            set value of attribute "AXValue" of focusedElement to originalValue
            error reason number code
        end try
        return "PASS AXRole=AXTextArea" & linefeed & "PASS AXValueWritable=true" & linefeed & ¬
            "PASS AXValueRoundTrip=true" & linefeed & "PASS AXValueRestored=true" & linefeed & ¬
            "PASS AXSelectedTextRangeReadable=true"
    end tell
end run
