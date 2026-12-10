import CoconutKit
import Foundation

/// Preferences that live only in this process. A preview writes nothing to the preferences of the app.
final class MemoryPreferences: PreferenceStore {
    private var values: [String: Any] = [:]

    func value(forKey key: String) -> Any? { values[key] }

    func set(_ value: Any?, forKey key: String) { values[key] = value }
}

/// The service of a preview (`Coconut.app --preview <folder>`): a child of the app on its own two ports, which stops
/// when the app quits. No login item and no launchd job runs it, so it never meets the Coconuts of this Mac.
final class PreviewService: @unchecked Sendable {
    let install: Install
    let helpers: URL
    let port: Int
    let tunnelPort: Int
    private let lock = NSLock()
    private var process: Process?

    /// Nil when this Mac gives no two free ports: a preview never falls back to the ports of the Coconuts of this Mac.
    init?(install: Install, helpers: URL) {
        guard let ports = Self.freePorts() else { return nil }
        self.install = install
        self.helpers = helpers
        (port, tunnelPort) = ports
    }

    /// The variables that point each program of the preview at its folder and its ports.
    var environment: [String: String] {
        var environment = LoginEnvironment.make(base: ProcessInfo.processInfo.environment, loginPath: nil)
        environment["COCONUT_INSTALL_DIR"] = install.root.path
        environment["COCONUT_PORT"] = String(port)
        environment["COCONUT_TUNNEL_PORT"] = String(tunnelPort)
        environment[PreviewRequest.environmentKey] = "1"
        return environment
    }

    var pid: Int32? {
        lock.withLock { process.flatMap { $0.isRunning ? $0.processIdentifier : nil } }
    }

    var control: ServiceControl {
        ServiceControl(job: { [self] in pid }, restart: { [self] in
            stop()
            return start() == nil
        })
    }

    /// Start `host.py serve`, as the login item does (Launch.service), but without its mark. Return the line of a
    /// failure, or nil.
    @discardableResult
    func start() -> String? {
        guard pid == nil else { return nil }
        guard let python = PythonLocator(environment: environment).locate() else { return PythonLocator.missingLine }
        var launch = Launch.service(install: install, python: python, environment: environment,
                                    teamHelper: helpers.appendingPathComponent("team-helper"),
                                    sidecar: helpers.appendingPathComponent("tunnel-sidecar"))
        launch.environment["COCONUT_LOGIN_ITEM"] = nil
        let child = Process()
        child.executableURL = launch.executable
        child.arguments = Array(launch.arguments.dropFirst())
        child.environment = launch.environment
        child.currentDirectoryURL = launch.directory
        child.standardInput = FileHandle.nullDevice
        do {
            try FileManager.default.createDirectory(at: install.logs, withIntermediateDirectories: true,
                                                    attributes: [.posixPermissions: 0o700])
            for (log, error) in [(launch.standardOutput, false), (launch.standardError, true)] {
                guard let log else { continue }
                if !FileManager.default.fileExists(atPath: log.path) {
                    FileManager.default.createFile(atPath: log.path, contents: nil, attributes: [.posixPermissions: 0o600])
                }
                let handle = try FileHandle(forWritingTo: log)
                handle.seekToEndOfFile()
                if error { child.standardError = handle } else { child.standardOutput = handle }
            }
            try child.run()
        } catch {
            return "Coconuts could not start: \(error.localizedDescription)"
        }
        lock.withLock { process = child }
        return nil
    }

    /// Stop the service: SIGTERM, on which it also stops its own children, then SIGKILL after ten seconds.
    func stop() {
        guard let child = lock.withLock({ process }), child.isRunning else { return }
        child.terminate()
        let deadline = Date().addingTimeInterval(10)
        while child.isRunning, Date() < deadline { usleep(100_000) }
        if child.isRunning {
            kill(child.processIdentifier, SIGKILL)
            child.waitUntilExit()
        }
    }

    /// Two ports of 127.0.0.1 that nothing uses now. Both sockets stay open until both ports are known, so the two
    /// are never the same port.
    static func freePorts() -> (Int, Int)? {
        func open() -> (Int32, Int)? {
            let descriptor = socket(AF_INET, SOCK_STREAM, 0)
            guard descriptor >= 0 else { return nil }
            var address = sockaddr_in()
            address.sin_family = sa_family_t(AF_INET)
            address.sin_addr.s_addr = inet_addr("127.0.0.1")
            address.sin_port = 0
            var length = socklen_t(MemoryLayout<sockaddr_in>.size)
            let bound = withUnsafePointer(to: &address) {
                $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { bind(descriptor, $0, length) }
            }
            let named = withUnsafeMutablePointer(to: &address) {
                $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { getsockname(descriptor, $0, &length) }
            }
            let port = Int(UInt16(bigEndian: address.sin_port))
            guard bound == 0, named == 0, port > 0 else {
                close(descriptor)
                return nil
            }
            return (descriptor, port)
        }
        guard let first = open() else { return nil }
        defer { close(first.0) }
        guard let second = open() else { return nil }
        defer { close(second.0) }
        return first.1 == second.1 ? nil : (first.1, second.1)
    }
}
