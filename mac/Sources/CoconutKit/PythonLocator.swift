import Foundation

/// Finds a Python that can start `host.py` and the service, which need only the standard library.
///
/// It never uses /usr/bin/python3: without the Command Line Tools, that command opens an installation dialog, and
/// their Python is older than 3.11.
public struct PythonLocator {
    public static let minimumVersion = (3, 11)

    public let environment: [String: String]
    public let home: URL
    public let fileManager: FileManager
    /// A team-only install takes only the Python of Homebrew, never the one that COCONUT_PYTHON names.
    public let mode: InstallMode

    public init(environment: [String: String] = ProcessInfo.processInfo.environment,
                home: URL = FileManager.default.homeDirectoryForCurrentUser, fileManager: FileManager = .default,
                mode: InstallMode = .full) {
        self.environment = environment
        self.home = home
        self.fileManager = fileManager
        self.mode = mode
    }

    /// The Pythons to try, in order, without duplicates. Nothing here runs a Python.
    public func candidates() -> [URL] {
        var found: [URL] = []
        if mode == .full, let explicit = environment["COCONUT_PYTHON"], !explicit.isEmpty {
            found.append(URL(fileURLWithPath: (explicit as NSString).expandingTildeInPath))
        }
        found += [URL(fileURLWithPath: "/opt/homebrew/bin/python3"), URL(fileURLWithPath: "/usr/local/bin/python3")]
        var seen = Set<String>()
        return found.filter { seen.insert($0.path).inserted }
    }

    /// The line when no candidate fits. 3.11 is the oldest Python that the tests of Coconut run on.
    public static func missingLine(mode: InstallMode) -> String {
        "Coconut found no Python 3.11 or later in /opt/homebrew/bin or /usr/local/bin. Install it with Homebrew: "
            + "brew install python"
    }

    /// The first candidate that exists and that `accepts` approves. The default check runs the Python once.
    public func locate(accepts: (URL) -> Bool = PythonLocator.isSupported) -> URL? {
        candidates().first { fileManager.isExecutableFile(atPath: $0.path) && accepts($0) }
    }

    /// True when the Python runs and is at least `minimumVersion`. `-S` keeps the probe from running the code of the
    /// site folders, which an agent run can write when it is not confined.
    public static func isSupported(_ python: URL) -> Bool {
        let process = Process()
        process.executableURL = python
        let (major, minor) = minimumVersion
        process.arguments = ["-I", "-S", "-c", "import sys; sys.exit(0 if sys.version_info >= (\(major), \(minor)) else 1)"]
        process.standardInput = FileHandle.nullDevice
        process.standardOutput = FileHandle.nullDevice
        process.standardError = FileHandle.nullDevice
        do {
            try process.run()
        } catch {
            return false
        }
        process.waitUntilExit()
        return process.terminationStatus == 0
    }
}
