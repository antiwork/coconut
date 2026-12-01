import CoconutKit
import SwiftUI

/// What the main window shows in its detail column.
enum MacSelection: Hashable {
    /// Home: what needs attention, what is unread, and what is in progress.
    case home
    /// The cards that wait for an answer. A card row of Home opens them.
    case inbox
    /// What the agents and the teammates do now, as a grid of live tiles.
    case live
    /// What the agents cost: today, 7 days and 30 days, by agent, model and chat.
    case spend
    /// The agents as projects. The page of an agent and its pages open on the stack of this place.
    case agents
    /// The overview of the business: the figures, the queues, the functions and their reports.
    case business
    /// Support: the queues, the service levels and the resolutions.
    case support
    /// The teams, their people and their notice boards. No row of the sidebar leads here: a notice notification does,
    /// and the boards also sit under Profile > Team.
    case people
    /// The person and this device: "You" in the sidebar, as the face at the top left of Chats opens it on the iPhone.
    case profile
    case bot(String)
    /// A To-do of an agent: its chat, with the work item attached.
    case work(String)
    /// A page of the Library, by its document ID.
    case document(String)
    /// The Team chat of a team, a named chat, or a direct chat with one person or one bot of a team.
    case team(TeamChatKey)
}

/// The main window of the Mac client: the bots in a sidebar, the chat or the Inbox in the middle, and the details of the
/// bot in a column on the right. It shows the pairing page until this Mac has a pairing. A Mac that runs Coconut for a
/// team only shows its own page instead, and never the pairing page.
struct MacMainWindow: View {
    @Environment(AppStore.self) private var store
    @ObservedObject var model: AppModel
    @State private var selection: MacSelection? = .home
    // The card that the Inbox shows first: the card of the row of Home that opened it.
    @State private var inboxCard: String?
    @State private var inspectorShown = true
    @State private var pairingOpen = false
    // The pages that a chat opened. A row of the chat list pushes onto it (pushRoute); another bot starts at its chat.
    @State private var chatPath = NavigationPath()
    // The pages to push when the next choice shows: the page of an agent, or a page of an agent over it.
    @State private var pendingRoutes: [any Hashable] = []
    // The right edge of the sidebar in the window. The notice centers right of it while the sidebar shows.
    @State private var sidebarRight: CGFloat = 0
    @State private var sidebarShown = true
    // The project of the message box of Home. File > New chat starts there when no chat is on the screen.
    @AppStorage(ChatProject.projectKey) private var boxProject = ""
    // The search over the window (MacOmnibar), which Command-K and the Search row of the sidebar open.
    @State private var searchOpen = false
    // The card or the message of a chat that the search opened. The chat shows it first.
    @State private var chatFocus: ChatFocus?

    var body: some View {
        if model.mode == .team {
            TeamOnlyNote()
        } else {
            clientWindow
        }
    }

    /// The chat that the window shows, for the deck of all chats: its card is the one in the middle.
    private var currentChat: String? {
        if case .bot(let id) = selection { return id }
        return nil
    }

    private var clientWindow: some View {
        Group {
            if store.hasPairing || store.isDemo {
                NavigationSplitView {
                    MacSidebar(selection: $selection) { searchOpen = true }
                        .onGeometryChange(for: CGFloat.self) { $0.frame(in: .global).maxX } action: { sidebarRight = max(0, $0) }
                        // AppKit hides a collapsed sidebar but keeps its frame, also when the window opens with the
                        // sidebar that the person hid. So the right edge counts only while AppKit shows the sidebar.
                        .background(OnScreenProbe { sidebarShown = $0 })
                        .navigationSplitViewColumnWidth(min: 220, ideal: 260, max: 300)
                } detail: {
                    detail
                }
                // Each page of the detail column gets the notice from here, also a page that a stack pushes: a push
                // replaces the whole content of the column, with each modifier inside the detail closure.
                .modifier(MacNoticeArea(sidebarEdge: sidebarShown ? sidebarRight : 0))
                .overlay {
                    if searchOpen {
                        MacOmnibar(open: { searchOpen = false; openHit($0) }, close: { searchOpen = false })
                    }
                }
            } else {
                MacPairingView(model: model)
            }
        }
        // The columns at their widest sidebar (300) fit side by side: the Inbox list (220) and its card (300), and a
        // chat (300) and its details (320). When they did not fit, the sidebar moved out to the left and the right side
        // was cut off.
        .environment(\.openChat) { id in selection = .bot(id) }
        .environment(\.showTeamChat) { chat in selection = .team(chat) }
        // The title of a Team chat opens the Team screen of its team over Profile, where the teams are.
        .environment(\.showTeamScreen) { room in go(.profile, pushing: [TeamScreenRoute(roomId: room)]) }
        // The deck of all chats: a pinch on a chat, the menu of a chat and Command-Shift-\ show it. Option-Command-\
        // shows the grid of the agents that work (ChatGridView).
        .modifier(ChatDeckPresenter(current: currentChat) { selection = .bot($0) })
        // A banner or a share asks for a chat. The window shows it.
        .onChange(of: model.shownChat, initial: true) { _, chat in
            guard let chat else { return }
            selection = .team(chat)
            model.shownChat = nil
        }
        // Coconut > Settings asks for Profile. The window shows its root.
        .onChange(of: model.shownProfile, initial: true) { _, shown in
            guard shown else { return }
            go(.profile)
            model.shownProfile = false
        }
        // A share from the share menu went to an agent. The window shows its chat.
        .onChange(of: model.shownBot, initial: true) { _, bot in
            guard let bot else { return }
            selection = .bot(bot)
            model.shownBot = nil
        }
        // A banner of GitHub or Gmail asks for an issue, a pull request or a mail. The window shows it over Home.
        .onChange(of: model.shownSource, initial: true) { _, place in
            switch place {
            case .github(let route): go(.home, pushing: [route])
            case .mail(let route): go(.home, pushing: [route])
            default: return
            }
            model.shownSource = nil
        }
        // Every New chat shows Home, where the message box takes the project (AppStore.startChat).
        .onChange(of: store.chatStarts) { _, _ in
            selection = .home
            chatPath = NavigationPath()
        }
        // File > New chat: a new chat in the project of the chat on the screen, else of the message box.
        .onChange(of: model.newChatRequested, initial: true) { _, requested in
            guard requested else { return }
            model.newChatRequested = false
            startChat()
        }
        // File > Search, Command-K: opens the search, or closes it when it is open.
        .onChange(of: model.searchRequested, initial: true) { _, requested in
            guard requested else { return }
            model.searchRequested = false
            searchOpen.toggle()
        }
        // A document card in a chat selects the pinned row of its page, else it opens the page over its agent.
        .environment(\.openDocument) { id in show(MacPagePlace.card(id, documents: store.documents)) }
        // The page of a pinned row stays open when its pin goes: it shows over its agent. A deleted page leaves the
        // list of the agents.
        .onChange(of: store.documents) { _, documents in
            guard case .document(let id) = selection,
                  let place = MacPagePlace.afterChange(open: id, documents: documents) else { return }
            show(place)
        }
        .frame(minWidth: 920, minHeight: 480)
        .background(BoardStyle.paper)
        .announcesErrors(store.error)
        // A sheet of the window shows the error itself. While it is open, the notice of the window shows none.
        .sheet(isPresented: $pairingOpen) { MacPairingView(model: model).frame(width: 520, height: 600).sheetShowsError() }
        .onChange(of: store.setupLink) { _, link in if link != nil { pairingOpen = true } }
        // The sheet waits for each pairing page: the sheet of a link, and the page of a window without a pairing.
        .sheet(item: Binding(get: {
            TeamJoinGate.canShow(store.teamJoin, showing: nil, pairingOpen: pairingOpen || PairingPages.shared.isOpen)
                ? store.teamJoin : nil
        }, set: { store.teamJoin = $0 })) {
            TeamJoinView(link: $0.link).sheetShowsError()
        }
        // Each choice in the sidebar starts at its own root, so another bot never shows the last bot's pages.
        .onChange(of: selection) { old, selected in
            // A card or a message of the search shows in its chat only, until another choice.
            if let focus = chatFocus, selected != .bot(focus.botId) { chatFocus = nil }
            // The menu of an open pinned page deletes it and then dismisses it, which clears the selection. The
            // agents show, not Home.
            if selected == nil, case .document(let id)? = old,
               MacPagePlace.afterChange(open: id, documents: store.documents) == .libraryList {
                show(.libraryList)
                return
            }
            // A place starts at its root, or at the pages that the choice asked for (go).
            var path = NavigationPath()
            for route in pendingRoutes { path.append(route) }
            pendingRoutes = []
            chatPath = path
        }
        // Outside each sheet of the window, so that each sheet and each page gets it.
        .errorSheetRoot()
    }

    private func show(_ place: MacPagePlace) {
        switch place {
        case .pinnedRow(let id): selection = .document(id)
        case .inLibrary(let id): go(.agents, pushing: store.documentPath(id))
        case .libraryList: go(.agents)
        }
    }

    /// Shows a row of the search: a place or a chat in the sidebar, a to-do over its list, a page as a document card
    /// shows it, and a card or a message in its chat, which scrolls to it.
    private func openHit(_ hit: MacOmnibar.Hit) {
        switch hit {
        case .place(_, _, let place): go(place)
        case .chat(let item):
            if case .bot(let bot) = item {
                selection = .bot(bot.id)
            } else if let chat = item.chat {
                selection = .team(chat)
            }
        case .todo(let todo):
            let repository = store.todoIssues?.repository ?? "antiwork/gumroad-private"
            let list: MacSelection = todo.belongs(to: .finance) ? .business : todo.belongs(to: .support) ? .support : .home
            go(list, pushing: [todo.route(in: repository)])
        case .page(let page): show(MacPagePlace.card(page.id, documents: store.documents))
        case .card(let card):
            let route = store.decisionChatRoute(for: card)
            chatFocus = ChatFocus(botId: route.botId, decisionId: card.id)
            selection = .bot(route.botId)
        case .message(let hit):
            chatFocus = ChatFocus(botId: hit.botId, messageId: hit.id)
            selection = .bot(hit.botId)
        }
    }

    /// Shows a place with pages on its stack. The change of the choice clears the stack, so the pages wait for it.
    private func go(_ place: MacSelection, pushing routes: [any Hashable] = []) {
        if selection == place {
            var path = NavigationPath()
            for route in routes { path.append(route) }
            chatPath = path
        } else {
            pendingRoutes = routes
            selection = place
        }
    }

    /// The stack of a place that is no chat: Home, the agents, People or Profile, with each page that they open.
    private func placeStack(@ViewBuilder _ root: () -> some View) -> some View {
        NavigationStack(path: $chatPath) {
            root()
                .modifier(AgentDestinations())
                .modifier(ProfileDestinations())
                .navigationDestination(for: ConversationRoute.self) { route in
                    ConversationView(botId: route.botId, focusDecisionId: route.decisionId,
                                     focusMessageId: route.messageId, attachedWork: route.workContext)
                }
                .navigationDestination(for: BotExchangeRoute.self) { BotExchangeView(route: $0) }
                .navigationDestination(for: BotSettingsRoute.self) { BotSettingsView(botId: $0.botId) }
                .navigationDestination(for: DocumentRoute.self) { DocumentView(documentId: $0.id) }
                .navigationDestination(for: BusinessRoute.self) { BusinessDestinationView(route: $0) }
                .navigationDestination(for: NoticeBoardRoute.self) { NoticeBoardView(roomId: $0.roomId) }
                .navigationDestination(for: TeamScreenRoute.self) { TeamRoomView(roomId: $0.roomId, pushed: true) }
                .modifier(InAppDestinations())
        }
        .stackRoutes { route in chatPath.append(route) }
        // A grouped Mac form keeps each section in a box, as the iPhone settings show them.
        .formStyle(.grouped)
    }

    /// Opens the place of a row of Home. Each place is a choice of the window, so the sidebar shows where it is.
    private func open(_ target: HomeTarget) {
        switch target {
        case .conversation(let route):
            // A To-do opens the chat with the work attached.
            if let work = route.workContext, store.artifacts.contains(where: { $0.id == work.id }) {
                selection = .work(work.id)
            } else {
                selection = .bot(route.botId)
            }
        case .teamChat(let chat): selection = .team(chat)
        case .cards(let decisionId):
            // A card opens in the chat of its agent. Only "Review cards" opens the list of cards.
            if let decisionId, let decision = store.decisions.first(where: { $0.id == decisionId }) {
                selection = .bot(store.decisionChatRoute(for: decision).botId)
            } else {
                inboxCard = decisionId
                selection = .inbox
            }
        case .agent(let botId): go(.agents, pushing: [AgentRoute(botId: botId)])
        case .agents: go(.agents)
        case .connection: go(.profile, pushing: [ProfileRoute.mac])
        case .notices(let room): go(.people, pushing: [NoticeBoardRoute(roomId: room)])
        case .business(let route): go(.business, pushing: [route])
        }
    }

    /// File > New chat, and the shortcut of its menu: the message box with the project of the chat on the screen, else
    /// the project that the box shows.
    private func startChat() {
        if let id = currentChat, let bot = store.bots.first(where: { $0.id == id }) {
            store.startChat(in: bot)
            return
        }
        let latest = AgentChats.activity(bots: store.bots, latest: store.chatSummaries.newestActivity)
        // A choice that is no project, such as an agent of a team, stays: the start then names no project.
        let project = ChatProject.choices(in: store.bots, latest: latest).first { $0.id == boxProject }
        store.startChat(in: project)
    }

    // A new case, with or without a stack of its own, needs no code for the notice of the window (MacNoticeArea).
    @ViewBuilder private var detail: some View {
        switch selection {
        case .home, nil:
            // The message box is the end of Home, as on the iPhone. Every New chat leads to it.
            placeStack { HomeView { open($0) }.safeAreaInset(edge: .bottom, spacing: 0) { NewChatBar() }.navigationTitle("Home") }
        case .inbox:
            MacInboxView(selection: $selection, first: inboxCard)
        case .live:
            placeStack { LiveView() }
        case .spend:
            placeStack { SpendView() }
        case .agents:
            placeStack { AgentsView().navigationTitle("Projects") }
        case .people:
            placeStack { PeopleView(openTeamChat: { selection = .team($0) }).navigationTitle("People") }
        case .business:
            placeStack { BusinessHomeView().navigationTitle("Grow") }
        case .support:
            placeStack { BusinessWorkspaceView(function: "support") }
        case .profile:
            placeStack { ProfileView().navigationTitle("You") }
        case .document(let documentId):
            // A page has no links to other pages, so its stack has only the page.
            NavigationStack { DocumentView(documentId: documentId).id(documentId) }
        case .work(let workId):
            if let item = store.artifacts.first(where: { $0.id == workId }) {
                NavigationStack(path: $chatPath) {
                    ConversationView(botId: item.botId, attachedWork: WorkReference(id: item.id, title: item.title))
                        .id(workId)
                        .navigationDestination(for: ConversationRoute.self) { route in
                            ConversationView(botId: route.botId, focusDecisionId: route.decisionId,
                                             focusMessageId: route.messageId, attachedWork: route.workContext)
                        }
                        .navigationDestination(for: BotSettingsRoute.self) { BotSettingsView(botId: $0.botId) }
                        .modifier(InAppDestinations())
                }
                .stackRoutes { route in chatPath.append(route) }
                .ignoresSafeArea(.container, edges: .top)
                .toolbarBackgroundVisibility(.hidden, for: .windowToolbar)
                .toolbar(removing: .title)
            } else {
                placeStack { HomeView { open($0) }.navigationTitle("Home") }
            }
        case .bot(let botId):
            // The details are a column of fixed width next to the chat, not an inspector. Next to a chat, the
            // inspector's split view did not settle on a layout and stopped the app, below about 1,300 points of
            // window width. The column also keeps its tabs in one row with the bot's title over the chat.
            // A card or a message of the search makes a new view of the chat, which scrolls to it.
            let focus = chatFocus?.botId == botId ? chatFocus : nil
            HStack(spacing: 0) {
                NavigationStack(path: $chatPath) {
                    ConversationView(botId: botId, focusDecisionId: focus?.decisionId, focusMessageId: focus?.messageId)
                        .id(botId + (focus.map { "-" + ($0.decisionId ?? $0.messageId ?? "") } ?? ""))
                        // The bot's title over the chat shows and hides the details next to it.
                        .environment(\.toggleBotDetails) { withAnimation(.snappy) { inspectorShown.toggle() } }
                        .navigationDestination(for: ConversationRoute.self) { route in
                            ConversationView(botId: route.botId, focusDecisionId: route.decisionId,
                                             focusMessageId: route.messageId, attachedWork: route.workContext)
                        }
                        .navigationDestination(for: BotExchangeRoute.self) { BotExchangeView(route: $0) }
                        .navigationDestination(for: BotSettingsRoute.self) { BotSettingsView(botId: $0.botId) }
                        .modifier(InAppDestinations())
                }
                .stackRoutes { route in chatPath.append(route) }
                .frame(minWidth: 300, maxWidth: .infinity)
                if inspectorShown {
                    Divider()
                    // The settings and the pages are those of the agent, also next to one of its further chats.
                    MacBotDetails(botId: AgentChats.agentId(of: botId, in: store.bots))
                        .frame(width: 320)
                        .transition(.move(edge: .trailing))
                }
            }
            // The chat and the details run up into the toolbar, so the bot's title and the title of the details sit in its row, next to the
            // window buttons. The toolbar draws no band of its own there.
            .ignoresSafeArea(.container, edges: .top)
            .toolbarBackgroundVisibility(.hidden, for: .windowToolbar)
            // The pill over the chat names the bot, so the window shows no title of its own. Without this, the title of
            // the routines in the details repeats the bot name.
            .toolbar(removing: .title)
        case .team(let chat):
            // A team has no details column, so the chat takes the whole detail column and has no control for one. An
            // inbox chat shows its notices, and a notice opens over them as a chat (docs/team-log.md, "Inbox chats").
            NavigationStack(path: $chatPath) {
                Group {
                    if store.team?.rooms.first(where: { $0.room == chat.room })?.inChat(chat.chat)?.isInbox == true {
                        TeamInboxView(chatKey: chat)
                    } else {
                        TeamChatView(chatKey: chat)
                    }
                }
                .id(chat)
                .modifier(InAppDestinations())
                .navigationDestination(for: TeamChatRoute.self) { TeamChatView(chatKey: $0.chat).id($0.chat) }
            }
            // The `#` name of a chat (TeamChatLinks) opens the chat in the sidebar, as a channel of Slack does. A notice
            // of an inbox chat still opens over the inbox.
            .stackRoutes { route in
                if let route = route as? TeamChatRoute, !route.chat.isDirect, route.chat.thread == nil {
                    selection = .team(route.chat)
                } else {
                    chatPath.append(route)
                }
            }
            .ignoresSafeArea(.container, edges: .top)
            .toolbarBackgroundVisibility(.hidden, for: .windowToolbar)
            .toolbar(removing: .title)
        }
    }
}

/// The notice of an action that failed, at the bottom center of the detail column. It takes its own space at the
/// bottom of the column, so the page above it gets shorter and covers nothing. A chat on the screen shows the notice
/// above its composer instead (NoticeHolders), and the column shows none.
///
/// The area sits on the split view, above each stack of the column, so no pushed page covers it. A new case of the
/// detail column and a new pushed page need no code for the notice. A new chat with a composer puts ChatWindowNotice
/// above its composer, as ConversationView does.
struct MacNoticeArea: ViewModifier {
    /// The right edge of the sidebar in the window, or 0 when the sidebar is hidden.
    let sidebarEdge: CGFloat
    @State private var notice = WindowNotice()
    @State private var area: CGFloat?
    @State private var band: CGFloat = 0

    func body(content: Content) -> some View {
        content
            .overlay(alignment: .bottom) {
                Group {
                    if notice.holders.columnShowsNotice {
                        WindowErrorNotice().padding(.leading, sidebarEdge)
                    }
                }
                .onGeometryChange(for: CGFloat.self) { $0.size.height } action: { band = $0 }
                .background(DetailColumnBottomInset(height: band))
            }
            .onGeometryChange(for: CGFloat.self) { $0.size.height } action: { area = $0 }
            .environment(\.noticeArea, area)
            // The notice of the window shows each error, so the pages of the detail column show no inline copy.
            .environment(\.windowShowsError, true)
            .environment(\.windowNotice, notice)
    }
}

/// Gives the detail column of the split view in this window a bottom safe area as high as the notice, so each page of
/// the column gets shorter, also a page that a stack pushes. AppKit hosts the column in a view of its own. A safe area
/// inset of SwiftUI on the split view does not reach that view, but the safe area of AppKit does: AppKit gives the same
/// view its left inset next to the sidebar.
struct DetailColumnBottomInset: NSViewRepresentable {
    let height: CGFloat

    func makeNSView(context: Context) -> InsetView { InsetView() }

    func updateNSView(_ view: InsetView, context: Context) {
        view.height = height
        view.apply()
    }

    final class InsetView: NSView {
        var height: CGFloat = 0

        override func viewDidMoveToWindow() {
            super.viewDidMoveToWindow()
            apply()
        }

        // The view only finds the column. It takes no click and no wheel event.
        override func hitTest(_ point: NSPoint) -> NSView? { nil }

        func apply() {
            guard let column = Self.detailColumn(in: window), column.additionalSafeAreaInsets.bottom != height else { return }
            column.additionalSafeAreaInsets.bottom = height
        }

        /// The view that hosts the detail column: the view that fills the last item of the first split view of the
        /// window. Nil when the window has no split view.
        static func detailColumn(in window: NSWindow?) -> NSView? {
            var queue = window?.contentView.map { [$0] } ?? []
            while !queue.isEmpty {
                let view = queue.removeFirst()
                if let split = view as? NSSplitView, split.arrangedSubviews.count > 1, let item = split.arrangedSubviews.last {
                    return item.subviews.first { $0.frame == item.bounds } ?? item
                }
                queue += view.subviews
            }
            return nil
        }
    }
}

/// The sidebar: the Coconut chat, then the places (Home, Live, Spend, Grow, Support, Projects and You), then the
/// chats in the sections of Chats on the iPhone (ChatSections): Pinned, Unread, a section for each project, Coconut
/// first, then Team chats, Other agents, Personal at the bottom, and Archived. The person chose on a card to split the
/// sidebar by project as Chats is (2026-11-25), after asking for Chats "more like slack" with "almost everything ...
/// archived / hidden to focus on real work". A section of a project, Team chats and Other agents start folded and fold
/// as a section of Slack: a folded section still shows the open chat and the chats that work or wait for the person
/// (stays), and its unread chats are in Unread. The Mac keeps the sections that the person opened. Archived starts
/// folded too. No section counts its chats, as on the iPhone: the person found the counts stressful (2026-11-26).
/// The iPhone opens them on a page of their own, but the Mac keeps Archived folding in place: the person chose that on
/// a card (2026-11-25), so do not make it a row that opens a page or offer that again. Show unreads only, in the View
/// menu with Shift-Command-A (the shortcut of Unreads in Slack) and in the menu of each section title, leaves Pinned
/// and Unread alone, as "Unreads only" of the sidebar of Slack along with everything the person pinned (the person,
/// 2026-11-27: "Starred and only show unread option. Mirror slack almost exactly"); Unread then says when no chat is
/// unread, and the last row, Show all chats, turns it off. It is Unreads of the filter of Chats on the iPhone
/// (ChatsFilterMenu), and each device keeps its own. The iPhone's Ship tab (Product until 2026-12-01) has no row here:
/// the person chose on a card to leave the sidebar as it is (2026-11-24), so Home keeps the cards and Support keeps the
/// queue of the product issues. Do not add the row or offer it again.
struct MacSidebar: View {
    @Environment(AppStore.self) private var store
    @Environment(\.showChatDeck) private var showChatDeck
    @Binding var selection: MacSelection?
    /// Opens the search over the window (MacOmnibar).
    let search: () -> Void
    @State private var deleting: Bot?
    @AppStorage("sidebar-unreads-open") private var unreadsOpen = true
    /// The key keeps the name that Pinned had before, so the Mac keeps the fold that the person chose.
    @AppStorage("sidebar-starred-open") private var pinnedOpen = true
    /// Show unreads only: the sidebar hides every section but Pinned and Unread. The Mac keeps it.
    static let unreadsOnlyKey = "sidebar-unreads-only"
    @AppStorage(MacSidebar.unreadsOnlyKey) private var unreadsOnly = false
    /// The sections of the projects, Team chats and Other agents that the person opened (ChatListSection.open). Every
    /// such section starts folded.
    @AppStorage("sidebar-sections-open") private var openSections = ""
    @State private var archivedOpen = false
    /// The row of "Unread" that the person opened (ChatSections.make, `keeping`). It keeps its place while it is open,
    /// so the read does not move the row away from under the pointer.
    @State private var keptUnread: String?
    /// The chat that a Send of the message box made last. A folded section keeps it in sight, so the person sees where
    /// the new chat went, as Chats on the iPhone does (NewChatReveal).
    @State private var keptChat: String?

    var body: some View {
        // The store keeps the newest activity of each bot (ChatSummaries), so the sidebar reads no message. A pass
        // over the messages for each body cost about 3 ms with 1,500 messages. A project that nobody wrote in is in
        // the message box only (AgentChats.isBlank), and a chat whose project is gone has a row of its own in Other
        // agents (AgentChats.orphans).
        let sections = ChatSections.make(bots: store.bots, latest: store.chatSummaries.newestActivity,
                                         rooms: store.shownTeamRooms, local: store.newestLocalMessages,
                                         keeping: keptUnread)
        let pins = SidebarPins(pinnedBots: sections.pinned, documents: store.documents ?? [], bots: store.bots,
                               teamBots: store.teamBots)
        let open = ChatListSection.open(openSections)
        let now = Date.now
        // The cards are a page of Home, so Home stays marked while they show.
        let marked = Binding<MacSelection?>(get: { selection == .inbox ? .home : selection }, set: { selection = $0 })
        return List(selection: marked) {
            // The search of the whole app, with its shortcut, as in Slack and Notion.
            Button(action: search) {
                HStack {
                    MacSidebarLabel(title: "Search", symbol: "magnifyingglass")
                    Spacer(minLength: BoardStyle.Space.s)
                    Text("⌘K").font(.caption).foregroundStyle(.tertiary)
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityIdentifier("sidebar-search")
            // The Coconut chat: where the person changes Coconut. Coconut has no settings window for it. The further
            // chats of the Coconut project are in its section.
            if let coconut = store.bots.coconutChat {
                CoconutChatRow(bot: coconut).tag(MacSelection.bot(coconut.id))
                    .contextMenu {
                        NewChatButton(bot: coconut)
                        Button("Show all agents") { showDeck(from: coconut) }
                        Button(BotChatMute.label(coconut)) { Task { await store.muteBot(coconut, muted: coconut.notifications) } }
                    }
            }
            MacSidebarLabel(title: "Home", symbol: "house")
                .badge(HomeFeed.badge(store.homeUnread))
                .tag(MacSelection.home)
                .contextMenu { MarkAllReadButton() }
                .accessibilityIdentifier("sidebar-home")
            MacSidebarLabel(title: "Live", symbol: "dot.radiowaves.left.and.right")
                .badge(LiveFeed.agents(bots: store.bots, tasks: store.tasks).count)
                .tag(MacSelection.live)
                .accessibilityIdentifier("sidebar-live")
            MacSidebarLabel(title: "Spend", symbol: "dollarsign.circle")
                .tag(MacSelection.spend)
                .accessibilityIdentifier("sidebar-spend")
            MacSidebarLabel(title: "Grow", symbol: "chart.xyaxis.line")
                .tag(MacSelection.business)
                .accessibilityIdentifier("sidebar-business")
            MacSidebarLabel(title: "Support", symbol: "lifepreserver")
                .tag(MacSelection.support)
                .accessibilityIdentifier("sidebar-support")
            MacSidebarLabel(title: "Projects", symbol: "square.stack.3d.up")
                .tag(MacSelection.agents)
                .accessibilityIdentifier("sidebar-agents")
            // The person and this device: "You", as the face at the top left of Chats opens it on the iPhone.
            MacSidebarLabel(title: "You", symbol: "person.crop.circle")
                .tag(MacSelection.profile)
                .accessibilityIdentifier("sidebar-profile")
            // The chats, in the sections of Slack: each one folds with its header, and the Mac keeps the choice. A
            // section without rows does not show. Pinned comes first. A pinned chat, a project or one of its further
            // chats, is here and in no other section, as on the iPhone, and names its project.
            if !pins.isEmpty || !sections.pinnedChats.isEmpty {
                Section(isExpanded: $pinnedOpen) {
                    ForEach(pins.bots) { bot in botRow(bot, name: bot.listName) }
                    // The pinned chats of the teams, as the same rows that they have in "Team chats".
                    ForEach(sections.pinnedChats) { item in itemRow(item) }
                    ForEach(pins.pages) { page in pageRow(page) }
                } header: {
                    Text("Pinned").contextMenu { unreadsOnlyToggle }
                }
            }
            if !sections.unread.isEmpty {
                Section(isExpanded: $unreadsOpen) {
                    ForEach(sections.unread) { item in itemRow(item) }
                } header: {
                    // A right click on the header reads every chat, as Shift-Esc does.
                    Text("Unread").contextMenu {
                        MarkAllReadButton()
                        unreadsOnlyToggle
                    }
                }
            } else if unreadsOnly {
                // Every chat is read: the sidebar says so, so it does not read as a sidebar that lost its chats. The
                // line stands where the name of a chat stands, with no face, and folds with Unread.
                Section(isExpanded: $unreadsOpen) {
                    MacSidebarRow(name: "All caught up.", unread: 0) { Color.clear }
                        .accessibilityIdentifier("sidebar-unreads-empty")
                } header: {
                    Text("Unread").contextMenu { unreadsOnlyToggle }
                }
            }
            // A section for each project, Coconut first, then Team chats, Other agents and Personal at the bottom, as
            // the sections of Chats on the iPhone. A folded section keeps the real work in sight (stays).
            ForEach(unreadsOnly ? [] : sections.groups) { section in
                let isOpen = open.contains(section.id)
                Section {
                    ForEach(section.shown(all: isOpen) { stays($0, at: now) }) { item in itemRow(item, in: section) }
                } header: {
                    MacFoldHeader(title: section.title, open: isOpen) {
                        withAnimation(.snappy) { openSections = ChatListSection.toggle(section.id, openSections) }
                    }
                    .contextMenu { unreadsOnlyToggle }
                    .accessibilityIdentifier("sidebar-section-" + section.id)
                }
            }
            // The archived chats, newest first and folded until the person opens the section. The title has no count.
            // An archived chat stays readable. The iPhone has them on a page behind one row (ArchivedChatsRow), and the person chose on a card
            // to keep them folding in place here.
            if !unreadsOnly && !sections.archived.isEmpty {
                Section {
                    if archivedOpen {
                        ForEach(sections.archived) { bot in botRow(bot, name: bot.listName) }
                    }
                } header: {
                    MacFoldHeader(title: "Archived", open: archivedOpen) {
                        withAnimation(.snappy) { archivedOpen.toggle() }
                    }
                    .contextMenu { unreadsOnlyToggle }
                    .accessibilityIdentifier("sidebar-section-archived")
                }
            }
            // While only unreads show, the last row says that the other sections are hidden, not lost, and shows them
            // again: the filled icon of the filter, as on the iPhone while a filter is on.
            if unreadsOnly {
                Section {
                    Button { withAnimation(.snappy) { unreadsOnly = false } } label: {
                        MacSidebarRow(name: "Show all chats", unread: 0) {
                            Image(systemName: "line.3.horizontal.decrease.circle.fill")
                                .font(.callout).foregroundStyle(.secondary)
                        }
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityIdentifier("sidebar-show-all-chats")
                }
            }
        }
        // Slack's rows: one line each, close together.
        .environment(\.defaultMinListRowHeight, 26)
        .listStyle(.sidebar)
        .modifier(DeleteBotDialog(bot: $deleting))
        // A chat that the person opens from "Unread" stays there until the person opens something else.
        .onChange(of: selection) { _, selected in
            keptUnread = sections.unread.first { Self.item($0, is: selected) }?.id
        }
        // A Send of the message box leaves the new chat closed (AppStore.sendNewChat). Its section keeps it in sight,
        // also when it is folded.
        .onChange(of: store.newChatSend) { _, send in
            guard let send, let bot = store.bots.first(where: { $0.id == send.chat }) else { return }
            keptChat = ChatListItem.bot(bot).id
        }
        // A deleted bot leaves the list. Its chat closes, and Home shows instead.
        .onChange(of: store.bots.map(\.id)) { _, ids in
            if case .bot(let id) = selection, !ids.contains(id) { selection = .home }
        }
        // A team that this Mac removed leaves the list too, and so does a named chat that the admin deleted.
        .onChange(of: store.team) { _, team in
            if case .team(let chat) = selection, let team, !team.has(chat) { selection = .home }
        }
        // The pinned pages need the list without a visit to the Library: one quiet load when the Mac connects and no
        // list is there. After that, the updates load the list again on each change of a page and on a reset.
        .task(id: store.connection == .connected) {
            if store.documents == nil { await store.loadDocuments(quiet: true) }
        }
        .safeAreaInset(edge: .bottom) { MacConnectionFooter() }
    }

    /// Show unreads only in the menu of a section title, with a check while it is on, as View > Show unreads only.
    private var unreadsOnlyToggle: some View {
        Toggle("Show unreads only", isOn: $unreadsOnly.animation(.snappy))
    }

    /// A pinned page. Its menu only unpins: the page of its agent and the page itself have the other actions.
    private func pageRow(_ page: BotDocument) -> some View {
        MacPinnedPageRow(page: page)
            .tag(MacSelection.document(page.id))
            .contextMenu {
                Button("Unpin") { Task { await store.pinDocument(page, pinned: false) } }
            }
            .accessibilityIdentifier("sidebar-page-\(page.key)")
    }

    /// A row that a folded section keeps in sight, as a folded section of Slack keeps the open conversation and the
    /// ones with activity: the open chat, the chat that a Send of the message box made last, and a chat that works or
    /// whose card waits (AppStore.chatWorks). An unread chat is in Unread.
    private func stays(_ item: ChatListItem, at date: Date) -> Bool {
        Self.item(item, is: selection) || item.id == keptChat || store.chatWorks(item, at: date)
    }

    /// Shows the deck of all chats with the chat of a row in the middle. A card that the person opens shows in the window.
    private func showDeck(from bot: Bot) {
        showChatDeck?(ChatDeckRequest(start: bot.id, opened: nil) { selection = .bot($0) })
    }

    /// True when the row of `item` is the chat of `selection`.
    private static func item(_ item: ChatListItem, is selection: MacSelection?) -> Bool {
        switch (item, selection) {
        case (.bot(let bot), .bot(let id)?): bot.id == id
        case (_, .team(let chat)?): item.chat == chat
        default: false
        }
    }

    /// The row of an agent chat. `name` is what the place of the row needs: in the section of its project a further
    /// chat shows its own title (ChatListSection.title), and elsewhere it names its project too (Bot.listName).
    private func botRow(_ bot: Bot, name: String) -> some View {
        MacSidebarRow(name: name, unread: bot.unreadCount, muted: !bot.notifications) {
            // A project has no face, and a dot marks work. A further chat shows a bubble while it is idle, and the dot
            // of a project while it works.
            if bot.isChat && !bot.archived && !store.isBotActive(bot) {
                Image(systemName: "bubble.left").font(.caption).foregroundStyle(.tertiary)
            } else {
                ZStack { BotActivityDot(bot: bot) }.frame(width: 12)
            }
        }
            .tag(MacSelection.bot(bot.id))
            .contextMenu {
                if !bot.archived {
                    NewChatButton(bot: bot)
                    Button("Show all agents") { showDeck(from: bot) }
                    Divider()
                    if ChatList.canPin(bot) {
                        Button(bot.pinned ? "Unpin" : "Pin") { Task { await store.pinBot(bot, pinned: !bot.pinned) } }
                    }
                    Button(BotChatMute.label(bot)) { Task { await store.muteBot(bot, muted: bot.notifications) } }
                }
                // A project stays, and so does the Coconut chat: the Mac refuses to archive or delete them
                // (Bot.canRemove). An archived row can always come back.
                if bot.archived || bot.canRemove {
                    Button(bot.archived ? "Unarchive" : "Archive") { Task { await store.archiveBot(bot, archived: !bot.archived) } }
                }
                if bot.canRemove {
                    Divider()
                    Button("Delete agent…", role: .destructive) { deleting = bot }
                }
            }
            // A swipe to the left on the trackpad archives a chat, as in the list of the iPhone.
            .swipeActions(edge: .trailing, allowsFullSwipe: true) {
                if bot.archived || bot.canRemove {
                    Button { Task { await store.archiveBot(bot, archived: !bot.archived) } } label: {
                        Label(bot.archived ? "Unarchive" : "Archive", systemImage: bot.archived ? "tray.and.arrow.up" : "archivebox")
                    }
                    .tint(bot.archived ? BoardStyle.husk : .gray)
                }
            }
            .accessibilityIdentifier("sidebar-bot-\(bot.id)")
    }

    /// The row of a chat in a section of a project, Team chats or Other agents.
    @ViewBuilder
    private func itemRow(_ item: ChatListItem, in section: ChatListSection) -> some View {
        if case .bot(let bot) = item {
            botRow(bot, name: section.title(of: bot))
        } else {
            itemRow(item)
        }
    }

    /// The row of a chat in any section: an agent, a team, a direct chat with a person, or one with a bot of a team.
    @ViewBuilder
    private func itemRow(_ item: ChatListItem) -> some View {
        switch item {
        case .bot(let bot): botRow(bot, name: bot.listName)
        case .team(let room):
            if let chat = item.chat {
                MacSidebarRow(name: room.title, unread: item.unreadCount, muted: room.shownChatMuted,
                              mentioned: room.hasChat && room.showsMentionMark) {
                    TeamFace(room: room, size: 20)
                }
                .tag(MacSelection.team(chat))
                // The Team screen has the leave action.
                .modifier(TeamChatMuteMenu(item: item))
                .accessibilityLabel(TeamRowSpeech.label(room, preview: nil))
                .accessibilityIdentifier("sidebar-team-" + chat.room + (chat.chat.map { "-" + $0 } ?? ""))
            }
        case .direct(let room, let direct):
            let peer = room.directPeer(direct.member)
            MacSidebarRow(name: peer.name, unread: item.unreadCount) { DirectPeerFace(peer: peer, size: 20) }
                .tag(MacSelection.team(TeamChatKey(room: room.room, member: direct.member)))
                .modifier(TeamChatMuteMenu(item: item))
                .accessibilityIdentifier("sidebar-direct-" + direct.member)
        case .botDirect(let room, let direct):
            let peer = room.botPeer(direct.bot)
            MacSidebarRow(name: peer.name, unread: item.unreadCount) { DirectPeerFace(peer: peer, size: 20) }
                .tag(MacSelection.team(TeamChatKey(room: room.room, bot: direct.bot)))
                .accessibilityIdentifier("sidebar-bot-direct-" + direct.bot)
        }
    }
}

/// The title of a section of the sidebar that folds as a section of Slack: a folded section keeps the open chat and
/// the chats that work or wait for the person in sight (MacSidebar.stays), and its unread chats are in Unread. A click
/// on the title folds or opens it. The chevron shows while the pointer is over the title, at the place where the
/// sidebar shows the chevron of Pinned and Unread. No title counts its chats.
private struct MacFoldHeader: View {
    let title: String
    let open: Bool
    let toggle: () -> Void
    @State private var hovering = false

    var body: some View {
        Button(action: toggle) {
            HStack(spacing: BoardStyle.Space.xs) {
                Text(title)
                Spacer(minLength: 0)
                Image(systemName: "chevron.right")
                    .font(.caption.weight(.semibold))
                    .foregroundStyle(.secondary)
                    .rotationEffect(.degrees(open ? 90 : 0))
                    .opacity(hovering ? 1 : 0)
                    .accessibilityHidden(true)
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .onHover { hovering = $0 }
        .accessibilityAddTraits(.isHeader)
        .accessibilityValue(open ? "Expanded" : "Collapsed")
    }
}

/// One row of the sidebar, as in Slack: a small face, the name in one line, and the unread count at the end. An
/// unread chat shows its name in bold and in the text color; a read chat shows it quieter. A muted chat stays quiet.
private struct MacSidebarRow<Face: View>: View {
    let name: String
    let unread: Int
    var muted = false
    var mentioned = false
    @ViewBuilder let face: () -> Face

    var body: some View {
        let loud = unread > 0 && !muted
        HStack(spacing: BoardStyle.Space.s) {
            face().frame(width: 20, height: 20)
            Text(name)
                .font(.body.weight(loud ? .semibold : .regular))
                .foregroundStyle(loud ? .primary : .secondary)
                .lineLimit(1)
            Spacer(minLength: 0)
            if muted { MutedMark() }
            if mentioned { MentionBadge() }
            if loud { UnreadBadge(count: unread) }
        }
        .padding(.vertical, 2)
        .accessibilityElement(children: .combine)
        .accessibilityLabel([name, loud ? UnreadBadge.spoken(unread) : nil].compactMap { $0 }.joined(separator: ", "))
    }
}

/// A pinned page in the sidebar: the symbol of its kind in the place of a face, its title, and the name of its bot.
/// It has no time and no unread mark, so it does not read as a chat. The face column has the width of a bot face, so
/// the edges and the height match the bot rows.
private struct MacPinnedPageRow: View {
    @Environment(AppStore.self) private var store
    let page: BotDocument

    private var owner: String {
        store.bots.first { $0.id == page.botId }?.name ?? store.teamBots.first { $0.id == page.botId }?.name ?? ""
    }

    var body: some View {
        // One line, as the other rows: the symbol of its kind in the place of a face, and its title.
        HStack(spacing: BoardStyle.Space.s) {
            Image(systemName: page.symbol).font(.callout).foregroundStyle(.secondary).frame(width: 20, height: 20)
            Text(page.title).foregroundStyle(.secondary).lineLimit(1)
            Spacer(minLength: 0)
        }
        .padding(.vertical, 2)
        .help(owner)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("\(page.title), page, \(owner)")
        .accessibilityHint("Opens the page")
    }
}

/// The paired Mac and its connection, at the foot of the sidebar.
private struct MacConnectionFooter: View {
    @Environment(AppStore.self) private var store

    var body: some View {
        HStack(spacing: 8) {
            Image(systemName: "desktopcomputer")
            Text(store.hasPairing ? store.pairedMacDescription : "No Mac paired").lineLimit(1)
            Spacer(minLength: 0)
            Circle().fill(store.connection == .connected ? BoardStyle.positive : Color.secondary)
                .frame(width: 7, height: 7)
                .accessibilityLabel(store.connection == .connected ? "Connected" : "Not connected")
        }
        .font(.footnote).foregroundStyle(.secondary)
        // The inset of the rows of the sidebar, so the footer shares their left and right edges.
        .padding(.horizontal, BoardStyle.Space.l).padding(.vertical, BoardStyle.Space.s)
    }
}

/// The details of an agent next to its chat: its routines and its pages in one list. The person found that nobody taps
/// tabs (2026-11-24), so the column has none.
struct MacBotDetails: View {
    let botId: String

    var body: some View {
        VStack(spacing: 0) {
            // The title of the column has the height and the top space of the bot's title over the chat, so both sit
            // in one row next to the window buttons.
            Text("Routines and pages")
                .font(.headline)
                .frame(maxWidth: .infinity, alignment: .leading)
                .frame(height: 34)
                .padding(.horizontal, 16).padding(.top, 8)
                // The background of the form below reaches up into the toolbar area. The title stays in front of it.
                .zIndex(1)
            NavigationStack {
                // Each bot gets its own view, so an open routine never moves to the next bot.
                BotSettingsView(botId: botId, showsPages: true).id(botId)
                    .navigationDestination(for: DocumentRoute.self) { DocumentView(documentId: $0.id) }
                    .navigationDestination(for: BusinessRoute.self) { BusinessDestinationView(route: $0) }
                    .modifier(InAppDestinations())
            }
        }
        // A grouped Mac form keeps each section in a box, as the iPhone settings show them.
        .formStyle(.grouped)
        .background(BoardStyle.paper)
    }
}

/// A card or a message that a chat shows first: a row of the search opened it (MacOmnibar).
private struct ChatFocus: Equatable {
    var botId: String
    var decisionId: String?
    var messageId: String?
}

/// A row of the sidebar's top part: a quiet icon in the text color, and room around it.
private struct MacSidebarLabel: View {
    let title: String
    let symbol: String

    var body: some View {
        Label {
            Text(title)
        } icon: {
            Image(systemName: symbol).foregroundStyle(.secondary)
        }
        .padding(.vertical, 4)
    }
}

/// What a window shows on a Mac that runs Coconut for a team only (InstallMode.team), when the system opens one, for
/// example by state restoration. Nobody sits at this Mac: its reader works in a terminal.
struct TeamOnlyNote: View {
    var body: some View {
        Text("This Mac runs Coconut for a team only. Run coconut status in Terminal.")
            .padding(24)
            .frame(minWidth: 480, minHeight: 120)
    }
}
