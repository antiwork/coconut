import SwiftUI
#if os(iOS)
import UIKit

// Hold to ask (the person, 2026-12-01: "Should be able to tap and hold anywhere which pops up new message box and lets
// me start typing. It also ideally captures a screenshot and where I tapped so that it can be fed to the agent to react
// to."). A hold of one finger anywhere in the iPhone app takes a screenshot of the screen with a ring where the finger
// is, and opens the message box over the screen with the screenshot in it and the keyboard up. The person asks about a
// Gumroad issue, a number of a dashboard, or a part of Coconut to change. Send starts a new agent of the project of the
// chip, as the box above the tabs does: the words, the screenshot, a close-up of the ring, and under the words a quote
// that names the page and what the ring marks. The chat stays closed, and the box goes.
//
// A hold that a place already has wins, so nothing that a hold did before changes: the deck of a chat row, the menu of
// a message, every context menu, the loupe of a text field, the tab bar. A hold on a button or a link opens the box and
// cancels its tap. A hold on a chart keeps the selection of the chart, so the screenshot shows the value of that day.
// The Mac has no hold: a long click there stays a click.

/// Puts the hold on the window of the app. CoconutHome wears it, with the tab that shows, whose box gives the project
/// that the box of the hold starts with.
struct HoldToAsk: ViewModifier {
    let place: NewChatPlace

    func body(content: Content) -> some View {
        content.background(HoldToAskAnchor(place: place).accessibilityHidden(true))
    }
}

/// A view without a size or touches, which hands the window to the hold when it joins one.
private struct HoldToAskAnchor: UIViewRepresentable {
    @Environment(AppStore.self) private var store
    @Environment(\.errorSheets) private var sheets
    let place: NewChatPlace

    func makeUIView(context: Context) -> Anchor { Anchor() }

    func updateUIView(_ view: Anchor, context: Context) {
        view.hold.store = store
        view.hold.sheets = sheets
        view.hold.place = place
    }

    final class Anchor: UIView {
        let hold = WindowHold()

        override init(frame: CGRect) {
            super.init(frame: frame)
            isUserInteractionEnabled = false
            isAccessibilityElement = false
        }

        required init?(coder: NSCoder) { nil }

        override func didMoveToWindow() {
            super.didMoveToWindow()
            hold.attach(to: window)
        }
    }
}

/// The hold of one window: a long press on the whole window that waits for the holds of the places under the finger.
@MainActor
final class WindowHold: NSObject, UIGestureRecognizerDelegate {
    weak var store: AppStore?
    var sheets: ErrorSheets?
    var place = NewChatPlace.chats
    /// Half a second, as a long press of the system. The holds of the app (the deck of a chat row at 0.4 s, the menu
    /// of a message at 0.45 s) and the context menus come first.
    static let duration: TimeInterval = 0.5
    private weak var window: UIWindow?
    private lazy var recognizer: UILongPressGestureRecognizer = {
        let recognizer = UILongPressGestureRecognizer(target: self, action: #selector(held(_:)))
        recognizer.minimumPressDuration = Self.duration
        // A tap anywhere ends at once, as before: the hold never holds back the end of a touch.
        recognizer.delaysTouchesEnded = false
        recognizer.delegate = self
        return recognizer
    }()
    /// The press of a button or of a chart that runs beside the hold during this touch.
    private var beside: [WeakGesture] = []
    /// The box that shows. A hold inside it does nothing.
    private weak var shown: UIViewController?

    private struct WeakGesture {
        weak var gesture: UIGestureRecognizer?
    }

    func attach(to window: UIWindow?) {
        guard window !== self.window else { return }
        self.window?.removeGestureRecognizer(recognizer)
        self.window = window
        window?.addGestureRecognizer(recognizer)
    }

    @objc private func held(_ recognizer: UILongPressGestureRecognizer) {
        guard recognizer.state == .began, let window, store != nil else { return }
        // The press of a button or a link under the finger ends here, so its tap does not run when the finger lifts.
        var pressed = false
        for gesture in beside.compactMap(\.gesture) where Self.isPress(gesture) {
            gesture.isEnabled = false
            gesture.isEnabled = true
            pressed = true
        }
        beside = []
        let point = recognizer.location(in: window)
        // A light tap at once, as for the deck of the chats.
        UIImpactFeedbackGenerator(style: .light).impactOccurred()
        // The screenshot waits until a button that the hold released is drawn as released, so it does not look dimmed.
        Task { [weak self] in
            if pressed { try? await Task.sleep(for: .milliseconds(80)) }
            guard let self, let store = self.store, self.shown == nil, let window = self.window else { return }
            let capture = HoldCapture.take(in: window, at: point, place: self.place, settled: pressed)
            self.present(capture, in: window, store: store)
        }
    }

    /// Shows the box as a sheet over the screen, over an open sheet too, as high as what it holds.
    private func present(_ capture: HoldCapture, in window: UIWindow, store: AppStore) {
        guard var top = window.rootViewController else { return }
        while let next = top.presentedViewController, !next.isBeingDismissed { top = next }
        let height = SheetHeight()
        let host = UIHostingController<AnyView>(rootView: AnyView(EmptyView()))
        host.rootView = AnyView(
            HoldAskBox(capture: capture, close: { [weak host] in host?.dismiss(animated: true) },
                       resize: { [weak host] value in
                           guard let sheet = host?.sheetPresentationController, abs(value - height.value) > 0.5 else { return }
                           height.value = value
                           sheet.animateChanges { sheet.invalidateDetents() }
                       })
                .sheetShowsError()
                .environment(\.errorSheets, sheets)
                .environment(store)
                // Controls take the coconut brown of the app, never black (BoardStyle.control).
                .tint(BoardStyle.control))
        if let sheet = host.sheetPresentationController {
            sheet.detents = [.custom(identifier: Self.detent) { context in min(height.value, context.maximumDetentValue) }]
            sheet.prefersGrabberVisible = true
        }
        top.present(host, animated: true)
        shown = host
    }

    private static let detent = UISheetPresentationController.Detent.Identifier("hold-to-ask")

    /// The height of the sheet, which the box gives as it grows with its text.
    private final class SheetHeight {
        var value: CGFloat = 210
    }

    // MARK: UIGestureRecognizerDelegate

    func gestureRecognizer(_ gestureRecognizer: UIGestureRecognizer, shouldReceive touch: UITouch) -> Bool {
        if gestureRecognizer.state == .possible { beside = [] }
        // Nothing to ask before the Mac sends a project (ChatProject.choices), and no second box over the box.
        return shown == nil && store?.bots.contains { !$0.archived && ($0.isProject || ($0.coconut && !$0.isChat)) } == true
    }

    /// The hold of a place comes first: a long press of UIKit (the loupe of a text field, a drag of a row) wins, and a
    /// hold of SwiftUI or a context menu wins because it takes the touch before half a second.
    func gestureRecognizer(_ gestureRecognizer: UIGestureRecognizer,
                           shouldRequireFailureOf other: UIGestureRecognizer) -> Bool {
        other is UILongPressGestureRecognizer
    }

    /// A button and a chart take the touch as it starts, which would stop the hold. The hold runs beside them, then
    /// cancels the tap of the button (held). The names are those of iOS 26: under other names a hold on a button or a
    /// chart does what it did before.
    func gestureRecognizer(_ gestureRecognizer: UIGestureRecognizer,
                           shouldRecognizeSimultaneouslyWith other: UIGestureRecognizer) -> Bool {
        guard Self.isPress(other) || Self.isChart(other) else { return false }
        beside.append(WeakGesture(gesture: other))
        return true
    }

    /// The press of a SwiftUI button or link, such as a tile of Grow or a row of Support.
    private static func isPress(_ gesture: UIGestureRecognizer) -> Bool {
        String(describing: type(of: gesture)) == "UIKitResponderGestureRecognizer"
            && (gesture.name ?? "").hasPrefix("Button<")
    }

    /// The selection of a chart (chartXSelection), which shows the value under the finger.
    private static func isChart(_ gesture: UIGestureRecognizer) -> Bool {
        String(describing: type(of: gesture)) == "ChartDragGestureRecognizer"
    }
}

/// What a hold took: the screenshot with its ring, a close-up of the ring, the place of the ring for the chip of the
/// box, and the words that name the page and what the finger held.
@MainActor
struct HoldCapture {
    /// The screenshot as a PNG, at two pixels a point: a model reads its text, and it goes to the Mac quickly.
    let image: Data
    /// The ring in a band of the screenshot as wide as the screen, which goes last: a chat shows a tall screenshot as a
    /// tile that crops it to its middle, where the ring may not be (Tastelint on #635), and the row of the person's own
    /// photos opens at its last tile (MessagePhotoRow), which shows the close-up whole.
    let closeUp: Data
    /// The ring and what is around it, for the chip of the box.
    let preview: UIImage?
    /// "Screenshot 10.42.05.png", as a pasted image is named.
    let name: String
    /// "Close-up 10.42.05.png".
    let closeUpName: String
    /// The title of the page, or the name of its tab.
    let page: String
    /// What the finger held, as VoiceOver reads it: "GMV, $48,210", or a bar of a chart. Nil over an empty place.
    let element: String?
    /// The accessibility identifier of what the finger held, which names it in the code of the app.
    let identifier: String?
    /// The tab, whose box gives the project.
    let place: NewChatPlace

    /// The side of the square around the ring that the chip shows, in points.
    static let previewSide: CGFloat = 132
    /// The close-up has the shape of a photo tile of a row with others in a chat (MessagePhotoRow: 236 by 180), so the
    /// chat shows it whole.
    static let closeUpRatio: CGFloat = 180 / 236
    /// The ring is as wide as a fingertip.
    static let ringDiameter: CGFloat = 44

    /// `settled` draws the screen after its pending changes, such as a press that the hold released.
    static func take(in window: UIWindow, at point: CGPoint, place: NewChatPlace, settled: Bool = false) -> HoldCapture {
        let (element, identifier) = Self.element(at: point, in: window)
        let page = Self.page(in: window)
        let traits = window.traitCollection
        let format = UIGraphicsImageRendererFormat(for: traits)
        format.scale = 2
        format.opaque = true
        // Eight bits a color, as a screenshot: the wide range of the display doubles the bytes for no visible change.
        format.preferredRange = .standard
        let marked = UIGraphicsImageRenderer(bounds: window.bounds, format: format).image { _ in
            window.drawHierarchy(in: window.bounds, afterScreenUpdates: settled)
            let ring = CGRect(x: point.x - ringDiameter / 2, y: point.y - ringDiameter / 2,
                              width: ringDiameter, height: ringDiameter)
            // A rim of the page around the ring keeps it clear on any color under it.
            let rim = UIBezierPath(ovalIn: ring)
            rim.lineWidth = 7
            UIColor(BoardStyle.paper).resolvedColor(with: traits).withAlphaComponent(0.9).setStroke()
            rim.stroke()
            let line = UIBezierPath(ovalIn: ring)
            line.lineWidth = 3
            UIColor(BoardStyle.control).resolvedColor(with: traits).setStroke()
            line.stroke()
        }
        let width = marked.size.width
        let band = crop(marked, around: point, size: CGSize(width: width, height: (width * closeUpRatio).rounded()))
        let time = Date.now
        return HoldCapture(image: marked.pngData() ?? Data(), closeUp: band?.pngData() ?? Data(),
                           preview: crop(marked, around: point, size: CGSize(width: previewSide, height: previewSide)),
                           name: PastedAttachment.timedName("Screenshot", at: time, ext: "png"),
                           closeUpName: PastedAttachment.timedName("Close-up", at: time, ext: "png"), page: page,
                           element: element, identifier: identifier, place: place)
    }

    /// The line under the words of the person: the page, and what the ring marks. The Coconut agent also gets the
    /// accessibility identifier, which it finds in the code of the app when the person asks for a change there.
    func note(identifier shows: Bool) -> String {
        var marked = element.map { "“" + $0 + "”" } ?? "where I held"
        if shows, let identifier { marked += " (" + identifier + ")" }
        return "Screenshot of " + page + " in Coconut, with a close-up. The ring marks " + marked + "."
    }

    /// The message: the words of the person, then the line as a quote, which the bubble shows in the gray of a quote, so
    /// it does not read as typed words (Tastelint on #635). Without words the line is the message.
    func message(_ words: String, identifier shows: Bool) -> String {
        words.isEmpty ? note(identifier: shows) : words + "\n\n> " + note(identifier: shows)
    }

    /// The part of the screenshot of `size` around the ring, inside the screen.
    private static func crop(_ image: UIImage, around point: CGPoint, size: CGSize) -> UIImage? {
        guard let picture = image.cgImage else { return nil }
        let width = min(size.width, image.size.width), height = min(size.height, image.size.height)
        let x = min(max(point.x - width / 2, 0), image.size.width - width)
        let y = min(max(point.y - height / 2, 0), image.size.height - height)
        let scale = image.scale
        let pixels = CGRect(x: x * scale, y: y * scale, width: width * scale, height: height * scale).integral
        guard let part = picture.cropping(to: pixels) else { return nil }
        return UIImage(cgImage: part, scale: scale, orientation: .up)
    }

    /// What VoiceOver reads under the finger, its label and its value, and its accessibility identifier.
    private static func element(at point: CGPoint, in window: UIWindow) -> (String?, String?) {
        guard let hit = window.accessibilityHitTest(point, event: nil) as? NSObject else { return (nil, nil) }
        var words: [String] = []
        for part in [hit.accessibilityLabel, hit.accessibilityValue] {
            let part = (part ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
            if !part.isEmpty && !words.contains(part) { words.append(part) }
        }
        let label = words.joined(separator: ", ")
        // A SwiftUI element is no UIAccessibilityIdentification, but it answers the selector.
        let selector = NSSelectorFromString("accessibilityIdentifier")
        let identifier = hit.responds(to: selector) ? hit.perform(selector)?.takeUnretainedValue() as? String : nil
        return (label.isEmpty ? nil : label.count > 120 ? String(label.prefix(119)) + "…" : label, codeName(identifier))
    }

    /// The identifier as the code writes it, without the IDs of the data that a row adds to it:
    /// "chat-section-project-<uuid>" is "chat-section-project", and "risk-review-8155930716101" is "risk-review".
    static func codeName(_ identifier: String?) -> String? {
        guard var name = identifier else { return nil }
        let hex = "[0-9A-Fa-f]"
        name = name.replacingOccurrences(of: hex + "{8}-" + hex + "{4}-" + hex + "{4}-" + hex + "{4}-" + hex + "{12}",
                                         with: "", options: .regularExpression)
        name = name.replacingOccurrences(of: "[0-9]{5,}", with: "", options: .regularExpression)
        name = name.replacingOccurrences(of: "-{2,}", with: "-", options: .regularExpression)
        name = name.trimmingCharacters(in: CharacterSet(charactersIn: "-_ "))
        return name.isEmpty ? nil : name
    }

    /// The title of the page on the screen: the newest title of the stack of the tab or of the open sheet, else the name
    /// of the tab, whose root shows no title.
    private static func page(in window: UIWindow) -> String {
        var tab: String?
        var title: String?
        func walk(_ controller: UIViewController?, depth: Int) {
            guard let controller, depth < 16 else { return }
            if let text = controller.navigationItem.title, !text.isEmpty { title = text }
            if let tabs = controller as? UITabBarController {
                tab = tabs.selectedTab?.title ?? tabs.tabBar.selectedItem?.title
                walk(tabs.selectedViewController, depth: depth + 1)
            } else if let stack = controller as? UINavigationController {
                walk(stack.topViewController, depth: depth + 1)
            } else {
                for child in controller.children { walk(child, depth: depth + 1) }
            }
        }
        walk(window.rootViewController, depth: 0)
        var top = window.rootViewController
        while let next = top?.presentedViewController, !next.isBeingDismissed { top = next }
        if top !== window.rootViewController {
            title = nil
            walk(top, depth: 0)
        }
        return title ?? tab ?? "Coconut"
    }
}

/// The message box of a hold, in a sheet over the screen: the screenshot above the field, the keyboard up, the project
/// chip and Send, as the box above the tabs (NewChatBar). It sends only to a project, because a team agent such as
/// Gumclaw takes no file yet (TeamFileRules.offered).
private struct HoldAskBox: View {
    @Environment(AppStore.self) private var store
    @ShownError private var error
    let capture: HoldCapture
    let close: () -> Void
    /// The height that the box needs, for the sheet.
    let resize: (CGFloat) -> Void
    @State private var text = ""
    /// The project that the person chose in this box. Nil keeps the project of the tab.
    @State private var chosen: String?
    /// The screenshot goes with the message until the person takes it out.
    @State private var attached = true
    @State private var sending = false
    /// The microphone beside Send.
    @State private var dictation = Dictation()
    @FocusState private var focused: Bool

    var body: some View {
        // The projects of the box above the tabs, the one with the newest chat first, then the Coconut chat.
        let latest = AgentChats.activity(bots: store.bots, latest: store.chatSummaries.newestActivity)
        let projects = ChatProject.choices(in: store.bots, latest: latest)
        let project = project(in: projects)
        VStack(alignment: .leading, spacing: BoardStyle.Space.s) {
            if let error {
                ErrorBanner(message: error) { store.error = nil }
            }
            ComposerAttachmentChips(chips: attached ? [ComposerChip(id: "screenshot", title: capture.name,
                                                                     preview: capture.preview)] : []) { _ in
                attached = false
            }
            box(project, projects: projects)
        }
        .padding(.horizontal, BoardStyle.Space.l)
        .padding(.top, BoardStyle.Space.xl)
        .padding(.bottom, BoardStyle.Space.s)
        .frame(maxWidth: 760)
        .fixedSize(horizontal: false, vertical: true)
        .onGeometryChange(for: CGFloat.self) { $0.size.height } action: { resize($0) }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
        .modifier(DictationEnds(dictation: dictation, text: text))
        .onAppear { focused = true }
    }

    /// The project of the box: the choice of the person here, else the project of the box of the tab, else the project
    /// that the tab starts with (Gumroad on Grow, Support and Ship, whose box sends to Gumclaw), else the newest.
    private func project(in projects: [Bot]) -> Bot? {
        let tab = UserDefaults.standard.string(forKey: capture.place.choiceKey) ?? ""
        return projects.first { $0.id == chosen } ?? projects.first { $0.id == tab }
            ?? capture.place.startingProject(in: projects) ?? projects.first
    }

    private func box(_ project: Bot?, projects: [Bot]) -> some View {
        let shape = RoundedRectangle(cornerRadius: BoardStyle.Radius.large, style: .continuous)
        let typed = !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
        let canSend = project != nil && !sending && (typed || attached)
        return VStack(alignment: .leading, spacing: 0) {
            TextField("New agent", text: $text, axis: .vertical)
                .focused($focused)
                .modifier(ComposerFieldStyle(send: { if let project, canSend { send(to: project) } }, stacked: true))
                .padding(.horizontal, BoardStyle.Space.m)
                .disabled(project == nil)
                .accessibilityIdentifier("hold-ask-input")
            HStack(spacing: 0) {
                projectChip(project, projects: projects)
                Spacer(minLength: 0)
                ComposerDictationButton(dictation: dictation, text: $text)
                    .disabled(project == nil)
                ComposerSendButton(symbol: "arrow.up", enabled: canSend, label: "Send",
                                   action: { if let project { send(to: project) } }, identifier: "hold-ask-send",
                                   sending: sending)
            }
            .padding(.horizontal, BoardStyle.Space.xs)
        }
        .modifier(ComposerSurface(shape: shape))
        .modifier(ComposerGlassGroup())
    }

    @ViewBuilder
    private func projectChip(_ project: Bot?, projects: [Bot]) -> some View {
        if let project {
            Menu {
                Picker("Project", selection: Binding(get: { project.id }, set: { chosen = $0 })) {
                    ForEach(projects) { project in Text(project.name).tag(project.id) }
                }
                .pickerStyle(.inline)
            } label: {
                ComposerChipLabel(title: project.name)
            }
            .modifier(ComposerChipMenuStyle())
            .menuOrder(.fixed)
            .accessibilityLabel("Project, \(project.name)")
            .accessibilityIdentifier("hold-ask-project")
        } else {
            Text("No project yet")
                .font(.subheadline.weight(.medium))
                .foregroundStyle(.secondary)
                .padding(.horizontal, BoardStyle.Space.s)
                .frame(minHeight: 44)
                .accessibilityIdentifier("hold-ask-project")
        }
    }

    /// Sends what the box shows, after the keyboard gave the field all that it held (KeyboardSettle). The box keeps
    /// the keyboard while the screenshot goes, and closes once the chat has the message; when the Mac does not take it,
    /// the notice says why and everything stays in the box.
    private func send(to project: Bot) {
        dictation.cancel()
        KeyboardSettle.run(if: focused) { start(in: project) }
    }

    private func start(in project: Bot) {
        let typed = text.trimmingCharacters(in: .whitespacesAndNewlines)
        let screenshot = attached
        guard !sending, !typed.isEmpty || screenshot else { return }
        sending = true
        Task {
            defer { sending = false }
            var attachments: [String] = []
            if screenshot {
                guard let ids = await upload(to: project) else { return }
                attachments = ids
            }
            let coconut = project.projectKey == "coconut" || project.coconut
            let message = screenshot ? capture.message(typed, identifier: coconut) : typed
            guard await store.sendNewChat(in: project, text: message, attachments: attachments) != nil else { return }
            UINotificationFeedbackGenerator().notificationOccurred(.success)
            close()
        }
    }

    /// Uploads the screenshot, then the close-up, to the project, each fitted to the limit of the Mac first (FileFit),
    /// as a paste of the box. Nil when one does not go; the notice says why.
    private func upload(to project: Bot) async -> [String]? {
        var ids: [String] = []
        let files = [PickedFile(data: capture.image, name: capture.name),
                     PickedFile(data: capture.closeUp, name: capture.closeUpName)]
        for file in files where !file.data.isEmpty {
            let outcome = await FileFit.fitted(file, removesPosition: false)
            guard let fitted = outcome.file else {
                store.error = outcome.text
                return nil
            }
            guard let artifact = await store.uploadAttachment(bot: project, data: fitted.data, filename: fitted.name)
            else { return nil }
            ids.append(artifact.id)
        }
        return ids
    }
}
#endif
