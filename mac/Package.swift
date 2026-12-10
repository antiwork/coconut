// swift-tools-version:5.9
// Coconut.app on this Mac: the app (CoconutApp, with one window for the set-up), CoconutKit and the `coconut` tool.
// scripts/mac_app.py builds the products and makes the bundle.
import PackageDescription

let package = Package(
    name: "CoconutMac",
    platforms: [.macOS(.v14)],
    products: [
        .library(name: "CoconutKit", targets: ["CoconutKit"]),
        // The bundle renames this to Contents/Helpers/coconut.
        .executable(name: "CoconutTool", targets: ["CoconutTool"]),
        // The bundle renames this to Contents/MacOS/Coconut.
        .executable(name: "CoconutApp", targets: ["CoconutApp"]),
    ],
    dependencies: [
        // The updater of Coconut.app. The owner made the EdDSA key pair of the feed with this version. Update both
        // together.
        .package(url: "https://github.com/sparkle-project/Sparkle", exact: "2.10.0"),
    ],
    targets: [
        .target(name: "CoconutKit"),
        .executableTarget(name: "CoconutTool", dependencies: ["CoconutKit"]),
        .executableTarget(name: "CoconutApp", dependencies: ["CoconutKit", .product(name: "Sparkle", package: "Sparkle")],
                          swiftSettings: [.enableExperimentalFeature("StrictConcurrency")],
                          // The bundle keeps Sparkle.framework in Contents/Frameworks.
                          linkerSettings: [.unsafeFlags(["-Xlinker", "-rpath", "-Xlinker", "@executable_path/../Frameworks"])]),
    ]
)
