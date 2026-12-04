import AppKit
import CoconutKit
import ServiceManagement
import SwiftUI

struct MacAppSettings: View {
    @EnvironmentObject private var model: AppModel
    @EnvironmentObject private var updater: Updater
    @Environment(\.openWindow) private var openWindow

    private var full: Bool { model.mode == .full }
    private var installed: Bool { model.status.service != .notInstalled }

    private var notices: [String] {
        var lines = [model.activity, model.updateError, model.loginError].compactMap { $0 }
        if model.startAtLogin && model.legacyAgents.isEmpty && installed {
            lines += model.mode.loginItems.filter { model.loginItems[$0].map { $0 != .enabled } ?? false }.map {
                "Login item \($0.name): \(Self.describe(model.loginItems[$0] ?? .notFound))"
            }
        }
        return lines
    }

    var body: some View {
        BoardSection("This Mac") {
            BoardRow(symbol: "desktopcomputer", title: "Service", detail: full ? nil : "Team only",
                     value: Self.describe(model.status.service), chevron: false)
                .accessibilityIdentifier("mac-service")
            if full {
                BoardRow(symbol: "antenna.radiowaves.left.and.right", title: "Relay",
                         value: model.status.relay.replacingOccurrences(of: "_", with: " "), chevron: false)
                    .accessibilityIdentifier("mac-relay")
            }
            ForEach(notices, id: \.self) { BoardEmptyRow(text: $0) }
            if full && !model.legacyAgents.isEmpty {
                BoardRow(symbol: "arrow.right.circle", title: "Move Coconut to This App",
                         detail: "Runs from the earlier LaunchAgent")
                    .boardButton("mac-move") { Task { await model.moveToApp() } }
                    .disabled(model.activity != nil || !installed)
            } else if full && !installed {
                BoardRow(symbol: "arrow.down.circle", title: "Set Up Coconut")
                    .boardButton("mac-set-up") { Task { await model.setUp() } }
                    .disabled(model.activity != nil)
            }
            if model.needsApproval {
                BoardRow(symbol: "checkmark.shield", title: "Allow Coconut in Login Items…")
                    .boardButton("mac-login-items") { model.openLoginItemsSettings() }
            }
            if full {
                BoardRow(symbol: "iphone", title: "Pair iPhone…")
                    .boardButton("mac-pair-iphone") {
                        openWindow(id: "pair")
                        NSApp.activate(ignoringOtherApps: true)
                    }
                    .disabled(!installed)
            }
            MacSettingToggle(symbol: "power", title: "Start at Login", identifier: "mac-start-at-login",
                             isOn: Binding(get: { model.startAtLogin }, set: { model.setStartAtLogin($0) }))
                .disabled(!model.legacyAgents.isEmpty)
            BoardRow(symbol: "doc.text", title: "Open Logs").boardButton("mac-logs") { model.openLogs() }
        }
        BoardSection("Updates") {
            BoardRow(symbol: "info.circle", title: "Coconut", value: model.version, chevron: false)
                .accessibilityIdentifier("mac-version")
            if let result = updater.lastResult, result.outcome == .failed {
                BoardEmptyRow(text: "Last update error: \(result.message ?? "unknown")")
            }
            BoardRow(symbol: "arrow.triangle.2.circlepath", title: "Check for Updates…")
                .boardButton("mac-check-updates") { updater.checkForUpdates() }
                .disabled(!updater.canCheckForUpdates)
            MacSettingToggle(symbol: "clock.arrow.circlepath", title: "Automatic Updates", identifier: "mac-automatic-updates",
                             isOn: Binding(get: { updater.automaticUpdates }, set: { updater.setAutomaticUpdates($0) }))
        }
    }

    static func describe(_ service: Status.Service) -> String {
        switch service {
        case .notInstalled: return "not installed"
        case .stopped: return "stopped"
        case .starting: return "starting"
        case .running: return "running"
        }
    }

    static func describe(_ status: SMAppService.Status) -> String {
        switch status {
        case .enabled: return "on"
        case .requiresApproval: return "waits for approval"
        case .notRegistered: return "off"
        case .notFound: return "not found"
        @unknown default: return "unknown"
        }
    }
}

struct MacSettingToggle: View {
    let symbol: String
    let title: String
    let identifier: String
    @Binding var isOn: Bool

    var body: some View {
        HStack(spacing: BoardStyle.Space.m) {
            Image(systemName: symbol).font(.callout).foregroundStyle(.secondary).frame(width: 20)
            Text(title).lineLimit(1)
            Spacer(minLength: BoardStyle.Space.s)
            Toggle(title, isOn: $isOn).labelsHidden().toggleStyle(.switch).controlSize(.small)
                .accessibilityIdentifier(identifier)
        }
        .padding(.horizontal, BoardStyle.Space.m).padding(.vertical, BoardStyle.Space.m)
        .frame(minHeight: 40)
    }
}

struct MacSettingsSheet: View {
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NavigationStack {
            BoardPage { MacAppSettings() }
                .navigationTitle("Settings")
                .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Done") { dismiss() } } }
        }
        .frame(width: 520, height: 560)
    }
}

struct UpdateCommand: View {
    @ObservedObject var updater: Updater

    var body: some View {
        Button("Check for Updates…") { updater.checkForUpdates() }
            .disabled(!updater.canCheckForUpdates)
    }
}

@MainActor
final class Watcher<Value: Equatable> {
    private let read: () -> Value
    private let change: (Value?, Value) -> Void
    private var last: Value?

    init(_ read: @escaping () -> Value, change: @escaping (Value?, Value) -> Void) {
        self.read = read
        self.change = change
        step()
    }

    private func step() {
        let value = withObservationTracking(read) { [weak self] in
            Task { @MainActor in self?.step() }
        }
        guard value != last else { return }
        let before = last
        last = value
        change(before, value)
    }
}
