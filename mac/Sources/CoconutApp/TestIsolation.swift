import Foundation

/// A test run hosts the app. It must not register login items, install or update the person's Coconuts, start a Sparkle
/// check or show an alert.
enum TestIsolation {
    static let active = ProcessInfo.processInfo.environment["XCTestConfigurationFilePath"] != nil
}
