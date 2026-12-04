import AppKit
import CoconutKit
import ServiceManagement

/// Coconut.app has no window and no Dock icon (LSUIElement). It registers the login items, installs the source that it
/// carries after each Sparkle update, and runs Sparkle. A person or an agent works with Coconut through the `coconut`
/// tool in Contents/Helpers.
@MainActor
final class AppDelegate: NSObject, NSApplicationDelegate {
    private var updater: Updater?
    private var model: AppModel?

    func applicationDidFinishLaunching(_ notification: Notification) {
        updater = Updater()
        let model = AppModel()
        self.model = model
        // A new launch that is not a login item, not the install script, not Sparkle and not `coconut update`: a person
        // opened the app on a Mac without Coconut. Without the login item of the app, a login cannot start it.
        let preferences = UpdatePreferences()
        if !TestIsolation.active && !model.install.isInstalled() && LegacyAgents.present().isEmpty
            && SetUpRequest.mode(arguments: CommandLine.arguments) == nil
            && !RemoveRequest.asked(arguments: CommandLine.arguments)
            && SMAppService.mainApp.status == .notRegistered
            && preferences.pendingInstall == nil && preferences.pendingRequest == nil {
            NSApp.activate(ignoringOtherApps: true)
            showAlert()
        }
    }

    /// A person opened the app again while it runs, from Finder or the Dock: that open makes the app active. `open -g`
    /// (the install script, `coconut update`) sends a reopen too, but the app stays inactive. A launch at login or by
    /// Sparkle is a new launch, and a new launch gets no reopen.
    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        if NSApp.isActive { showAlert() }
        return false
    }

    /// On a Mac without Coconut, the alert offers the set-up, as `--set-up` does.
    private func showAlert() {
        guard !TestIsolation.active, let model else { return }
        let alert = NSAlert()
        alert.messageText = "Coconut runs in the background"
        alert.informativeText = "Coconut has no window. To see its state, run this command in Terminal:\n\n"
            + "\(model.tool.path) status"
        let offerSetUp = !model.install.isInstalled() && LegacyAgents.present().isEmpty
        if offerSetUp {
            alert.informativeText = "Coconut is not set up on this Mac. Set Up installs it in \(model.install.root.path) "
                + "and adds its login items. Then run this command in Terminal:\n\n\(model.tool.path) status"
            alert.addButton(withTitle: "Set Up")
            alert.addButton(withTitle: "Not Now")
        }
        let answer = alert.runModal()
        NSApp.hide(nil)
        if offerSetUp && answer == .alertFirstButtonReturn {
            Task { await model.setUp() }
        }
    }
}

let delegate = AppDelegate()
NSApplication.shared.delegate = delegate
NSApplication.shared.run()
