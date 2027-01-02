import ApplicationServices
import AppKit
import CoreGraphics
import Foundation
import ScreenCaptureKit
import Vision

@main
struct MacOSProbe {
  static func main() async {
    var result: [String: Any] = [
      "accessibility": AXIsProcessTrusted(),
      "screen_recording": CGPreflightScreenCaptureAccess()
    ]
    if CommandLine.arguments.contains("--inspect") {
      let candidates = NSWorkspace.shared.runningApplications.filter {
        let id = $0.bundleIdentifier ?? ""
        return id.contains("NotificationCenter") || id.contains("ControlCenter")
      }
      result["notification_processes"] = candidates.map { app in
        ["bundle": app.bundleIdentifier ?? "", "windows": windowCount(app)]
      }
      if let displays = try? await SCShareableContent.current.displays {
        result["displays"] = displays.enumerated().map { index, display in
          ["height": display.height, "index": index, "width": display.width]
        }
      }
    }
    if let index = CommandLine.arguments.firstIndex(of: "--ocr"), CommandLine.arguments.count == index + 5 {
      let values = CommandLine.arguments[(index + 1)...].compactMap { Double($0) }
      if values.count == 4, values[2] > 0, values[3] > 0 {
        do {
          let analysis = try await analyze(
            region: CGRect(x: values[0], y: values[1], width: values[2], height: values[3]),
            displayIndex: displayIndex()
          )
          result["lines"] = analysis.lines
          result["app_hints"] = analysis.hints
        } catch {
          let error = error as NSError
          result["ocr_error"] = "capture_\(error.domain)_\(error.code)"
        }
      } else {
        result["ocr_error"] = "invalid_region"
      }
    }
    let data = try! JSONSerialization.data(withJSONObject: result, options: [.sortedKeys])
    print(String(data: data, encoding: .utf8)!)
  }

  static func windowCount(_ app: NSRunningApplication) -> Int {
    var value: CFTypeRef?
    let element = AXUIElementCreateApplication(app.processIdentifier)
    guard AXUIElementCopyAttributeValue(element, kAXWindowsAttribute as CFString, &value) == .success,
          let windows = value as? [AnyObject] else { return 0 }
    return windows.count
  }

  static func displayIndex() -> Int {
    guard let index = CommandLine.arguments.firstIndex(of: "--display"),
          CommandLine.arguments.count > index + 1 else { return 0 }
    return Int(CommandLine.arguments[index + 1]) ?? 0
  }

  static func analyze(region: CGRect, displayIndex: Int) async throws -> (lines: [String], hints: [String]) {
    let image = try await capture(region: region, displayIndex: displayIndex)
    let request = VNRecognizeTextRequest()
    request.recognitionLevel = .fast
    request.recognitionLanguages = ["zh-Hans", "en-US"]
    try VNImageRequestHandler(cgImage: image, options: [:]).perform([request])
    let lines = (request.results ?? []).compactMap { $0.topCandidates(1).first?.string }
    return (lines, appHints(image: image))
  }

  static func appHints(image: CGImage) -> [String] {
    let bitmap = NSBitmapImageRep(cgImage: image)
    guard let bytes = bitmap.bitmapData, bitmap.samplesPerPixel >= 3 else { return [] }
    let width = min(bitmap.pixelsWide, 350)
    let height = min(bitmap.pixelsHigh, 200)
    var green = 0
    var blue = 0
    for y in stride(from: 0, to: height, by: 3) {
      for x in stride(from: 0, to: width, by: 3) {
        let offset = y * bitmap.bytesPerRow + x * bitmap.samplesPerPixel
        let red = Int(bytes[offset])
        let greenValue = Int(bytes[offset + 1])
        let blueValue = Int(bytes[offset + 2])
        if greenValue > red + 35 && greenValue > blueValue + 20 && greenValue > 100 { green += 1 }
        if blueValue > red + 45 && blueValue > greenValue + 20 && blueValue > 100 { blue += 1 }
      }
    }
    var hints: [String] = []
    if green > 80 { hints.append("wechat") }
    if blue > 80 { hints.append("feishu") }
    return hints
  }

  static func capture(region: CGRect, displayIndex: Int) async throws -> CGImage {
    let content = try await SCShareableContent.current
    guard content.displays.indices.contains(displayIndex) else { throw NSError(domain: "Tower", code: 1) }
    let display = content.displays[displayIndex]
    let filter = SCContentFilter(display: display, excludingWindows: [])
    let config = SCStreamConfiguration()
    config.width = Int(region.width)
    config.height = Int(region.height)
    config.sourceRect = region
    return try await SCScreenshotManager.captureImage(contentFilter: filter, configuration: config)
  }
}
