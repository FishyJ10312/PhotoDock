import Foundation
import CoreImage
import ImageIO
import Vision

// On-demand, read-only face analysis with the system Vision framework.
// Input: one JSON argument {"images": [absolute paths], "thumbs": optional bool}.
// Output: one JSON line. With "thumbs", each face also carries a small JPEG of
// the face (base64) so the photographer can compare eyes across frames.
// No model files are shipped; nothing is written to disk.
func finish(_ value: [String: Any], code: Int32 = 0) -> Never {
    let data = try! JSONSerialization.data(withJSONObject: value, options: [.sortedKeys])
    FileHandle.standardOutput.write(data)
    FileHandle.standardOutput.write(Data([10]))
    exit(code)
}

guard CommandLine.arguments.count == 2,
      let data = CommandLine.arguments[1].data(using: .utf8),
      let request = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
      let images = request["images"] as? [String], !images.isEmpty, images.count <= 30 else {
    finish(["error": "人脸分析参数无效"], code: 1)
}

func eyeOpenness(_ region: VNFaceLandmarkRegion2D?, box: CGRect, size: CGSize) -> Double? {
    guard let region = region, region.pointCount >= 4 else { return nil }
    let points = region.normalizedPoints.map { CGPoint(x: Double($0.x) * box.width * size.width,
                                                       y: Double($0.y) * box.height * size.height) }
    let xs = points.map { $0.x }, ys = points.map { $0.y }
    let width = (xs.max()! - xs.min()!)
    guard width > 0 else { return nil }
    return Double((ys.max()! - ys.min()!) / width)
}

func centre(_ region: VNFaceLandmarkRegion2D?, box: CGRect) -> [Double]? {
    guard let region = region, region.pointCount > 0 else { return nil }
    let n = Double(region.pointCount)
    let x = region.normalizedPoints.reduce(0.0) { $0 + Double($1.x) } / n
    let y = region.normalizedPoints.reduce(0.0) { $0 + Double($1.y) } / n
    // Normalised to the oriented image, top-left origin.
    return [Double(box.minX) + x * Double(box.width), 1 - (Double(box.minY) + y * Double(box.height))]
}

// Vision looks at a downscaled copy of the whole frame, so in a large group
// shot (A7-class 7008 px wide, faces ~80-150 px) it found 12 of ~70 faces.
// After the whole-frame pass, overlapping tiles are analysed at their own
// resolution and faces not already found are added. Whole-frame faces keep
// the calibrated values; a tile face is kept only when it lies inside the
// tile's interior, and the overlap is wider than any face in such a frame.
let TILE_MIN_EDGE = 2400.0   // tile only frames larger than this
let TILE_TARGET = 1800.0     // approximate tile edge in pixels
let TILE_OVERLAP = 0.3       // fraction of a tile shared with its neighbour

func overlap(_ a: CGRect, _ b: CGRect) -> CGFloat {
    let i = a.intersection(b)
    if i.isNull { return 0 }
    let u = a.width * a.height + b.width * b.height - i.width * i.height
    return u > 0 ? i.width * i.height / u : 0
}

// Analyse one region of interest (Vision coordinates: normalised, bottom-left origin).
func analyseRegion(_ image: CGImage, orientation: CGImagePropertyOrientation, size: CGSize,
                   roi: CGRect) throws -> [(box: CGRect, item: [String: Any])] {
    let rectangles = VNDetectFaceRectanglesRequest()
    if #available(macOS 12.0, *) { rectangles.revision = VNDetectFaceRectanglesRequestRevision3 }
    let landmarks = VNDetectFaceLandmarksRequest()
    let quality = VNDetectFaceCaptureQualityRequest()
    landmarks.regionOfInterest = roi
    rectangles.regionOfInterest = roi
    let handler = VNImageRequestHandler(cgImage: image, orientation: orientation, options: [:])
    // Separate handlers: in one handler the landmarks request reuses the
    // revision-3 face boxes, which shifts the calibrated eye openness.
    try handler.perform([landmarks])
    try VNImageRequestHandler(cgImage: image, orientation: orientation, options: [:]).perform([rectangles])
    if let faces = landmarks.results, !faces.isEmpty {
        quality.regionOfInterest = roi
        quality.inputFaceObservations = faces
        try handler.perform([quality])
    }
    let scored = quality.results ?? []
    let poses = rectangles.results ?? []
    var found: [(box: CGRect, item: [String: Any])] = []
    for face in landmarks.results ?? [] {
        // With a region of interest, Vision still reports boxes in
        // whole-frame coordinates (checked on a 7008 px A7M5 frame).
        let box = face.boundingBox, local = box
        var item: [String: Any] = [
            "box": [Double(box.minX), 1 - Double(box.maxY), Double(box.width), Double(box.height)],
            "confidence": Double(face.confidence),
        ]
        let pose = poses.max(by: { overlap($0.boundingBox, local) < overlap($1.boundingBox, local) })
        let posed = (pose != nil && overlap(pose!.boundingBox, local) > 0.5) ? pose! : face
        if let yaw = posed.yaw ?? face.yaw { item["yaw"] = yaw.doubleValue }
        if let roll = posed.roll ?? face.roll { item["roll"] = roll.doubleValue }
        if #available(macOS 12.0, *), let pitch = posed.pitch ?? face.pitch { item["pitch"] = pitch.doubleValue }
        // The quality request does not keep the landmarks order; pair by box.
        if let rated = scored.max(by: { overlap($0.boundingBox, local) < overlap($1.boundingBox, local) }),
           overlap(rated.boundingBox, local) > 0.5, let q = rated.faceCaptureQuality { item["quality"] = Double(q) }
        if let marks = face.landmarks {
            if let left = eyeOpenness(marks.leftEye, box: box, size: size) { item["left_eye"] = left }
            if let right = eyeOpenness(marks.rightEye, box: box, size: size) { item["right_eye"] = right }
            if let c = centre(marks.leftEye, box: box) { item["left_eye_centre"] = c }
            if let c = centre(marks.rightEye, box: box) { item["right_eye_centre"] = c }
        }
        found.append((box, item))
    }
    return found
}

func tiles(_ size: CGSize) -> [CGRect] {
    guard max(size.width, size.height) > TILE_MIN_EDGE else { return [] }
    func spans(_ length: Double) -> [(Double, Double)] {
        let n = max(1, Int(ceil((length / TILE_TARGET - TILE_OVERLAP) / (1 - TILE_OVERLAP))))
        let edge = min(1.0, 1.0 / (Double(n) - Double(n - 1) * TILE_OVERLAP))
        let step = n > 1 ? (1 - edge) / Double(n - 1) : 0
        return (0..<n).map { (Double($0) * step, edge) }
    }
    var result: [CGRect] = []
    for (y, h) in spans(Double(size.height)) {
        for (x, w) in spans(Double(size.width)) { result.append(CGRect(x: x, y: y, width: w, height: h)) }
    }
    return result.count > 1 ? result : []
}

// A tile face counts only away from the tile's cut edges (an edge of the frame is fine).
func interior(_ box: CGRect, of tile: CGRect) -> Bool {
    let mx = tile.width * 0.02, my = tile.height * 0.02
    return (tile.minX <= 0 || box.minX >= tile.minX + mx) && (tile.maxX >= 1 || box.maxX <= tile.maxX - mx)
        && (tile.minY <= 0 || box.minY >= tile.minY + my) && (tile.maxY >= 1 || box.maxY <= tile.maxY - my)
}

let wantThumbs = (request["thumbs"] as? Bool) ?? false
let THUMB_EDGE = 160.0
let thumbContext = CIContext(options: [.cacheIntermediates: false])

// Face plus forehead and chin, from the oriented frame (Vision and Core Image
// both use a bottom-left origin), scaled to THUMB_EDGE pixels high.
func thumbnail(_ oriented: CIImage, box: CGRect, size: CGSize) -> String? {
    let w = box.width * size.width, h = box.height * size.height
    let side = max(w, h) * 1.5
    let rect = CGRect(x: box.midX * size.width - side / 2, y: box.midY * size.height - side / 2,
                      width: side, height: side).intersection(oriented.extent)
    guard !rect.isNull, rect.width > 4, rect.height > 4 else { return nil }
    let scale = min(1.0, THUMB_EDGE / rect.height)
    let image = oriented.cropped(to: rect)
        .transformed(by: CGAffineTransform(translationX: -rect.minX, y: -rect.minY))
        .transformed(by: CGAffineTransform(scaleX: scale, y: scale))
    guard let space = CGColorSpace(name: CGColorSpace.sRGB),
          let data = thumbContext.jpegRepresentation(of: image, colorSpace: space,
              options: [CIImageRepresentationOption(rawValue: kCGImageDestinationLossyCompressionQuality as String): 0.75])
    else { return nil }
    return "data:image/jpeg;base64," + data.base64EncodedString()
}

var results: [[String: Any]] = []
for path in images {
    let url = URL(fileURLWithPath: path)
    guard let source = CGImageSourceCreateWithURL(url as CFURL, nil),
          let image = CGImageSourceCreateImageAtIndex(source, 0, nil) else {
        results.append(["path": path, "error": "无法读取图像"])
        continue
    }
    let properties = CGImageSourceCopyPropertiesAtIndex(source, 0, nil) as? [CFString: Any] ?? [:]
    let raw = (properties[kCGImagePropertyOrientation] as? UInt32) ?? 1
    let orientation = CGImagePropertyOrientation(rawValue: raw) ?? .up
    var size = CGSize(width: image.width, height: image.height)
    if [5, 6, 7, 8].contains(raw) { size = CGSize(width: size.height, height: size.width) }
    // Eye contours come from the landmarks request's own face detection; the
    // closed-eye thresholds are calibrated on it (running landmarks on other
    // boxes shifts the openness values). Head pose comes separately from the
    // face-rectangles request, revision 3 (macOS 12+): continuous yaw/roll
    // and pitch, which the landmarks request leaves empty or coarse. Faces are
    // paired by box overlap.
    var found: [(box: CGRect, item: [String: Any])]
    do {
        found = try analyseRegion(image, orientation: orientation, size: size, roi: CGRect(x: 0, y: 0, width: 1, height: 1))
        for tile in tiles(size) {
            for face in try analyseRegion(image, orientation: orientation, size: size, roi: tile)
            where interior(face.box, of: tile) && !found.contains(where: { overlap($0.box, face.box) > 0.3 }) {
                var item = face.item
                item["tiled"] = true
                found.append((face.box, item))
            }
        }
    } catch {
        results.append(["path": path, "error": "系统人脸分析失败：\(error.localizedDescription)"])
        continue
    }
    if wantThumbs {
        let oriented = CIImage(cgImage: image).oriented(orientation)
        for i in found.indices {
            if let thumb = thumbnail(oriented, box: found[i].box, size: size) { found[i].item["thumb"] = thumb }
        }
    }
    results.append(["path": path, "width": Int(size.width), "height": Int(size.height), "faces": found.map { $0.item }])
}
finish(["images": results])
