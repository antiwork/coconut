import AppKit
import CoconutKit
import SwiftUI

/// The setup window: one column with the three steps of the set-up, and the state of Coconut when the set-up is
/// complete. The current step is open, a step that is done shows one line, and a later step waits.
struct SetupView: View {
    @Bindable var model: SetupModel

    static let width: CGFloat = 540

    var body: some View {
        VStack(alignment: .leading, spacing: 20) {
            header
            if model.step == .done {
                DoneView(model: model)
            } else {
                VStack(spacing: 10) {
                    StepCard(number: 1, title: "Install Coconut", summary: installSummary, state: state(of: .install)) {
                        InstallStep(model: model)
                    }
                    StepCard(number: 2, title: "Your space", summary: spaceSummary, state: state(of: .space)) {
                        SpaceStep(model: model)
                    }
                    StepCard(number: 3, title: "Pair your iPhone", summary: phoneSummary, state: state(of: .phone)) {
                        PhoneStep(model: model)
                    }
                }
            }
            if model.isPreview {
                Text("Preview. Nothing here changes the Coconut of this Mac.")
                    .font(.caption)
                    .foregroundStyle(.tertiary)
                    .frame(maxWidth: .infinity, alignment: .center)
            }
        }
        .padding(.horizontal, 28)
        .padding(.top, 8)
        .padding(.bottom, 24)
        .frame(width: Self.width)
        .fixedSize(horizontal: false, vertical: true)
        .background(Color(nsColor: .windowBackgroundColor).ignoresSafeArea())
        .onAppear { model.appear() }
    }

    private var header: some View {
        HStack(spacing: 14) {
            Image(nsImage: NSApp.applicationIconImage)
                .resizable()
                .frame(width: 52, height: 52)
            VStack(alignment: .leading, spacing: 2) {
                Text(model.step == .done ? "Coconut is set up" : "Set up Coconut")
                    .font(.system(size: 22, weight: .semibold))
                Text(model.step == .done ? "It runs in the background on this Mac."
                     : "Three steps: this Mac, your space, your iPhone.")
                    .font(.callout)
                    .foregroundStyle(.secondary)
            }
        }
    }

    private func state(of step: SetupStatus.Step) -> StepState {
        let order: [SetupStatus.Step] = [.install, .space, .phone, .done]
        let current = order.firstIndex(of: model.step) ?? 0, own = order.firstIndex(of: step) ?? 0
        // The steps before an open step are done: a person who pairs one more iPhone has a space.
        return own == current ? .current : own < current ? .done : .later
    }

    private var installSummary: String { "Coconut runs on this Mac." }

    private var spaceSummary: String {
        guard let status = model.status, let space = status.space else { return "" }
        return status.agent.map { "\(space), with the agent \($0)." } ?? space
    }

    private var phoneSummary: String { "" }
}

/// One step of the list: a number or a check, a title, and the content of the step while it is the current one.
enum StepState { case done, current, later }

struct StepCard<Content: View>: View {
    let number: Int
    let title: String
    let summary: String
    let state: StepState
    @ViewBuilder let content: Content

    var body: some View {
        HStack(alignment: .top, spacing: 12) {
            badge
            VStack(alignment: .leading, spacing: 4) {
                Text(title)
                    .font(.headline)
                    .foregroundStyle(state == .later ? .secondary : .primary)
                    .frame(minHeight: 24)
                if state == .done, !summary.isEmpty {
                    Text(summary)
                        .font(.callout)
                        .foregroundStyle(.secondary)
                }
                if state == .current {
                    content.padding(.top, 6)
                }
            }
            Spacer(minLength: 0)
        }
        .padding(16)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background {
            RoundedRectangle(cornerRadius: 12, style: .continuous)
                .fill(state == .current ? Color(nsColor: .controlBackgroundColor) : Color.clear)
        }
        .overlay {
            RoundedRectangle(cornerRadius: 12, style: .continuous)
                .strokeBorder(Color(nsColor: .separatorColor).opacity(state == .current ? 1 : 0.6))
        }
    }

    @ViewBuilder private var badge: some View {
        switch state {
        case .done:
            Image(systemName: "checkmark.circle.fill")
                .font(.system(size: 22))
                .foregroundStyle(.green)
                .frame(width: 24, height: 24)
        case .current, .later:
            Text("\(number)")
                .font(.system(size: 13, weight: .semibold, design: .rounded))
                .foregroundStyle(state == .current ? Color.white : Color.secondary)
                .frame(width: 24, height: 24)
                .background(Circle().fill(state == .current ? Color.accentColor : Color.secondary.opacity(0.18)))
        }
    }
}

/// The sign of a phase: a ring, a spinner, a check or a warning.
struct PhaseIcon: View {
    let phase: Phase

    var body: some View {
        Group {
            switch phase {
            case .waiting:
                Image(systemName: "circle").foregroundStyle(.tertiary)
            case .working:
                ProgressView().controlSize(.small)
            case .done:
                Image(systemName: "checkmark.circle.fill").foregroundStyle(.green)
            case .failed:
                Image(systemName: "exclamationmark.triangle.fill").foregroundStyle(.orange)
            }
        }
        .font(.system(size: 15))
        .frame(width: 18, height: 18)
    }
}

struct InstallStep: View {
    let model: SetupModel

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text("Coconut runs in the background on this Mac, so your agent can work while the Mac is on.")
                .font(.callout)
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
            VStack(alignment: .leading, spacing: 10) {
                ForEach(model.rows) { row in
                    HStack(alignment: .top, spacing: 8) {
                        PhaseIcon(phase: row.phase).padding(.top, 1)
                        VStack(alignment: .leading, spacing: 3) {
                            Text(row.title).font(.body.weight(.medium))
                            Text(row.detail)
                                .font(.callout)
                                .foregroundStyle(.secondary)
                                .fixedSize(horizontal: false, vertical: true)
                            if !row.technical.isEmpty {
                                Text(row.technical)
                                    .font(.caption)
                                    .foregroundStyle(.tertiary)
                                    .textSelection(.enabled)
                                    .fixedSize(horizontal: false, vertical: true)
                            }
                            if !row.actions.isEmpty {
                                HStack(spacing: 8) {
                                    ForEach(row.actions, id: \.self) { action in
                                        Button(action.rawValue) { model.act(action) }
                                    }
                                }
                                .padding(.top, 3)
                            }
                        }
                    }
                }
            }
            if model.installOffered {
                Button(model.installed ? "Start Coconut" : "Install Coconut") { model.startInstall() }
                    .buttonStyle(.borderedProminent)
                    .controlSize(.large)
                    .keyboardShortcut(.defaultAction)
            }
        }
    }
}

struct SpaceStep: View {
    @Bindable var model: SetupModel

    var body: some View {
        if let joining = model.joining {
            HStack(spacing: 8) {
                ProgressView().controlSize(.small)
                Text("This Mac is joining the space \(joining). This window goes on by itself.")
                    .font(.callout)
                    .fixedSize(horizontal: false, vertical: true)
            }
        } else if model.chatOff {
            chat
        } else {
            form
        }
    }

    /// The set-up of this window used an agent again that has its chat off, for example after a set-up that stopped.
    private var chat: some View {
        VStack(alignment: .leading, spacing: 14) {
            ChatOff(model: model)
            Button("Leave It Off") { model.leaveChatOff() }
                .controlSize(.large)
                .disabled(model.chatPhase == .working)
        }
    }

    private var form: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text("Coconut makes a new space for you. A space has its members, one agent and one folder. You can invite other members later.")
                .font(.callout)
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
            Grid(alignment: .leadingFirstTextBaseline, horizontalSpacing: 10, verticalSpacing: 10) {
                field("Your name", text: $model.names.you)
                field("Name of the space", text: $model.names.space)
                    .onChange(of: model.names.space) { model.spaceNameChanged() }
                field("Name of the agent", text: $model.names.agent)
                GridRow {
                    Text("Folder of the agent").gridColumnAlignment(.trailing)
                    HStack(spacing: 8) {
                        Text(SetupModel.short(model.names.folder))
                            .foregroundStyle(.secondary)
                            .lineLimit(1)
                            .truncationMode(.middle)
                            .layoutPriority(1)
                            .help(model.names.folder)
                        Spacer(minLength: 0)
                        Button("Change\u{2026}") { model.chooseFolder() }
                            .controlSize(.small)
                            .fixedSize()
                    }
                }
            }
            .disabled(model.spacePhase == .working)
            if model.spacePhase == .failed {
                Notice(phase: .failed, text: model.spaceLine)
            }
            HStack(spacing: 10) {
                Button(model.spacePhase == .failed ? "Try Again" : "Create Space") { model.createSpace() }
                    .buttonStyle(.borderedProminent)
                    .controlSize(.large)
                    .keyboardShortcut(.defaultAction)
                    .disabled(model.spacePhase == .working)
                if model.ownSpace, model.spacePhase != .working {
                    Button("Not Now") { model.cancelOwnSpace() }
                        .controlSize(.large)
                }
                if model.spacePhase == .working {
                    ProgressView().controlSize(.small)
                    Text(model.spaceLine).font(.callout).foregroundStyle(.secondary)
                }
            }
        }
    }

    private func field(_ label: String, text: Binding<String>) -> some View {
        GridRow {
            Text(label).gridColumnAlignment(.trailing)
            TextField(label, text: text)
                .textFieldStyle(.roundedBorder)
                .labelsHidden()
        }
    }
}

/// The chat of the agent of this Mac is off: what turning it on does, and the button. Off is a choice, so the button is
/// a plain one.
struct ChatOff: View {
    let model: SetupModel

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("The agent\u{2019}s chat is off").font(.body.weight(.semibold))
            Text("When you turn it on, each member of its spaces who names \(model.status?.agent ?? "the agent") in a "
                 + "chat drives the agent and its tools on this Mac.")
                .font(.callout)
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
            if model.chatPhase == .failed {
                Notice(phase: .failed, text: model.chatLine)
            }
            HStack(spacing: 10) {
                Button(model.chatPhase == .failed ? "Try Again" : "Turn On") { model.turnChatOn() }
                    .disabled(model.chatPhase == .working)
                if model.chatPhase == .working { ProgressView().controlSize(.small) }
            }
        }
    }
}

/// A line with the sign of its phase, for a failure or a wait.
struct Notice: View {
    let phase: Phase
    let text: String

    var body: some View {
        HStack(alignment: .top, spacing: 8) {
            PhaseIcon(phase: phase).padding(.top, 1)
            Text(text)
                .font(.callout)
                .fixedSize(horizontal: false, vertical: true)
        }
    }
}

struct PhoneStep: View {
    let model: SetupModel

    var body: some View {
        switch model.phone {
        case .getApp:
            code(SetupModel.iPhoneApp, side: 150, title: "First, get Coconut on your iPhone",
                 text: "Point the camera of your iPhone at this code. It opens TestFlight, where you install Coconut.",
                 link: SetupModel.iPhoneApp) {
                Button("I Have the App") { model.startPairing() }
                    .buttonStyle(.borderedProminent)
                    .controlSize(.large)
                    .keyboardShortcut(.defaultAction)
            }
        case .working(let text):
            Notice(phase: .working, text: text).padding(.vertical, 6)
        case .link(let link, let expires):
            code(link, side: 210, title: "Point the camera of your iPhone at this code",
                 text: "Coconut opens on the iPhone and pairs by itself.", link: link) {
                VStack(alignment: .leading, spacing: 8) {
                    TimelineView(.periodic(from: .now, by: 15)) { moment in
                        let minutes = max(1, Int(expires.timeIntervalSince(moment.date) / 60))
                        Text("The code works once, for \(minutes) more \(minutes == 1 ? "minute" : "minutes"). "
                             + "Coconut shows a new code when it ends.")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    Notice(phase: .working, text: "Waiting for your iPhone.")
                }
            }
        case .paired:
            HStack(spacing: 10) {
                Image(systemName: "checkmark.circle.fill")
                    .font(.system(size: 30))
                    .foregroundStyle(.green)
                Text("Your iPhone is paired with this Mac.").font(.title3.weight(.medium))
            }
            .padding(.vertical, 10)
        case .failed(let text):
            VStack(alignment: .leading, spacing: 12) {
                Notice(phase: .failed, text: text)
                Button("Try Again") { model.startPairing() }
                    .buttonStyle(.borderedProminent)
                    .controlSize(.large)
            }
        }
    }

    /// A QR code with its words beside it: the title, what to do, the link with a button that copies it, and `more`.
    private func code<More: View>(_ content: String, side: CGFloat, title: String, text: String, link: String,
                                  @ViewBuilder more: () -> More) -> some View {
        HStack(alignment: .top, spacing: 18) {
            QRView(text: content)
                .frame(width: side, height: side)
            VStack(alignment: .leading, spacing: 10) {
                Text(title)
                    .font(.body.weight(.semibold))
                    .fixedSize(horizontal: false, vertical: true)
                Text(text)
                    .font(.callout)
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
                HStack(spacing: 8) {
                    Text(link)
                        .font(.system(.caption, design: .monospaced))
                        .foregroundStyle(.secondary)
                        .lineLimit(1)
                        .truncationMode(.middle)
                        .textSelection(.enabled)
                    Button("Copy Link") {
                        NSPasteboard.general.clearContents()
                        NSPasteboard.general.setString(link, forType: .string)
                    }
                    .controlSize(.small)
                }
                more()
            }
        }
    }
}

/// A QR code: black on a white tile, in light and dark, with the quiet zone that a camera needs.
struct QRView: View {
    let text: String

    var body: some View {
        Canvas { context, size in
            guard let code = PairingQR(text) else { return }
            let quiet = 2.0, count = Double(code.modules.count) + 2 * quiet
            let module = min(size.width, size.height) / count
            for (y, row) in code.modules.enumerated() {
                for (x, dark) in row.enumerated() where dark {
                    // A hair wider than a module, so no line shows between two modules.
                    let rect = CGRect(x: (Double(x) + quiet) * module, y: (Double(y) + quiet) * module,
                                      width: module + 0.3, height: module + 0.3)
                    context.fill(Path(rect), with: .color(.black))
                }
            }
        }
        .background(RoundedRectangle(cornerRadius: 10, style: .continuous).fill(Color.white))
        .overlay(RoundedRectangle(cornerRadius: 10, style: .continuous).strokeBorder(Color.black.opacity(0.1)))
        .accessibilityLabel("QR code")
    }
}

/// The window after the set-up: what is set up, one more iPhone, and what is not there yet.
struct DoneView: View {
    let model: SetupModel

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            VStack(spacing: 0) {
                row("person.2.fill", "Space", spaceLine, done: true) { EmptyView() }
                Divider().padding(.leading, 46)
                row("sparkles", "Agent", agentLine,
                    done: model.status?.agent != nil || model.status?.otherAgent != nil) {
                    // A choice for a Mac in a space with no agent. A space whose agent runs on another Mac has its agent.
                    if model.status?.agent == nil, model.status?.otherAgent == nil {
                        Button("Create Your Own Space") { model.makeOwnSpace() }
                    }
                }
                Divider().padding(.leading, 46)
                row("iphone", "iPhone", phoneLine, done: paired > 0) {
                    Button(paired > 0 ? "Pair Another iPhone" : "Pair an iPhone") { model.pairAnother() }
                }
            }
            .background(RoundedRectangle(cornerRadius: 12, style: .continuous).fill(Color(nsColor: .controlBackgroundColor)))
            .overlay(RoundedRectangle(cornerRadius: 12, style: .continuous).strokeBorder(Color(nsColor: .separatorColor)))

            if model.status?.agent != nil, model.status?.chat == false {
                ChatOff(model: model)
                    .padding(14)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .background(RoundedRectangle(cornerRadius: 12, style: .continuous)
                        .fill(Color(nsColor: .controlBackgroundColor)))
                    .overlay(RoundedRectangle(cornerRadius: 12, style: .continuous)
                        .strokeBorder(Color(nsColor: .separatorColor)))
            }

            // Only true while no agent runner takes the messages of the agent.
            if model.status?.agent != nil, model.status?.agentRunner != true {
            HStack(alignment: .top, spacing: 10) {
                Image(systemName: "info.circle.fill")
                    .font(.system(size: 16))
                    .foregroundStyle(.orange)
                    .padding(.top, 1)
                VStack(alignment: .leading, spacing: 3) {
                    Text("No one answers your chats yet").font(.body.weight(.semibold))
                    Text("Nothing on this Mac answers your agent\u{2019}s chats right now. A chat that you write on "
                         + "your iPhone gets no answer.")
                        .font(.callout)
                        .foregroundStyle(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            .padding(14)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(RoundedRectangle(cornerRadius: 12, style: .continuous).fill(Color.orange.opacity(0.1)))
            }

            HStack(alignment: .top, spacing: 12) {
                Image(systemName: "terminal")
                    .font(.system(size: 17))
                    .frame(width: 22)
                    .padding(.top, 2)
                VStack(alignment: .leading, spacing: 3) {
                    HStack(spacing: 8) {
                        Text("Finish the set-up with Claude Code").font(.body.weight(.medium))
                        Text("Coming next")
                            .font(.caption2.weight(.semibold))
                            .padding(.horizontal, 7)
                            .padding(.vertical, 2)
                            .background(Capsule().fill(Color.secondary.opacity(0.18)))
                    }
                    Text("Claude Code sets up your agent\u{2019}s skills and GitHub on this Mac.")
                        .font(.callout)
                        .fixedSize(horizontal: false, vertical: true)
                    Text((model.claudeFound ? ClaudeCode.found : ClaudeCode.missing) + ".")
                        .font(.caption)
                }
                Spacer(minLength: 0)
                Button("Start") {}
                    .disabled(true)
            }
            .foregroundStyle(.secondary)
            .padding(14)
            .overlay(RoundedRectangle(cornerRadius: 12, style: .continuous)
                .strokeBorder(Color(nsColor: .separatorColor), style: StrokeStyle(lineWidth: 1, dash: [4, 3])))

            Text("You can close this window. Coconut keeps running. To see this window again, open Coconut.")
                .font(.caption)
                .foregroundStyle(.secondary)
                .frame(maxWidth: .infinity, alignment: .center)
        }
    }

    private var paired: Int { model.status?.pairedPhones ?? 0 }

    private var spaceLine: String {
        guard let status = model.status, let space = status.space else { return "" }
        return status.admin ? space : "\(space). This Mac is a member of it."
    }

    private var agentLine: String {
        guard let status = model.status, let agent = status.agent else {
            return model.status?.otherAgent.map {
                "\($0), on the Mac of \(model.status?.otherAgentMember ?? "another member")" } ?? "None on this Mac"
        }
        return status.agentFolder.map { "\(agent), in \(SetupModel.short($0))" } ?? agent
    }

    private var phoneLine: String {
        paired == 0 ? "No iPhone is paired with this Mac"
            : paired == 1 ? "1 iPhone is paired with this Mac" : "\(paired) iPhones are paired with this Mac"
    }

    private func row<Trailing: View>(_ symbol: String, _ title: String, _ text: String, done: Bool,
                                     @ViewBuilder trailing: () -> Trailing) -> some View {
        HStack(spacing: 12) {
            Image(systemName: symbol)
                .font(.system(size: 15))
                .foregroundStyle(Color.accentColor)
                .frame(width: 22)
            VStack(alignment: .leading, spacing: 1) {
                Text(title).font(.caption).foregroundStyle(.secondary)
                Text(text)
                    .lineLimit(1)
                    .truncationMode(.middle)
            }
            Spacer(minLength: 8)
            trailing()
            Image(systemName: done ? "checkmark.circle.fill" : "circle")
                .foregroundStyle(done ? AnyShapeStyle(.green) : AnyShapeStyle(.tertiary))
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 10)
    }
}
