// Draws the app icon (a clapperboard drawn from plain shapes on a warm rounded square) and writes AppIcon.icns via iconutil.
import AppKit
let dir = URL(fileURLWithPath: CommandLine.arguments[1])
let set = dir.appendingPathComponent("AppIcon.iconset")
try? FileManager.default.createDirectory(at: set, withIntermediateDirectories: true)
func draw(_ px: Int) -> Data {
    let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: px, pixelsHigh: px, bitsPerSample: 8, samplesPerPixel: 4,
                               hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)
    let s = CGFloat(px), inset = s * 0.09
    let r = NSRect(x: inset, y: inset, width: s - 2 * inset, height: s - 2 * inset)
    let bg = NSBezierPath(roundedRect: r, xRadius: s * 0.2, yRadius: s * 0.2)
    NSGradient(starting: NSColor(red: 0.89, green: 0.42, blue: 0.29, alpha: 1), ending: NSColor(red: 0.74, green: 0.27, blue: 0.22, alpha: 1))!.draw(in: bg, angle: -90)
    // a simple clapperboard drawn from shapes: a dark board with a striped clapper above it
    NSColor(white: 0.13, alpha: 1).setFill()
    NSBezierPath(roundedRect: NSRect(x: s * 0.24, y: s * 0.24, width: s * 0.52, height: s * 0.34), xRadius: s * 0.04, yRadius: s * 0.04).fill()
    NSColor(white: 1, alpha: 0.85).setFill()
    for i in 0..<3 { NSBezierPath(rect: NSRect(x: s * 0.3, y: s * (0.30 + 0.08 * CGFloat(i)), width: s * 0.4, height: s * 0.025)).fill() }
    let ctx = NSGraphicsContext.current!.cgContext
    ctx.saveGState()
    ctx.translateBy(x: s * 0.24, y: s * 0.6)
    ctx.rotate(by: 0.22)
    let bar = NSRect(x: 0, y: 0, width: s * 0.52, height: s * 0.11)
    NSColor(white: 0.13, alpha: 1).setFill()
    NSBezierPath(roundedRect: bar, xRadius: s * 0.02, yRadius: s * 0.02).fill()
    NSColor.white.setFill()
    for i in 0..<4 {
        let x = s * (0.04 + 0.125 * CGFloat(i))
        let p = NSBezierPath()
        p.move(to: NSPoint(x: x, y: 0)); p.line(to: NSPoint(x: x + s * 0.06, y: 0))
        p.line(to: NSPoint(x: x + s * 0.11, y: s * 0.11)); p.line(to: NSPoint(x: x + s * 0.05, y: s * 0.11)); p.close(); p.fill()
    }
    ctx.restoreGState()
    NSGraphicsContext.restoreGraphicsState()
    return rep.representation(using: .png, properties: [:])!
}
for (name, px) in [("16x16", 16), ("16x16@2x", 32), ("32x32", 32), ("32x32@2x", 64), ("128x128", 128), ("128x128@2x", 256),
                   ("256x256", 256), ("256x256@2x", 512), ("512x512", 512), ("512x512@2x", 1024)] {
    try! draw(px).write(to: set.appendingPathComponent("icon_\(name).png"))
}
