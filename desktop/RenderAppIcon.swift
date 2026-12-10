import CoreGraphics
import Foundation
import ImageIO
import UniformTypeIdentifiers

// Build-time helper: writes the AppIcon.iconset PNGs into the given folder.
@main struct RenderAppIcon {
    static func main() throws {
        guard CommandLine.arguments.count == 2 else { fatalError("usage: RenderAppIcon <AppIcon.iconset>") }
        let folder = URL(fileURLWithPath: CommandLine.arguments[1], isDirectory: true)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        for base in [16, 32, 128, 256, 512] {
            for scale in [1, 2] {
                let px = base * scale
                let ctx = CGContext(data: nil, width: px, height: px, bitsPerComponent: 8, bytesPerRow: 0,
                                    space: CGColorSpace(name: CGColorSpace.sRGB)!,
                                    bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)!
                // macOS icon grid: the tile fills 824 of 1024 points, leaving room for the shadow.
                let inset = CGFloat(px) * 100 / 1024
                AppIcon.draw(in: ctx, rect: CGRect(x: 0, y: 0, width: px, height: px).insetBy(dx: inset, dy: inset), shadow: px >= 64)
                let name = scale == 1 ? "icon_\(base)x\(base).png" : "icon_\(base)x\(base)@2x.png"
                let dest = CGImageDestinationCreateWithURL(folder.appendingPathComponent(name) as CFURL, UTType.png.identifier as CFString, 1, nil)!
                CGImageDestinationAddImage(dest, ctx.makeImage()!, nil)
                guard CGImageDestinationFinalize(dest) else { fatalError("could not write \(name)") }
            }
        }
    }
}
