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
    let landmarks = VNDetectFaceLandmarksRequest()
    let quality = VNDetectFaceCaptureQualityRequest()
    let handler = VNImageRequestHandler(cgImage: image, orientation: orientation, options: [:])
    do {
        try handler.perform([landmarks])
        if let faces = landmarks.results, !faces.isEmpty {
            quality.inputFaceObservations = faces
            try handler.perform([quality])
        }
    } catch {
        results.append(["path": path, "error": "系统人脸分析失败：\(error.localizedDescription)"])
        continue
    }
    let scored = quality.results ?? []
    var faces: [[String: Any]] = []
    for (index, face) in (landmarks.results ?? []).enumerated() {
        let box = face.boundingBox
        var item: [String: Any] = [
            "box": [Double(box.minX), 1 - Double(box.maxY), Double(box.width), Double(box.height)],
            "confidence": Double(face.confidence),
        ]
        if let yaw = face.yaw { item["yaw"] = yaw.doubleValue }
        if let roll = face.roll { item["roll"] = roll.doubleValue }
        if #available(macOS 12.0, *), let pitch = face.pitch { item["pitch"] = pitch.doubleValue }
        if index < scored.count, let q = scored[index].faceCaptureQuality { item["quality"] = Double(q) }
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
