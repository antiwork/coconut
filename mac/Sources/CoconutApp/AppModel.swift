import AppKit
import CoconutKit
import Foundation
import ServiceManagement

/// The work of the app on this Mac: the login items, the set-up, the install of the source after a Sparkle update, and
/// the removal of a team-only install. The app has no window, so each failure goes to the last update error, which
/// `coconut status` prints.
@MainActor
final class AppModel {
    static let startAtLoginKey = "startAtLogin"

    /// The mode of the install (InstallMode). Only `--set-up` changes it, at the start.
    let mode: InstallMode
    // The login items start without the environment of the app, so the app ignores COCONUT_INSTALL_DIR too. Both
    // read the same preference.
    let install = Install.standard(environment: [:])
    private var status: Status
    private var legacyAgents: [String] = []
    private var timer: Timer?
    private var couldRegister = false
    /// True while an install, an update or a removal runs.
    private var busy = false
    /// Why `--set-up` did not run: the Mac has an install of the other mode.
    private var setUpRefusal: String?

    init() {
        UserDefaults.standard.register(defaults: [Self.startAtLoginKey: true])
        // The mode comes from the preference, which a locked screen does not hide (pull request 432).
        var mode = InstallMode.standard(environment: [:])
        // A lost preference must not make a team-only Mac a full install. The store decides too, once per launch: the
        // read opens it read-only and never waits for a lock (TeamFolderMark), so it cannot hold the main thread.
        if mode == .full && TeamFolderMark.isTeamOnly(install: install) {
            UserDefaults.standard.set(InstallMode.team.preferenceValue, forKey: InstallMode.preferenceKey)
            mode = .team
        }
        if let requested = SetUpRequest.mode(arguments: CommandLine.arguments) {
            setUpRefusal = SetUpRequest.check(requested: requested, recorded: mode, installed: install.isInstalled())
            if setUpRefusal == nil && requested != mode {
                UserDefaults.standard.set(requested.preferenceValue, forKey: InstallMode.preferenceKey)
                mode = requested
            }
        }
        self.mode = mode
        status = StatusReader(install: install).read(healthy: false)
        start()
    }

    var tool: URL { Bundle.main.bundleURL.appendingPathComponent("Contents/Helpers/coconut") }

    var version: String {
        let info = Bundle.main.infoDictionary ?? [:]
        return "\(info["CFBundleShortVersionString"] as? String ?? "development") (\(info["CFBundleVersion"] as? String ?? "0"))"
    }

    var startAtLogin: Bool { UserDefaults.standard.bool(forKey: Self.startAtLoginKey) }

    private func fail(_ line: String) {
        UpdatePreferences().record(UpdateResult(time: Date(), outcome: .failed, message: line))
    }

    func start() {
        // A test run hosts the app, and it must not register login items, install or update the person's Coconut.
        guard timer == nil, !TestIsolation.active else { return }
        if RemoveRequest.asked(arguments: CommandLine.arguments) {
            if mode == .team {
                // No registration and no update: the app removes what it installed, then quits.
                Task { await remove() }
                return
            }
            // A full install changes nothing and starts as always. `coconut status` shows the line.
            fail(RemoveRequest.fullInstall)
        }
        registerIfNeeded()
        Task {
            await refresh()
            if let refusal = setUpRefusal {
                // A command opened the app, so `coconut status` shows this line as the last update error.
                return fail(refusal)
            }
            // The install script (updates/install.sh) opens the app with --set-up, so the person needs no click.
            if CommandLine.arguments.contains(SetUpRequest.argument) && legacyAgents.isEmpty
                && status.service != .running {
                await setUp()
            } else if legacyAgents.isEmpty && install.isInstalled() && !install.isCheckout() {
                // After Sparkle installs a new app, the new app updates the source that it carries.
                await update(ifNeeded: true)
            } else if !install.isInstalled() && UpdatePreferences().pendingInstall != nil {
                // No service to update: the new app is the whole update. While an earlier LaunchAgent runs the old
                // source, the install stays pending.
                UpdatePreferences().record(UpdateResult(time: Date(), outcome: .installed, version: version))
            }
        }
        // The common modes keep the timer running while the alert of a Finder open shows.
        let timer = Timer(timeInterval: 5, repeats: true) { [weak self] _ in
            Task { await self?.refresh() }
        }
        RunLoop.main.add(timer, forMode: .common)
        self.timer = timer
    }

    /// Read the status again, and return the login item status of this read.
    @discardableResult
    func refresh() async -> [LoginItem: SMAppService.Status] {
        let healthy = await StatusReader.checkHealth(url: mode.healthURL)
        status = StatusReader(install: install).read(healthy: healthy)
        legacyAgents = LegacyAgents.present()
        // Coconut can be installed, or `coconut migrate` can remove the earlier LaunchAgents, while the app runs.
        // Register then.
        let canRegister = legacyAgents.isEmpty && status.service != .notInstalled
        if canRegister && !couldRegister { registerIfNeeded() }
        couldRegister = canRegister
        // Each status is a request to launchd. Read them off the main thread.
        return await Task.detached(priority: .utility) { LoginItems().statuses() }.value
    }

    /// Register the login items of the mode (the app and its agents) when the person wants them, Coconut is installed
    /// and no old LaunchAgent runs it. Each launch registers them again when one is missing.
    /// A first install registers them before the source exists: the tool of the agents waits, and the install starts it.
    /// Return the failure line, or nil.
    @discardableResult
    func registerIfNeeded(beforeInstall: Bool = false) -> String? {
        legacyAgents = LegacyAgents.present()
        guard startAtLogin, legacyAgents.isEmpty, beforeInstall || install.isInstalled() else { return nil }
        return LoginItems().register(for: mode)
    }

    /// Install Coconut in the install folder, with the source of this app.
    /// The service of the app runs only as its login item, so a first install turns on Start at Login. The install
    /// starts the login item, which must be registered and allowed first.
    func setUp() async {
        guard !busy else { return }
        UserDefaults.standard.set(true, forKey: Self.startAtLoginKey)
        let loginError = registerIfNeeded(beforeInstall: true)
        let loginItems = await refresh()
        guard loginItems[.agent(.service)] == .enabled else {
            let argument = mode == .team ? " \(SetUpRequest.teamOnlyArgument)" : ""
            return fail(loginItems.values.contains(.requiresApproval)
                ? "Allow Coconut in System Settings > General > Login Items. Then run: pkill -x Coconut; "
                    + "open -g \(Bundle.main.bundleURL.path) --args \(SetUpRequest.argument)\(argument)"
                : loginError ?? "Coconut could not add its login items.")
        }
        await update(ifNeeded: false, setUp: true)
    }

    /// Install the source of this app when it is newer. deploy.py lets the running turns finish first.
    func update(ifNeeded: Bool, setUp: Bool = false) async {
        guard !busy else { return }
        busy = true
        let result = await runTool(SetUpRequest.installSourceArguments(ifNeeded: ifNeeded, setUp: setUp, mode: mode))
        busy = false
        let preferences = UpdatePreferences()
        if result.0 != 0 {
            // `coconut update --wait` and `coconut status` report this step after an app update.
            fail("The service update failed: \(DeployResult.failureLine(output: result.1))")
        } else if let relayError = DeployResult(output: result.1)?.relayError {
            // deploy.py keeps the source and exits 0, but a paired phone cannot reach this Mac.
            fail("The relay did not restart: \(relayError)")
        } else if preferences.pendingInstall != nil || setUp {
            // The new app runs, and the service has its source. The app update is complete. A set-up that works after
            // an approval of the login items also replaces the earlier failure line.
            preferences.record(UpdateResult(time: Date(), outcome: .installed, version: version))
        }
        await refresh()
    }

    /// `Coconut.app --remove` on a team-only Mac with no person: remove the login items of the app, which needs no
    /// approval, run the uninstaller of the install folder of this app, move that folder to the Trash, remove the
    /// preference, and quit. The install is the one of the preference (Install.standard ignores COCONUT_INSTALL_DIR),
    /// so the app never removes another folder. A failure goes to the last update error, which coconut status prints.
    func remove() async {
        guard mode == .team else { return fail(RemoveRequest.fullInstall) }
        let install = install
        let key = Self.startAtLoginKey
        busy = true
        // The question of the store, each change of a login item and the uninstaller run off the main thread (pull
        // request 441), in the order of RemoveRequest.run: a refusal of the question changes nothing, also not Start at
        // Login, so the service keeps running, and each bot keeps answering.
        let failure = await Task.detached(priority: .utility) { () -> String? in
            RemoveRequest.run(install: install,
                              unregister: {
                                  UserDefaults.standard.set(false, forKey: key)
                                  return LoginItems().unregister()
                              },
                              unloaded: RemoveRequest.serviceUnloaded, uninstall: { Self.uninstall(install) },
                              register: { LoginItems().register(for: .team) })
        }.value
        busy = false
        if let failure {
            // A removal that put the login items back keeps Start at Login.
            if failure.hasSuffix(RemoveRequest.restored) {
                UserDefaults.standard.set(true, forKey: Self.startAtLoginKey)
            }
            return fail(failure)
        }
        // A later set-up starts clean: coconut status shows no old update error.
        RemoveRequest.preferenceKeys.forEach { UserDefaults.standard.removeObject(forKey: $0) }
        NSApp.terminate(nil)
    }

    /// Run `desktop.py uninstall --yes` of the install, which stops the service and removes the data and edits nothing
    /// in the harness, then move the install folder to the Trash. Return the line of a failure, or nil.
    nonisolated static func uninstall(_ install: Install) -> String? {
        guard install.isInstalled(), !install.isCheckout() else {
            return "Coconut.app --remove removes only a folder that it installed: \(install.root.path)."
        }
        let environment = LoginEnvironment.make(base: ProcessInfo.processInfo.environment, loginPath: nil, saved: [:])
        guard let python = PythonLocator(environment: environment, mode: .team).locate() else {
            return PythonLocator.missingLine(mode: .team)
        }
        let process = Process()
        process.executableURL = python
        process.arguments = [install.root.appendingPathComponent("scripts/desktop.py").path, "uninstall", "--yes"]
        process.currentDirectoryURL = install.root
        process.environment = environment
        process.standardInput = FileHandle.nullDevice
        let output = Pipe()
        process.standardOutput = output
        process.standardError = output
        do {
            try process.run()
        } catch {
            return "Coconut could not start Python: \(error.localizedDescription)"
        }
        let text = String(decoding: output.fileHandleForReading.readDataToEndOfFile(), as: UTF8.self)
        process.waitUntilExit()
        guard process.terminationStatus == 0 else {
            return text.split(whereSeparator: \.isNewline).last.map(String.init) ?? "The uninstaller failed."
        }
        do {
            try FileManager.default.trashItem(at: install.root, resultingItemURL: nil)
        } catch {
            return "Coconut removed its data, but it could not move \(install.root.path) to the Trash: "
                + error.localizedDescription
        }
        return nil
    }

    /// Run the `coconut` tool of this bundle. Return its exit code and its output.
    func runTool(_ arguments: [String]) async -> (Int32, String) {
        let tool = tool
        // The tool must use the install folder of the app, also when the app inherited another COCONUT_INSTALL_DIR.
        var environment = ProcessInfo.processInfo.environment
        environment["COCONUT_INSTALL_DIR"] = install.root.path
        // With COCONUT_INSTALL_DIR, the tool takes the mode from COCONUT_MODE (InstallMode.standard).
        mode.apply(to: &environment)
        return await Task.detached { () -> (Int32, String) in
            let process = Process()
            process.executableURL = tool
            process.arguments = arguments
            process.environment = environment
            let output = Pipe()
            process.standardOutput = output
            process.standardError = output
            do {
                try process.run()
            } catch {
                return (-1, error.localizedDescription)
            }
            let data = output.fileHandleForReading.readDataToEndOfFile()
            process.waitUntilExit()
            return (process.terminationStatus, String(decoding: data, as: UTF8.self))
        }.value
    }
}
