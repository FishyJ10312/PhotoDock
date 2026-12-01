import Foundation
import ImageIO
import Vision

// On-demand, read-only face analysis with the system Vision framework.
// Input: one JSON argument {"images": [absolute paths]}. Output: one JSON line.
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
    let rectangles = VNDetectFaceRectanglesRequest()
    if #available(macOS 12.0, *) { rectangles.revision = VNDetectFaceRectanglesRequestRevision3 }
    let landmarks = VNDetectFaceLandmarksRequest()
    let quality = VNDetectFaceCaptureQualityRequest()
    let handler = VNImageRequestHandler(cgImage: image, orientation: orientation, options: [:])
    do {
        // Separate handlers: in one handler the landmarks request reuses the
        // revision-3 face boxes, which shifts the calibrated eye openness.
        try handler.perform([landmarks])
        try VNImageRequestHandler(cgImage: image, orientation: orientation, options: [:]).perform([rectangles])
        if let faces = landmarks.results, !faces.isEmpty {
            quality.inputFaceObservations = faces
            try handler.perform([quality])
        }
    } catch {
        results.append(["path": path, "error": "系统人脸分析失败：\(error.localizedDescription)"])
        continue
    }
    let scored = quality.results ?? []
    let poses = rectangles.results ?? []
    func overlap(_ a: CGRect, _ b: CGRect) -> CGFloat {
        let i = a.intersection(b)
        if i.isNull { return 0 }
        let u = a.width * a.height + b.width * b.height - i.width * i.height
        return u > 0 ? i.width * i.height / u : 0
    }
    var faces: [[String: Any]] = []
    for face in landmarks.results ?? [] {
        let box = face.boundingBox
        var item: [String: Any] = [
            "box": [Double(box.minX), 1 - Double(box.maxY), Double(box.width), Double(box.height)],
            "confidence": Double(face.confidence),
        ]
        let pose = poses.max(by: { overlap($0.boundingBox, box) < overlap($1.boundingBox, box) })
        let posed = (pose != nil && overlap(pose!.boundingBox, box) > 0.5) ? pose! : face
        if let yaw = posed.yaw ?? face.yaw { item["yaw"] = yaw.doubleValue }
        if let roll = posed.roll ?? face.roll { item["roll"] = roll.doubleValue }
        if #available(macOS 12.0, *), let pitch = posed.pitch ?? face.pitch { item["pitch"] = pitch.doubleValue }
        // The quality request does not keep the landmarks order; pair by box.
        if let rated = scored.max(by: { overlap($0.boundingBox, box) < overlap($1.boundingBox, box) }),
           overlap(rated.boundingBox, box) > 0.5, let q = rated.faceCaptureQuality { item["quality"] = Double(q) }
        if let marks = face.landmarks {
            if let left = eyeOpenness(marks.leftEye, box: box, size: size) { item["left_eye"] = left }
            if let right = eyeOpenness(marks.rightEye, box: box, size: size) { item["right_eye"] = right }
            if let c = centre(marks.leftEye, box: box) { item["left_eye_centre"] = c }
            if let c = centre(marks.rightEye, box: box) { item["right_eye_centre"] = c }
        }
        faces.append(item)
    }
    results.append(["path": path, "width": Int(size.width), "height": Int(size.height), "faces": faces])
}
finish(["images": results])
