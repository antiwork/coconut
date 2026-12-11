import CoreGraphics
import CoreImage
import Foundation
import ImageIO
import UniformTypeIdentifiers

/// The QR code of a pairing link, for `coconuts member invite`. The camera of the phone reads it and opens Coconuts with the
/// link. `modules[row][column]` is true for a dark module. The quiet zone is not in it.
public struct PairingQR: Equatable {
    public let modules: [[Bool]]

    /// Nil when Core Image cannot make a code for the text, for example a text that is too long.
    public init?(_ text: String) {
        guard let filter = CIFilter(name: "CIQRCodeGenerator") else { return nil }
        filter.setValue(Data(text.utf8), forKey: "inputMessage")
        filter.setValue("M", forKey: "inputCorrectionLevel")
        guard let image = filter.outputImage else { return nil }
        let size = Int(image.extent.width)
        guard size > 0, size == Int(image.extent.height),
              let bitmap = CIContext(options: [.useSoftwareRenderer: true]).createCGImage(image, from: image.extent),
              let data = bitmap.dataProvider?.data, let bytes = CFDataGetBytePtr(data) else { return nil }
        let step = bitmap.bitsPerPixel / 8, row = bitmap.bytesPerRow
        modules = (0..<size).map { y in (0..<size).map { x in bytes[y * row + x * step] < 128 } }
    }

    init(modules: [[Bool]]) { self.modules = modules }

    /// The code for a terminal: two rows of modules in each line, with the quiet zone of 4 modules that a reader needs.
    /// A light module is a full block and a dark one a space, so the code reads on a dark terminal. `inverted` is for
    /// a terminal with a light background.
    public func terminal(inverted: Bool = false) -> String {
        let quiet = 4, size = modules.count
        func dark(_ y: Int, _ x: Int) -> Bool {
            let inside = y >= 0 && y < size && x >= 0 && x < size && modules[y][x]
            return inside != inverted
        }
        var lines: [String] = []
        var y = -quiet
        while y < size + quiet {
            var line = ""
            for x in -quiet..<size + quiet {
                switch (dark(y, x), dark(y + 1, x)) {
                case (false, false): line += "\u{2588}"
                case (false, true): line += "\u{2580}"
                case (true, false): line += "\u{2584}"
                case (true, true): line += " "
                }
            }
            lines.append(line)
            y += 2
        }
        return lines.joined(separator: "\n")
    }

    /// A PNG of the code: black on white, `scale` pixels for each module, with the quiet zone.
    public func png(scale: Int = 10) -> Data? {
        let quiet = 4, size = modules.count, side = (size + 2 * quiet) * scale
        guard let context = CGContext(data: nil, width: side, height: side, bitsPerComponent: 8, bytesPerRow: 0,
                                      space: CGColorSpaceCreateDeviceGray(),
                                      bitmapInfo: CGImageAlphaInfo.none.rawValue) else { return nil }
        context.setFillColor(gray: 1, alpha: 1)
        context.fill(CGRect(x: 0, y: 0, width: side, height: side))
        context.setFillColor(gray: 0, alpha: 1)
        for (y, row) in modules.enumerated() {
            for (x, dark) in row.enumerated() where dark {
                // Core Graphics counts rows from the bottom.
                context.fill(CGRect(x: (x + quiet) * scale, y: (size - 1 - y + quiet) * scale, width: scale, height: scale))
            }
        }
        let data = NSMutableData()
        guard let image = context.makeImage(),
              let destination = CGImageDestinationCreateWithData(data, UTType.png.identifier as CFString, 1, nil) else {
            return nil
        }
        CGImageDestinationAddImage(destination, image, nil)
        return CGImageDestinationFinalize(destination) ? data as Data : nil
    }
}
