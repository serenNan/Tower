//! 文本编码：文件按 BOM / UTF-8 / GB18030 依次识别；Windows 命令输出按系统代码页解码。
use encoding_rs::{Encoding, GB18030, UTF_16BE, UTF_16LE};

/// 文件字节 -> 文字；像二进制（含 NUL 且不是 UTF-16）返回 None。CRLF 原样保留。
pub fn decode_file(b: &[u8]) -> Option<String> {
    if let Some((enc, bom)) = Encoding::for_bom(b) {
        let (s, bad) = enc.decode_without_bom_handling(&b[bom..]);
        return if bad { None } else { Some(s.into_owned()) };
    }
    if b.iter().take(8192).any(|c| *c == 0) {
        return None;
    }
    if let Ok(s) = std::str::from_utf8(b) {
        return Some(s.to_string());
    }
    let (s, _, bad) = GB18030.decode(b);
    if bad { None } else { Some(s.into_owned()) }
}

/// 命令输出 -> 文字：先试 UTF-8，不行按控制台代码页（Windows）或 GB18030 兜底，坏字节替换掉。
pub fn decode_output(b: &[u8]) -> String {
    if let Ok(s) = std::str::from_utf8(b) {
        return s.to_string();
    }
    let enc = console_encoding();
    let (s, _, _) = enc.decode(b);
    s.into_owned()
}

#[cfg(windows)]
fn console_encoding() -> &'static Encoding {
    // SAFETY: 无参数的系统查询。
    let cp = unsafe { windows_sys::Win32::Globalization::GetOEMCP() };
    match cp {
        936 => GB18030,
        950 => encoding_rs::BIG5,
        932 => encoding_rs::SHIFT_JIS,
        949 => encoding_rs::EUC_KR,
        65001 => encoding_rs::UTF_8,
        _ => encoding_rs::WINDOWS_1252,
    }
}

#[cfg(not(windows))]
fn console_encoding() -> &'static Encoding {
    GB18030
}

pub fn is_utf16(enc: &Encoding) -> bool {
    enc == UTF_16LE || enc == UTF_16BE
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn detects_common_encodings() {
        assert_eq!(decode_file("你好\r\n".as_bytes()).unwrap(), "你好\r\n");
        let (gb, _, _) = GB18030.encode("中文内容，测试一下");
        assert_eq!(decode_file(&gb).unwrap(), "中文内容，测试一下");
        let mut u16 = vec![0xFF, 0xFE];
        for c in "表格".encode_utf16() {
            u16.extend_from_slice(&c.to_le_bytes());
        }
        assert_eq!(decode_file(&u16).unwrap(), "表格");
        assert!(decode_file(&[0x50, 0x4B, 0x03, 0x04, 0, 0, 1]).is_none());
    }

    #[test]
    fn output_never_fails() {
        let (gb, _, _) = GB18030.encode("文件不存在");
        assert_eq!(decode_output(&gb), "文件不存在");
        assert!(!decode_output(&[0xff, 0xfe, 0xfd]).is_empty());
        assert!(is_utf16(UTF_16LE) && !is_utf16(encoding_rs::UTF_8));
    }
}
