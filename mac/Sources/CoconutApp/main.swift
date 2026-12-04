import AppKit

/// Coconut.app has no window and no Dock icon (LSUIElement). It registers the login items, installs the source that it
/// carries after each Sparkle update, and runs Sparkle. A person or an agent works with Coconut through the `coconut`
/// tool in Contents/Helpers.
@MainActor
final class AppDelegate: NSObject, NSApplicationDelegate {
    private var updater: Updater?
    private var model: AppModel?

    func applicationDidFinishLaunching(_ notification: Notification) {
        updater = Updater()
        model = AppModel()
    }

    /// A person opened the app from Finder or the Dock. `open -g` (the install script, `coconut update`, the service)
    /// does not make the app active, so it shows nothing then.
    func applicationDidBecomeActive(_ notification: Notification) {
        guard !TestIsolation.active, let model else { return }
        let alert = NSAlert()
        alert.messageText = "Coconut runs in the background"
        alert.informativeText = "Coconut has no window. To see its state, run this command in Terminal:\n\n"
            + "\(model.tool.path) status"
        alert.runModal()
        NSApp.hide(nil)
    }
}

let delegate = AppDelegate()
NSApplication.shared.delegate = delegate
NSApplication.shared.run()
