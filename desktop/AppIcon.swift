import CoreGraphics
import Foundation

// The Photo Quay app icon: a one-stroke Q whose tail runs out as a pier, with a
// sunset and two signal arcs inside. Drawn on a 100-unit grid, y pointing down.
// Used for the bundle .icns (rendered at build time) and the runtime Dock icon.
enum AppIcon {
    private static func rgb(_ hex: UInt32, _ alpha: CGFloat = 1) -> CGColor {
        CGColor(srgbRed: CGFloat((hex >> 16) & 0xff) / 255, green: CGFloat((hex >> 8) & 0xff) / 255,
                blue: CGFloat(hex & 0xff) / 255, alpha: alpha)
    }
    private static func gradient(_ stops: [(CGFloat, CGColor)]) -> CGGradient {
        CGGradient(colorsSpace: CGColorSpace(name: CGColorSpace.sRGB), colors: stops.map { $0.1 } as CFArray,
                   locations: stops.map { $0.0 })!
    }
    private static func rad(_ degrees: CGFloat) -> CGFloat { degrees * .pi / 180 }

    /// Draws the icon tile into `rect` (in the context's own, y-up coordinates).
    static func draw(in ctx: CGContext, rect: CGRect, shadow: Bool) {
        ctx.saveGState()
        ctx.translateBy(x: rect.minX, y: rect.maxY)
        ctx.scaleBy(x: rect.width / 100, y: -rect.height / 100)
        let tile = CGPath(roundedRect: CGRect(x: 0, y: 0, width: 100, height: 100), cornerWidth: 22.5, cornerHeight: 22.5, transform: nil)
        if shadow {
            ctx.saveGState()
            ctx.setShadow(offset: CGSize(width: 0, height: -rect.height * 0.012), blur: rect.height * 0.03, color: rgb(0, 0.35))
            ctx.addPath(tile); ctx.setFillColor(rgb(0x0e182c)); ctx.fillPath()
            ctx.restoreGState()
        }
        ctx.saveGState()
        ctx.addPath(tile); ctx.clip()
        ctx.drawLinearGradient(gradient([(0, rgb(0x2a4270)), (1, rgb(0x0e182c))]),
                               start: CGPoint(x: 0, y: 0), end: CGPoint(x: 0, y: 100), options: [])
        ctx.drawRadialGradient(gradient([(0, rgb(0xff8a4c, 0.28)), (1, rgb(0xff8a4c, 0))]),
                               startCenter: CGPoint(x: 46, y: 58), startRadius: 0,
                               endCenter: CGPoint(x: 46, y: 58), endRadius: 40, options: [])

        // Sunset scene inside the Q.
        let cx: CGFloat = 45, cy: CGFloat = 44, r: CGFloat = 21.4, hz = cy + r * 0.28
        ctx.saveGState()
        ctx.addEllipse(in: CGRect(x: cx - r, y: cy - r, width: 2 * r, height: 2 * r)); ctx.clip()
        ctx.saveGState()
        ctx.clip(to: CGRect(x: cx - r, y: cy - r, width: 2 * r, height: hz - cy + r))
        ctx.drawLinearGradient(gradient([(0, rgb(0x3f5f96)), (1, rgb(0xe08a6a))]),
                               start: CGPoint(x: 0, y: cy - r), end: CGPoint(x: 0, y: hz), options: [])
        ctx.restoreGState()
        ctx.setFillColor(rgb(0x132442)); ctx.fill(CGRect(x: cx - r, y: hz, width: 2 * r, height: cy + r - hz))
        let sunR = r * 0.36
        ctx.saveGState()
        ctx.move(to: CGPoint(x: cx - sunR, y: hz))
        ctx.addArc(center: CGPoint(x: cx, y: hz), radius: sunR, startAngle: .pi, endAngle: 2 * .pi, clockwise: false)
        ctx.closePath(); ctx.clip()
        ctx.drawLinearGradient(gradient([(0, rgb(0xffe09a)), (1, rgb(0xff7a45))]),
                               start: CGPoint(x: 0, y: hz - sunR), end: CGPoint(x: 0, y: hz), options: [])
        ctx.restoreGState()
        ctx.setLineCap(.round); ctx.setLineWidth(r * 0.075)
        for (radius, alpha) in [(r * 0.55, CGFloat(0.85)), (r * 0.76, CGFloat(0.5))] {
            ctx.addArc(center: CGPoint(x: cx, y: hz), radius: radius, startAngle: rad(215), endAngle: rad(325), clockwise: false)
            ctx.setStrokeColor(rgb(0xffd9a0, alpha)); ctx.strokePath()
        }
        for (x, y, w, h, alpha) in [(0.34, 0.12, 0.68, 0.07, 0.85), (0.22, 0.27, 0.44, 0.06, 0.6), (0.11, 0.41, 0.22, 0.05, 0.4)] as [(CGFloat, CGFloat, CGFloat, CGFloat, CGFloat)] {
            let bar = CGRect(x: cx - r * x, y: hz + r * y, width: r * w, height: r * h)
            ctx.addPath(CGPath(roundedRect: bar, cornerWidth: bar.height / 2, cornerHeight: bar.height / 2, transform: nil))
            ctx.setFillColor(rgb(0xff9a55, alpha)); ctx.fillPath()
        }
        ctx.restoreGState()

        // The Q: ring and pier in one stroke.
        let q = CGMutablePath()
        q.addArc(center: CGPoint(x: cx, y: cy), radius: 25, startAngle: rad(62), endAngle: rad(-270), clockwise: true)
        q.addLine(to: CGPoint(x: 86, y: cy + 25))
        ctx.saveGState()
        ctx.addPath(q.copy(strokingWithWidth: 7, lineCap: .round, lineJoin: .round, miterLimit: 10)); ctx.clip()
        ctx.drawLinearGradient(gradient([(0, rgb(0xf5f5f7)), (0.55, rgb(0xf5f5f7)), (1, rgb(0xffb070))]),
                               start: CGPoint(x: 20, y: 0), end: CGPoint(x: 86, y: 0), options: [.drawsBeforeStartLocation, .drawsAfterEndLocation])
        ctx.restoreGState()
        ctx.restoreGState()
        ctx.restoreGState()
    }
}
